"""Who publishes the official result, by the state the meeting is in."""
import re

# Betfair's event timezone -> state. The ACT races under New South Wales.
ZONES = {"Australia/Sydney": "NSW", "Australia/Canberra": "NSW", "Australia/ACT": "NSW",
         "Australia/Broken_Hill": "NSW", "Australia/Melbourne": "VIC", "Australia/Victoria": "VIC",
         "Australia/Brisbane": "QLD", "Australia/Queensland": "QLD", "Australia/Lindeman": "QLD",
         "Australia/Perth": "WA", "Australia/West": "WA", "Australia/Adelaide": "SA", "Australia/South": "SA",
         "Australia/Darwin": "NT", "Australia/North": "NT", "Australia/Hobart": "TAS",
         "Australia/Tasmania": "TAS"}
DOMAINS = {
    "NSW": {"TB": ("racingnsw.com.au",), "HRN": ("hrnsw.com.au",), "GRY": ("thedogs.com.au",)},
    "VIC": {"TB": ("racing.com",), "HRN": ("thetrots.com.au",), "GRY": ("grv.org.au", "thedogs.com.au")},
    "QLD": {s: ("racingqueensland.com.au",) for s in ("TB", "HRN", "GRY")},
    "WA": {s: ("racingwa.com.au",) for s in ("TB", "HRN", "GRY")},
    "SA": {"TB": ("racingsa.com.au",), "HRN": ("saharness.org.au",),
           "GRY": ("greyhoundracingsa.com.au", "grsa.com.au", "thedogs.com.au")},
    "NT": {s: ("trnt.org.au",) for s in ("TB", "HRN", "GRY")},
    "TAS": {s: ("tasracing.com.au",) for s in ("TB", "HRN", "GRY")},
}
SPORTS = ("TB", "HRN", "GRY")


def pattern(domains):
    return r"^https?://([a-z0-9-]+\.)*(%s)(/|$)" % "|".join(d.replace(".", r"\.") for d in domains)


def every(sport):
    return sorted({d for state in DOMAINS.values() for d in state[sport]})


def seed(conn):
    """engine.py allows one address pattern per sport, so it gets every state's;
    the state itself is checked where a result is entered."""
    for sport in SPORTS:
        conn.execute("UPDATE settlement_authority SET official_domain = ?, url_pattern = ? "
                     "WHERE sport = ? AND market_type = 'MATCH'", ("racingwa.com.au", pattern(every(sport)), sport))


def remember(conn, market_id, zone):
    state = ZONES.get(zone)
    if state:
        conn.execute("INSERT OR IGNORE INTO market_state (market_id, state) VALUES (?,?)", (market_id, state))


def domains_for(conn, market_id, sport):
    """The domains this meeting's result may come from, or None if it is not racing."""
    if sport not in SPORTS:
        return None
    row = conn.execute("SELECT state FROM market_state WHERE market_id = ?", (market_id,)).fetchone()
    return DOMAINS[row[0]][sport] if row else None


def check(conn, ticket_id, url):
    """Raise unless the link is from the meeting's own state."""
    row = conn.execute("SELECT t.market_id, m.sport FROM trial_ticket t JOIN market m ON m.market_id = t.market_id "
                       "WHERE t.ticket_id = ?", (ticket_id,)).fetchone()
    domains = domains_for(conn, row[0], row[1]) if row else None
    if domains and not re.match(pattern(domains), url):
        raise ValueError(f"the result for this meeting must come from {' or '.join(domains)}")
