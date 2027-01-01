"""The History pick: local harness results and archived dog and thoroughbred results.
No price goes into the pick. The data is downloaded by the server itself and kept
in a temporary file; none of it is stored in this repository or sent anywhere.
Weights were fitted to July 2024 - November 2026."""
import csv
import io
import math
import os
import re
import sqlite3
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from backend.history import plain

SOURCE = "https://betfair-datascientists.github.io/data/assets/"
YEARS, FIRST_MONTH = ["2024.zip", "2025.zip"], (2026, 1)
KINDS = {"GRY": "Greyhounds", "TB": "Thoroughbreds"}
FOLDER = Path(tempfile.gettempdir()) / "bt_history"
STORE = FOLDER / "history.sqlite"
AHEAD = timedelta(hours=24)

WEIGHTS = {"GRY": {"b": [0.120457, 0.085176, -0.073606, 0.355175, 0.1514, 0.037417, 0.100302, -0.163717, -0.192866, -0.174694, -0.130413], "mu": [0.146089, 0.397817, 0.146947, -2.372005, -2.45802, 0.143728, 0.138413, 3.121049, 0.173974, 1.256877, -0.008035], "sd": [0.078277, 0.103504, 0.100398, 0.923625, 1.196283, 0.074848, 0.031734, 1.72269, 0.379087, 0.7904, 0.624303]}, "TB": {"b": [0.053059, 0.063055, -0.087841, 0.151246, 0.162825, 0.021786, 0.081909, -0.19293, -0.288831, -0.06545, 0.084641], "mu": [0.104348, 0.39399, 0.10498, -2.529947, -2.536268, 0.103429, 0.103382, 2.163649, 0.510148, 0.493236, 0.220291], "sd": [0.050507, 0.06634, 0.066087, 0.844311, 0.912776, 0.035173, 0.033567, 2.313166, 0.499897, 0.570429, 2.089936]}}

# Greyhounds: the chance in the price, moved a little by this dog's starts and by how this box
# has run at this track and distance. Fitted July 2024 to September 2025. On 11,006 races outside
# that (2023 to November 2026), the top dog at FAIR or better returned +0.8% after commission,
# give or take 1.9%; every favourite returned -3.7%. That is a smaller loss proven, not a profit.
DOG_PRICE, DOG_STARTS, DOG_BOX, BOX_PRIOR = 1.01173, 0.00832, 2.0156, 60
FAIR, COMMISSION = -0.01, 0.05

_builder = None


def files(today):
    """Whole years, then one file a month up to last month."""
    year, month, out = *FIRST_MONTH, list(YEARS)
    while (year, month) < (today.year, today.month):
        out.append(f"{year}_{month:02d}.csv")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def dog_value(db, runners, track, metres, day):
    """(name, chance, return expected per dollar) of the likeliest dog, or None when the
    history knows too little. runners: [(selection, name, fair price, best back)], all priced."""
    if len(runners) < 4 or not all(r[2] and r[3] for r in runners):
        return None
    scores, known = [], 0
    for selection, name, fair, _ in runners:
        number = re.match(r"\s*(\d+)\.", name)
        starts = db.execute("SELECT COUNT(DISTINCT day) FROM run WHERE kind = 'Greyhounds' AND selection = ? "
                            "AND day < ?", (selection, day)).fetchone()[0]
        past = db.execute("SELECT DISTINCT selection, day, won, logp FROM run WHERE kind = 'Greyhounds' AND track = ? "
                          "AND metres = ? AND box = ? AND day < ?",
                          (track, metres, int(number.group(1)) if number else 0, day)).fetchall()
        box = sum(won - math.exp(logp) for _, _, won, logp in past) / (len(past) + BOX_PRIOR)
        known += bool(starts)
        scores.append(DOG_PRICE * math.log(1 / fair) + DOG_STARTS * math.log1p(starts) + DOG_BOX * box)
    if known * 2 < len(runners):
        return None
    top = max(scores)
    weights = [math.exp(s - top) for s in scores]
    best = scores.index(top)
    chance = weights[best] / sum(weights)
    return runners[best][1], chance, chance * (1 + (runners[best][3] - 1) * (1 - COMMISSION)) - 1


def dog(runners, track, market_name, start):
    """dog_value from the server's own store, or None while there is no store."""
    metres = re.search(r"(\d{3,4})\s*m\b", market_name or "")
    if not metres or not STORE.exists():
        return None
    db = sqlite3.connect(STORE)
    try:
        return dog_value(db, runners, track, int(metres.group(1)), (start + timedelta(hours=8)).date().toordinal())
    finally:
        db.close()


def _day(text):
    text = text[:10]
    if "/" in text:
        return datetime.strptime(text, "%d/%m/%Y").toordinal()
    return date.fromisoformat(text).toordinal()


