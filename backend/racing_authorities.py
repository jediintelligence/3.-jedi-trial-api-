"""Who publishes the official result, by the state the meeting is in."""
import re

import engine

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


# Tracks whose state is not in doubt, so the owner is not asked about them.
_KNOWN = {
    "NSW": "bowraville|gosford|gosford city|grafton|lismore|maitland|randwick|rosehill|warwick farm|canterbury|newcastle|wyong|kembla grange|hawkesbury|wentworth park|the gardens|richmond|menangle|bathurst|dubbo|tamworth|wagga|ballina|port macquarie|taree|nowra|goulburn|bulli|casino|muswellbrook|scone|mudgee|orange|albury|canberra|coffs harbour|corowa|gunnedah|illawarra grange|inverell|leeton|parkes|richmond straight|sapphire coast|armidale|braidwood|cooma|coonabarabran|coonamble|cootamundra|cowra|deniliquin|forbes|gilgandra|glen innes|griffith|gundagai|harden|hillston|holbrook|junee|kempsey|lithgow|lockhart|moree|moruya|moulamein|murwillumbah|narrabri|narrandera|narromine|nyngan|queanbeyan|quirindi|temora|tocumwal|tumbarumba|tumut|tuncurry|walcha|warialda|wauchope|west wyalong|broken hill|penrith|blayney",
    "VIC": "ballarat|bendigo|stony creek|warrnambool|yarra valley|flemington|caulfield|moonee valley|sandown|sandown hillside|sandown lakeside|sandown park|geelong|cranbourne|mornington|pakenham|sale|seymour|mildura|horsham|shepparton|warragul|traralgon|the meadows|healesville|melton|kilmore|echuca|wangaratta|hamilton|burrumbeet|charlton|hanging rock|ararat|avoca|bairnsdale|benalla|camperdown|casterton|cobram|colac|coleraine|donald|dunkeld|edenhope|kerang|kyneton|manangatang|mansfield|moe|mortlake|murtoa|nhill|ouyen|penshurst|st arnaud|stawell|swan hill|tatura|terang|warracknabeal|werribee|wodonga|boort",
    "QLD": "q straight|q1 lakeside|q2 parklands|q lakeside|q parklands|doomben|eagle farm|ipswich|toowoomba|rockhampton|townsville|mackay|cairns|gold coast|sunshine coast|beaudesert|albion park|capalaba|redcliffe|atherton|bundaberg|charleville|chinchilla|cloncurry|cunnamulla|dalby|emerald|gatton|gladstone|goondiwindi|gympie|innisfail|kilcoy|kingaroy|longreach|mareeba|mount isa|nanango|roma|st george|stanthorpe|thangool|warwick|marburg",
    "SA": "angle park|murray bridge straight|naracoorte|victor harbor|morphettville|murray bridge|gawler|mount gambier|port augusta|port lincoln|port pirie|globe derby|strathalbyn|balaklava|bordertown|kangaroo island|oakbank|penola|whyalla|morphettville parks|kapunda",
    "WA": "bunbury|pinjarra|ascot|belmont|northam|geraldton|albany|kalgoorlie|cannington|mandurah|gloucester park|york|narrogin|broome|esperance|wagin|busselton|carnarvon|collie|moora|pingrup|port hedland|roebourne|toodyay|leonora|laverton|kellerberrin",
    "TAS": "launceston|hobart|devonport|mowbray|longford|king island|st marys|carrick|burnie",
    "NT": "darwin|alice springs",
}
KNOWN = {name: state for state, names in _KNOWN.items() for name in names.split("|")}


def place_known(conn):
    for (name,) in conn.execute("SELECT name FROM track WHERE state IS NULL").fetchall():
        if name in KNOWN:
            map_track(conn, name, KNOWN[name])


def seed(conn):
    """engine.py allows one address pattern per sport, so it gets every state's;
    the state itself is checked where a result is entered."""
    for sport in SPORTS:
        conn.execute("UPDATE settlement_authority SET official_domain = ?, url_pattern = ? "
                     "WHERE sport = ? AND market_type = 'MATCH'", ("racingwa.com.au", pattern(every(sport)), sport))


# A track's state is what the owner said it is. The time zone is used only when the feed names no track.
UNSPLIT = ("Australia/Sydney", "Australia/Canberra", "Australia/ACT")


def zone_state(zone):
    return None if zone in UNSPLIT else ZONES.get(zone)


def remember_all(conn, meetings):
    """meetings: [(market_id, zone, venue)]. A new track is kept without a state and asked about."""
    held = {r[0]: r[1] for r in conn.execute("SELECT name, state FROM track").fetchall()}
    new, stated = [], []
    for market_id, zone, venue in meetings:
        name = str(venue or "").strip().lower()
        if not name:
            state = zone_state(zone)
        else:
            if name not in held:
                held[name] = KNOWN.get(name)
                new.append((name, zone, held[name], engine.now_utc()))
            state = held[name]
        if state:
            stated.append((market_id, state))
    conn.executemany("INSERT OR IGNORE INTO track (name, zone, state, seen_at_utc) VALUES (?,?,?,?)", new)
    conn.executemany("INSERT OR IGNORE INTO market_state (market_id, state) VALUES (?,?)", stated)
    waiting = sorted(n for n, state in held.items() if not state)
    if waiting:
        print(f"[tracks] unmatched: {', '.join(waiting)}", flush=True)


def remember(conn, market_id, zone, venue=None):
    remember_all(conn, [(market_id, zone, venue)])


def map_track(conn, name, state):
    """The owner says which state a returned track is in."""
    if state not in DOMAINS:
        raise ValueError(f"state must be one of {', '.join(DOMAINS)}")
    if not conn.execute("UPDATE track SET state = ? WHERE name = ?", (state, name)).rowcount:
        raise ValueError("the feed has not returned that track")
    for (market_id,) in conn.execute("SELECT market_id FROM market WHERE sport IN ('TB','HRN','GRY') "
                                     "AND LOWER(TRIM(venue)) = ?", (name,)).fetchall():
        conn.execute("INSERT INTO market_state (market_id, state) VALUES (?,?) "
                     "ON CONFLICT (market_id) DO UPDATE SET state = excluded.state", (market_id, state))


def unmatched(conn):
    return [r[0] for r in conn.execute("SELECT name FROM track WHERE state IS NULL ORDER BY name").fetchall()]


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

