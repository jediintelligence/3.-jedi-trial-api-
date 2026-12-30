from datetime import datetime, timedelta, timezone

import pytest

import agent_read
import db
import fetcher
import fusion
import hard_gates

NOW = datetime(2099, 1, 1, tzinfo=timezone.utc)
PASSING = {"mode_ok": True, "sport_agents": 2, "shared_agents": 3, "slope": 1.0, "psi": 0.05, "p": 0.4, "age": 0,
           "vetoed": False, "skeptic_p": 0.38, "coverage": 1.0}


@pytest.fixture(autouse=True)
def agents_can_lead(monkeypatch, request):
    """The mechanics below need agents able to overrule the market."""
    if "as_shipped" not in request.node.name:
        monkeypatch.setattr(fusion, "BETA", 0.25)


def test_as_shipped_the_market_leads_and_reads_are_distributions():
    assert fusion.BETA == 0.85
    raw = {"a": {1: 3.0, 2: 1.0}, "part": {1: 0.9}}
    assert fusion.normalised(raw, {1: 2.0, 2: 2.0}) == {"a": {1: 0.75, 2: 0.25}}
    reads = Fixed().read("1.1", "TB", [1, 2, 3], NOW)  # every agent likes the $3 runner
    assert fusion.fuse("TB", {1: 3.0, 2: 2.0, 3: 5.0}, reads, NOW)["selection_id"] == 2


def test_nine_gates_named_once():
    assert [n for n, _ in hard_gates.GATES] == [
        "mode", "quorum", "slope", "psi", "band", "fresh", "veto", "skeptic", "coverage"]
    assert hard_gates.failed(PASSING) == []


@pytest.mark.parametrize("name,change", [
    ("mode", {"mode_ok": False}), ("quorum", {"sport_agents": 1}), ("slope", {"slope": 1.3}),
    ("slope", {"slope": 0.7}), ("psi", {"psi": 0.21}), ("band", {"p": 0.09, "skeptic_p": 0.09}),
    ("band", {"p": 0.8, "skeptic_p": 0.8}), ("fresh", {"age": 1801}), ("veto", {"vetoed": True}),
    ("skeptic", {"skeptic_p": 0.29}),
    ("coverage", {"coverage": 0.49}),
])
def test_each_gate_blocks_alone(name, change):
    assert hard_gates.failed({**PASSING, **change}) == [name]


def test_no_shared_read_passes_quorum():
    assert hard_gates.failed({**PASSING, "shared_agents": 0}) == []


def test_no_skeptic_fails_quorum_and_skeptic():
    assert hard_gates.failed({**PASSING, "skeptic_p": None}) == ["quorum", "skeptic"]


def test_quorum_needs_both_sport_agents_and_two_shared():
    assert hard_gates.failed({**PASSING, "shared_agents": 2}) == []
    reads = Fixed().read("1.1", "TB", [1, 2, 3], NOW)
    del reads.probs["TB_FORM"]  # four agents left, but only one of the sport's own
    assert "quorum" in fusion.fuse("TB", {1: 3.0, 2: 2.0, 3: 5.0}, reads, NOW)["failed"]


def test_named_agents_and_four_vote_per_race():
    assert len(agent_read.SPORT_AGENTS) == 6
    for sport in ("TB", "HRN", "GRY"):
        reads = agent_read.StubReader().read("1.1", sport, [1, 2], NOW)
        assert tuple(reads.probs) == agent_read.agents_for(sport) and len(reads.probs) == 4


def test_devig_takes_any_overround_once_half_the_field_is_priced():
    q, beta = fusion.devig({1: 1.9, 2: 1.9})
    assert beta == 0.25 and q == {1: 0.5, 2: 0.5}
    assert fusion.devig({1: 2.5, 2: 2.5})[0] == {1: 0.5, 2: 0.5}   # overround 0.80
    assert fusion.devig({1: 2.0, 2: None, 3: None}) == (None, 0.0)


def test_a_half_priced_field_does_not_take_the_unpriced_runners_share():
    q, _ = fusion.devig({1: 2.0, 2: 4.0, 3: None, 4: None})
    assert q == pytest.approx({1: 0.5, 2: 0.25})            # not 0.667 and 0.333
    q, _ = fusion.devig({1: 1.5, 2: 2.0, 3: None})           # already past 1: scaled down
    assert sum(q.values()) == pytest.approx(1.0)


def test_pool_shrinks_toward_market():
    reads = {"a": {1: 0.8, 2: 0.2}}
    assert fusion.pool(reads, None, 0.0)[1] == pytest.approx(0.8)
    assert 0.5 < fusion.pool(reads, {1: 0.5, 2: 0.5}, 0.5)[1] < 0.8


@pytest.mark.parametrize("size,need", [(2, 1.25), (3, 1.25), (4, 1.40), (9, 1.40), (10, 1.55)])
def test_separation_by_field_size(size, need):
    assert fusion.separation_needed(size) == need


