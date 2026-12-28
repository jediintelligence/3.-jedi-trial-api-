"""Who publishes the official result, by the state the meeting is in."""
import re

# Betfair's event timezone -> state. The ACT races under New South Wales.
ZONES = {"Australia/Sydney": "NSW", "Australia/Canberra": "NSW", "Australia/ACT": "NSW",
         "Australia/Broken_Hill": "NSW", "Australia/Melbourne": "VIC", "Australia/Victoria": "VIC",
         "Australia/Brisbane": "QLD", "Australia/Queensland": "QLD", "Australia/Lindeman": "QLD",
         "Australia/Perth": "WA", "Australia/West": "WA", "Australia/Adelaide": "SA", "Australia/South": "SA",
         "Australia/Darwin": "NT", "Australia/North": "NT", "Australia/Hobart": "TAS",
         "Australia/Tasmania": "TAS"}
ALL = SPORTS = ("TB", "HRN", "GRY")
# (state, codes, body, the sites its results are accepted from). One row where the codes share a body.
ROWS = (
    ("NSW", ("TB",), "Racing NSW", ("racingnsw.com.au",)),
    ("NSW", ("HRN",), "Harness Racing NSW", ("hrnsw.com.au", "harness.org.au")),
    ("NSW", ("GRY",), "Greyhound Racing NSW", ("thedogs.com.au",)),
    ("VIC", ("TB",), "Racing Victoria", ("racing.com",)),
    ("VIC", ("HRN",), "Harness Racing Victoria", ("thetrots.com.au",)),
    ("VIC", ("GRY",), "Greyhound Racing Victoria", ("grv.org.au",)),
    ("QLD", ALL, "Racing Queensland", ("racingqueensland.com.au",)),
    ("WA", ALL, "Racing and Wagering WA", ("racingwa.com.au",)),
    ("SA", ("TB",), "Racing SA", ("racingsa.com.au",)),
    ("SA", ("HRN",), "Harness Racing SA", ("satrots.com.au", "harness.org.au")),
    ("SA", ("GRY",), "Greyhound Racing SA", ("greyhoundracingsa.com.au", "grsa.com.au")),
    ("TAS", ALL, "Tasracing", ("tasracing.com.au",)),
    ("NT", ("TB",), "Thoroughbred Racing NT", ("trnt.org.au",)),
    ("NT", ("GRY",), "Darwin Greyhound Association", ("darwingreyhounds.org",)),
)  # no NT harness row: no body was found, so nothing there can settle
DOMAINS = {}
for _state, _codes, _body, _sites in ROWS:
    DOMAINS.setdefault(_state, {}).update({code: _sites for code in _codes})


def pattern(domains):
    return r"^https?://([a-z0-9-]+\.)*(%s)(/|$)" % "|".join(d.replace(".", r"\.") for d in domains)


def every(sport):
    return sorted({d for state in DOMAINS.values() for d in state.get(sport, ())})


def seed(conn):
    """engine.py allows one address pattern per sport, so it gets every state's;
    the state itself is checked where a result is entered."""
    for sport in SPORTS:
        conn.execute("UPDATE settlement_authority SET official_domain = ?, url_pattern = ? "
                     "WHERE sport = ? AND market_type = 'MATCH'", ("racingwa.com.au", pattern(every(sport)), sport))


def remember(conn, market_id, zone, venue=None):
    state = state_of(zone, venue)
    if state:
        conn.execute("INSERT OR IGNORE INTO market_state (market_id, state) VALUES (?,?)", (market_id, state))


def domains_for(conn, market_id, sport):
    """The domains this meeting's result may come from, or None if it is not racing."""
    if sport not in SPORTS:
        return None
    row = conn.execute("SELECT state FROM market_state WHERE market_id = ?", (market_id,)).fetchone()
    return DOMAINS[row[0]].get(sport) if row else None


def check_market(conn, market_id, url):
    """No state, no settlement: a racing result needs the meeting's own body."""
    row = conn.execute("SELECT sport FROM market WHERE market_id = ?", (market_id,)).fetchone()
    if not row or row[0] not in SPORTS:
        return
    domains = domains_for(conn, market_id, row[0])
    if not domains:
        raise ValueError("this meeting has no known state and result body, so it cannot be settled")
    if not re.match(pattern(domains), url or ""):
        raise ValueError(f"the result for this meeting must come from {' or '.join(domains)}")