def rows_from(kind, handle):
    """(kind, selection, day, won, placed, log chance at the start, track, metres, box) per runner."""
    for r in csv.DictReader(handle):
        try:
            bsp = float(r["WIN_BSP"])
            if r["WIN_RESULT"] not in ("WINNER", "LOSER") or not 1 < bsp <= 1000:
                continue
            yield (kind, int(r["SELECTION_ID"]), _day(r["LOCAL_MEETING_DATE"]), int(r["WIN_RESULT"] == "WINNER"),
                   int(r["PLACE_RESULT"] == "WINNER"), math.log(1 / bsp), r["TRACK"],
                   int(float(r["DISTANCE"])), int(float(r["TAB_NUMBER"] or 0)))
        except (ValueError, KeyError):
            continue


def _add(db, rows):
    db.executemany("INSERT INTO run VALUES (?,?,?,?,?,?,?,?,?)", rows)


def index(db):
    db.execute("CREATE INDEX run_id ON run (kind, selection)")
    db.execute("CREATE INDEX box_key ON run (kind, track, metres, box, day)")


def new_store(path):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE run (kind TEXT, selection INTEGER, day INTEGER, won INTEGER, placed INTEGER, "
               "logp REAL, track TEXT, metres INTEGER, box INTEGER)")
    return db


def build():
    """Download the files and turn them into one small local store."""
    FOLDER.mkdir(exist_ok=True)
    part = FOLDER / "history.part"
    part.unlink(missing_ok=True)
    db = new_store(part)
    try:
        names = files(date.today())
        for kind in KINDS.values():
            for name in names:
                target = FOLDER / f"ANZ_{kind}_{name}"
                try:
                    urllib.request.urlretrieve(SOURCE + target.name, target)
                except urllib.error.HTTPError as exc:
                    if exc.code == 404 and name == names[-1]:  # last month is not out yet
                        continue
                    raise
                if name.endswith(".zip"):
                    with zipfile.ZipFile(target) as z:
                        for member in z.namelist():
                            if member.endswith(".csv"):
                                with z.open(member) as raw:
                                    _add(db, rows_from(kind, io.TextIOWrapper(raw, "utf-8-sig")))
                else:
                    with open(target, encoding="utf-8-sig") as handle:
                        _add(db, rows_from(kind, handle))
                db.commit()
                target.unlink()
        index(db)
        db.commit()
    finally:
        db.close()
    part.replace(STORE)
    print("[history] ready", flush=True)


def _build_quietly():
    try:
        build()
    except Exception as exc:  # tried again on a later cycle
        print(f"[history] BUILD_FAILED ({type(exc).__name__})", flush=True)


def features(db, sport, field, track, metres, day):
    """field: [(selection, box number)]. Same eleven figures as the fitted model."""
    kind, base, out, known = KINDS[sport], 1 / len(field), [], 0
    for selection, box in field:
        h = db.execute("SELECT DISTINCT day, won, placed, logp, track, metres FROM run "
                       "WHERE kind = ? AND selection = ? AND day < ? ORDER BY day", (kind, selection, day)).fetchall()
        k, last = len(h), h[-6:]
        known += bool(h)
        same = [x for x in h if x[4] == track and x[5] == metres]
        won, starts = db.execute(  # only days before this race, and each run once
            "SELECT COALESCE(SUM(won), 0), COUNT(*) FROM (SELECT DISTINCT selection, day, won FROM run "
            "WHERE kind = ? AND track = ? AND metres = ? AND box = ? AND day < ?) AS d",
            (kind, track, metres, box, day)).fetchone()
        out.append([
            (sum(x[1] for x in h) + 5 * base) / (k + 5),
            (sum(x[2] for x in h) + 2) / (k + 5),
            (sum(x[1] for x in last) + 3 * base) / (len(last) + 3),
            sum(x[3] for x in last) / len(last) if last else math.log(base),
            last[-1][3] if last else math.log(base),
            (sum(x[1] for x in same) + 3 * base) / (len(same) + 3),
            (won + 30 * base) / (starts + 30),
            math.log1p(min(day - h[-1][0], 200)) if h else 0,
            0 if h else 1,
            math.log1p(k),
            (metres - h[-1][5]) / 100 if h else 0])
    return out, known


def pick(db, sport, field, track, metres, day):
    """(position in the field, chance), or None when too little is known."""
    if sport not in WEIGHTS or len(field) < 4:
        return None
    rows, known = features(db, sport, field, track, metres, day)
    if known * 2 < len(field):
        return None
    w = WEIGHTS[sport]
    z = [sum(b * (x - mu) / sd for x, b, mu, sd in zip(row, w["b"], w["mu"], w["sd"])) for row in rows]
    top = max(z)
    e = [math.exp(v - top) for v in z]
    best = max(range(len(e)), key=e.__getitem__)
    return best, e[best] / sum(e)