class Fixed:
    """Every agent rates runner 1 at `top`."""

    def __init__(self, top=0.6, stub=False):
        self.top, self.stub = top, stub

    def read(self, market_id, sport, ids, now):
        spread = {s: self.top if s == 1 else (1 - self.top) / (len(ids) - 1) for s in ids}
        return agent_read.Reads({a: spread for a in agent_read.agents_for(sport)}, spread, set(),
                                set(agent_read.FEATURES[sport]), 1.0, 0.05, now, self.stub,
                                calibrated=not self.stub)


RUNNERS = [(1, "Outsider", 3.0), (2, "Favourite", 2.0), (3, "Third", 5.0)]


def test_fusion_fires_and_fills_the_ticket():
    t = fetcher.choose("1.1", "TB", RUNNERS, Fixed(), NOW)
    assert (t["source"], t["selection"]) == ("FUSION", "Outsider")
    assert 0.4 < t["confidence"] < 0.6 and t["floor_price"] <= t["fused_price"] == 3.0
    assert t["stake"] == fusion.PAPER_STAKE == 3.0  # flat until calibrated, never a Kelly one


@pytest.mark.parametrize("reader,reason", [(Fixed(stub=True), "mode"), (Fixed(top=0.34), "separation")])
def test_falls_back_to_favourite(monkeypatch, reader, reason):
    monkeypatch.delenv("JEDI_ALLOW_STUB", raising=False)
    t = fetcher.choose("1.1", "TB", RUNNERS, reader, NOW)
    assert (t["source"], t["selection"], t["confidence"], t["floor_price"]) == (
        "FAVOURITE", "Favourite", None, None)
    assert reason in t["failed"]


def test_floor_passes_flagged_until_calibration_exists(monkeypatch):
    short = [(1, "Outsider", 3.0, 1.5), (2, "Favourite", 2.0, 2.0), (3, "Third", 5.0, 5.0)]
    t = fetcher.choose("1.1", "TB", short, Fixed(), NOW)
    assert t["source"] == "FUSION" and "BELOW_FLOOR" in t["flags"]
    assert t["fused_price"] < t["floor_price"] and t["stake"] == fusion.PAPER_STAKE
    monkeypatch.setattr(hard_gates, "CALIBRATION_EXISTS", True)
    monkeypatch.setattr(Fixed, "calibrated", True, raising=False)
    assert "floor" in fetcher.choose("1.1", "TB", short, Fixed(), NOW)["failed"]


def test_stale_reads_fall_back():
    reads = Fixed().read("1.1", "TB", [1, 2, 3], NOW - timedelta(hours=1))
    result = fusion.fuse("TB", {1: 3.0, 2: 2.0, 3: 5.0}, reads, NOW)
    assert result["failed"] == ["fresh"] and not result["fired"]


def test_stub_is_repeatable_and_ignores_price():
    a = agent_read.StubReader().read("1.1", "TB", [1, 2, 3], NOW)
    assert a == agent_read.StubReader().read("1.1", "TB", [1, 2, 3], NOW) and a.stub


def test_stored_fusion_ticket_then_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "f.db"))
    db.init_db()
    conn = db.connect()
    market = {"market_id": "1.1", "sport": "TB", "event_start_utc": "2099-01-01T05:00:00Z",
              "venue": "Ascot", "race_no": "1", "market_name": "R1"}
    base = {"ticket_id": "BF-1.1", "market_id": "1.1"}
    query = "SELECT selection_source, confidence, floor_price, stake FROM trial_ticket"
    fetcher.store(conn, [market], [{**base, **fetcher.choose("1.1", "TB", RUNNERS, Fixed(), NOW)}], NOW)
    assert conn.execute(query).fetchone()[0] == "FUSION"
    fetcher.store(conn, [market], [{**base, **fetcher.choose("1.1", "TB", RUNNERS, Fixed(top=0.34), NOW)}], NOW)
    assert conn.execute(query).fetchone() == ("FAVOURITE", None, None, 3.0)


def test_old_database_is_widened(tmp_path, monkeypatch):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "old.db"))
    conn = db.connect()
    db.engine.apply_migrations(conn)
    with conn:
        conn.execute("ALTER TABLE trial_ticket ADD COLUMN selection_source TEXT "
                     "CHECK (selection_source IN ('MODEL','FAVOURITE'))")
    db.init_db()
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'trial_ticket'").fetchone()[0]
    assert "'FUSION'" in sql and "old_source" not in sql


def test_stub_mode_fires_only_when_switched_on(monkeypatch):
    monkeypatch.setenv("JEDI_ALLOW_STUB", "1")
    t = fetcher.choose("1.1", "TB", RUNNERS, Fixed(stub=True), NOW)
    assert (t["source"], t["stub"]) == ("FUSION", 1)


def test_stub_badge_header_and_gate_list(tmp_path, monkeypatch):
    monkeypatch.setenv("JEDI_PHASE4_DB", str(tmp_path / "v.db"))
    import app as server
    db.init_db()
    client = server.app.test_client()
    monkeypatch.delenv("JEDI_ALLOW_STUB", raising=False)
    assert "X-JEDI-Stub" not in client.get("/app.js").headers
    monkeypatch.setenv("JEDI_ALLOW_STUB", "1")
    assert client.get("/app.js").headers["X-JEDI-Stub"] == "1"