def check(conn, ticket_id, url):
    row = conn.execute("SELECT market_id FROM trial_ticket WHERE ticket_id = ?", (ticket_id,)).fetchone()
    if row:
        check_market(conn, row[0], url)


def backfill(conn, wa_venues):
    """Meetings stored before states were kept. The app only fetched WA then."""
    marks = ",".join("?" * len(wa_venues))
    for (market_id,) in conn.execute(
            f"SELECT market_id FROM market WHERE sport IN ('TB','HRN','GRY') AND LOWER(venue) IN ({marks}) "
            "AND market_id NOT IN (SELECT market_id FROM market_state)", tuple(sorted(wa_venues))).fetchall():
        conn.execute("INSERT OR IGNORE INTO market_state (market_id, state) VALUES (?, 'WA')", (market_id,))


NO_BODY = "no result body for this meeting, so it cannot be locked"


def lockable(conn, market_id):
    """False for a racing meeting nothing could ever settle. Other sports pass."""
    row = conn.execute("SELECT sport FROM market WHERE market_id = ?", (market_id,)).fetchone()
    return not row or row[0] not in SPORTS or bool(domains_for(conn, market_id, row[0]))


def out(sport, zone):
    """A code with no body in its state is left off altogether (NT harness)."""
    state = ZONES.get(zone)
    return bool(state and sport in SPORTS and sport not in DOMAINS[state])


# Betfair files Victorian meetings under Sydney time, so time alone cannot split them.
# A meeting on Sydney time needs a track named here, or it has no state: no lock, no settlement.
def _names(text):
    return frozenset(n.strip() for n in text.split(","))


SYDNEY_TIME = {
    "VIC": _names(
        "ballarat, bendigo, caulfield, flemington, moonee valley, the valley, sandown, sandown park, "
        "sandown hillside, sandown lakeside, cranbourne, pakenham, mornington, geelong, kilmore, kyneton, "
        "seymour, yarra valley, yarra glen, healesville, warragul, traralgon, sale, moe, bairnsdale, "
        "stony creek, stawell, horsham, ararat, warrnambool, hamilton, casterton, coleraine, camperdown, "
        "colac, terang, swan hill, mildura, echuca, kerang, shepparton, wangaratta, benalla, wodonga, "
        "the meadows, meadows, melton, maryborough, cobram, shepparton, charlton, ouyen, boort, st arnaud"),
    "TAS": _names("hobart, launceston, devonport, elwick, mowbray, spreyton, burnie, king island"),
    "NSW": _names(
        "randwick, royal randwick, rosehill, rosehill gardens, warwick farm, canterbury, canterbury park, "
        "newcastle, gosford, wyong, hawkesbury, kembla grange, goulburn, canberra, queanbeyan, scone, "
        "muswellbrook, tamworth, armidale, grafton, lismore, ballina, casino, murwillumbah, coffs harbour, "
        "port macquarie, kempsey, taree, tuncurry, bowraville, dubbo, orange, bathurst, mudgee, parkes, "
        "forbes, cowra, young, wagga, wagga wagga, albury, corowa, leeton, griffith, narrandera, moruya, "
        "sapphire coast, nowra, menangle, penrith, wentworth park, richmond, maitland, cessnock, "
        "the gardens, bulli, dapto, lithgow, gunnedah, inverell, moree, narrabri, broken hill, "
        "tabcorp park menangle, newcastle paceway, riverina paceway, temora"),
}
SHARED_TIME = ("Australia/Sydney", "Australia/Melbourne", "Australia/Hobart", "Australia/Canberra", "Australia/ACT")


def state_of(zone, venue):
    """The meeting's state. For Sydney time the track decides; an unknown track has none."""
    if zone not in SHARED_TIME:
        return ZONES.get(zone)
    name = str(venue or "").strip().lower()
    for state, tracks in SYDNEY_TIME.items():
        if name in tracks:
            return state
    return None


def correct(conn):
    """Re-derive states stored from the time zone alone."""
    for market_id, venue, held in conn.execute(
            "SELECT s.market_id, m.venue, s.state FROM market_state s JOIN market m ON m.market_id = s.market_id "
            "WHERE s.state IN ('NSW','VIC','TAS')").fetchall():
        right = state_of("Australia/Sydney", venue)
        if right is None:
            conn.execute("DELETE FROM market_state WHERE market_id = ?", (market_id,))
        elif right != held:
            conn.execute("UPDATE market_state SET state = ? WHERE market_id = ?", (right, market_id))