def make_picks(conn, db, now):
    """One History pick per race still to run. Saved once and never changed."""
    stamp = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
    races = conn.execute(
        "SELECT m.market_id, m.sport, m.venue, m.market_name, m.event_start_utc FROM market m "
        "WHERE m.sport IN ('GRY','TB') AND m.event_start_utc > ? AND m.event_start_utc <= ? "
        "AND m.market_id NOT IN (SELECT market_id FROM history_pick)",
        (stamp(now), stamp(now + AHEAD))).fetchall()
    made = 0
    for market_id, sport, venue, name, start in races:
        metres = re.search(r"(\d{3,4})\s*m\b", name or "")
        rows = conn.execute("SELECT selection_id, name, saddlecloth FROM runner WHERE market_id = ? "
                            "ORDER BY selection_id", (market_id,)).fetchall()
        if not metres or not rows:
            continue
        gone = {plain(r[0]) for r in conn.execute(
            "SELECT runner FROM race_result WHERE market_id = ? AND status = 'REMOVED' "
            "UNION SELECT runner FROM scratching WHERE market_id = ?", (market_id, market_id)).fetchall()}
        rows = [r for r in rows if plain(r[1]) not in gone]
        field = []
        for selection, runner, cloth in rows:
            number = re.match(r"\s*(\d+)\.", runner)
            field.append((selection, int(number.group(1)) if number else cloth or 0))
        local = now.fromisoformat(start.replace("Z", "+00:00")) + timedelta(hours=8)
        found = pick(db, sport, field, venue, int(metres.group(1)), local.date().toordinal())
        if not found:
            continue
        with conn:
            conn.execute("INSERT OR IGNORE INTO history_pick (market_id, runner, chance, made_at_utc) VALUES (?,?,?,?)",
                         (market_id, rows[found[0]][1], round(found[1], 4), stamp(now)))
        made += 1
    return made


def run(conn, now):
    """Called each cycle. Only on the server: the first call starts the download."""
    global _builder
    local = harness(conn, now)
    if not STORE.exists():
        if os.environ.get("RENDER") and not (_builder and _builder.is_alive()):
            _builder = threading.Thread(target=_build_quietly, daemon=True)
            _builder.start()
        return local
    db = sqlite3.connect(STORE)
    try:
        made = local + make_picks(conn, db, now)
    finally:
        db.close()
    if made:
        print(f"[history] {made} History pick(s)", flush=True)
    return made


def saved(conn, market_id):
    row = conn.execute("SELECT runner, chance FROM history_pick WHERE market_id = ?", (market_id,)).fetchone()
    if not row:
        return None
    out = {plain(r[0]) for r in conn.execute("SELECT runner FROM scratching WHERE market_id = ?", (market_id,)).fetchall()}
    return {"runner": row[0], "chance": row[1], "scratched": plain(row[0]) in out}


def harness_pick(field):
    """Smoothed rates against a one-in-field prior. No odds or external archive."""
    n = len(field)
    if n < 4 or sum(starts > 0 for _, starts, _ in field) * 2 < n:
        return None
    ranked = sorted((((wins + 4 / n) / (starts + 4), name) for name, starts, wins in field), reverse=True)
    if ranked[0][0] > ranked[1][0] and ranked[0][0] > 1 / n:
        return ranked[0][1], ranked[0][0] / sum(v for v, _ in ranked)


def harness(conn, now):
    stamp = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = conn.execute("""
        WITH past AS (
          SELECT i.selection_id, count(*) starts, sum(CASE WHEN r.status='WINNER' THEN 1 ELSE 0 END) wins
          FROM runner_id i JOIN market m ON m.market_id=i.market_id
          JOIN race_result r ON r.market_id=i.market_id AND r.runner=i.runner
          WHERE m.sport='HRN' AND m.event_start_utc < ? AND r.recorded_at_utc < ?
          AND r.status IN ('WINNER','LOSER') GROUP BY i.selection_id)
        SELECT m.market_id, u.name, coalesce(p.starts,0), coalesce(p.wins,0)
        FROM market m JOIN runner u ON m.market_id=u.market_id LEFT JOIN past p ON u.selection_id=p.selection_id
        WHERE m.sport='HRN' AND m.event_start_utc > ? AND m.event_start_utc <= ?
        AND NOT EXISTS (SELECT 1 FROM history_pick WHERE market_id=m.market_id)
        AND NOT EXISTS (SELECT 1 FROM scratching WHERE market_id=m.market_id AND runner=u.name)
        AND NOT EXISTS (SELECT 1 FROM race_result WHERE market_id=m.market_id AND runner=u.name AND status='REMOVED')
        """, (stamp(now),)*3 + (stamp(now + AHEAD),)).fetchall()
    fields = {}
    for mid, *entry in rows:
        fields.setdefault(mid, []).append(entry)
    picks = [(mid, *pick, stamp(now)) for mid, field in fields.items() if (pick := harness_pick(field))]
    if picks:
        with conn:
            conn.executemany("INSERT OR IGNORE INTO history_pick (market_id, runner, chance, made_at_utc) VALUES (?,?,?,?)", picks)
    return len(picks)
