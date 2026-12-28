import re

"""What is fetched. Sports are matched by Betfair's own names; ids are read at boot."""
RACING = ("TB", "HRN", "GRY")
RAIL = ("TB", "HRN", "GRY", "AFL", "NRL", "NBA", "TENNIS", "CRICKET", "COMBAT")
NAMES = {"TB": "Horse", "HRN": "Harness", "GRY": "Greyhound", "AFL": "AFL", "NRL": "NRL", "NBA": "NBA",
         "TENNIS": "Tennis", "CRICKET": "Cricket", "COMBAT": "UFC and boxing"}
TEMPORARY = ("HRN",)  # until World Championships is named
# Betfair event type name -> sport. Any type not listed is ignored.
EVENT_TYPES = {"Australian Rules": "AFL", "Rugby League": "NRL", "Basketball": "NBA", "Tennis": "TENNIS",
               "Cricket": "CRICKET", "Boxing": "COMBAT", "Mixed Martial Arts": "COMBAT"}
# Every name the feed returns is kept. These five start switched on; all else starts off.
SEEDED = {"AFL": r"^AFL$", "NRL": r"^NRL$", "NBA": r"^NBA( 20\d\d.*)?$", "CRICKET": r"(Big Bash|\bBBL\b)", "COMBAT": r"\bUFC\b",
          # The summer events and the Slams carry no ATP or WTA in their names. Recheck before January.
          "TENNIS": r"\b(ATP|WTA)\b|Australian Open|French Open|Roland Garros|Wimbledon|US Open|United Cup|"
                    r"Brisbane|Sydney|Adelaide|Melbourne Summer"}
NOT_SEEDED = r"(Women's Big Bash|\bWBBL\b|Challenger|Doubles|ITF|Qualif)"


EVEN = (1.70, 2.30)  # both sides of a line must sit inside this


def even_line(prices):
    """A handicap market is a ladder of lines. {label: price} of the one pair
    nearest even money, team A at -x against team B at +x, or {} if none."""
    sides = {}
    for label, price in prices.items():
        found = re.match(r"^(.*?)(?: ([+-]\d+(?:\.\d+)?))?$", label)
        sides[(found.group(1), float(found.group(2) or 0))] = (label, price)
    pairs = [(abs(a[1] - b[1]), a[0], b[0], a[1], b[1])
             for (team, line), a in sides.items() for (other, against), b in sides.items()
             if team < other and against == -line and all(EVEN[0] <= x[1] <= EVEN[1] for x in (a, b))]
    if not pairs:
        return {}
    _, first, second, p, q = min(pairs)
    return {first: p, second: q}


PRICE_TOLERANCE = 0.03


def price_check(prices):
    """De-vigged chance times back price, the same for every runner: one over the
    book. It should be within PRICE_TOLERANCE of 1."""
    return 1 / sum(1 / p for p in prices.values())


def seeded(sport, name):
    return bool(sport in SEEDED and re.search(SEEDED[sport], name, re.I) and not re.search(NOT_SEEDED, name, re.I))


NEEDS_FORM = ("GRY",)  # no form source yet: price arithmetic only until one exists
FUTURES_ONLY = ("AFL", "NRL")
MATCH_CODES = ["MATCH_ODDS"]
LINE_CODES = ["HANDICAP"]
NO_LINES = ("TENNIS",)  # its ladder is minus lines for both players: no two sides to pair
FUTURES_CODES = ["OUTRIGHT_WINNER", "WINNER", "TOURNAMENT_WINNER"]
# Futures only where an authority can settle them, with the season's last day.
FUTURES = {"AFL": "2027-10-02T12:00:00Z", "NRL": "2027-10-03T12:00:00Z"}
RACING_HOURS, MATCH_DAYS = 48, 8
TICKET_HOURS = 24
STATES_PREFIX = "Australia/"

# Result authorities: (sport, name, domain shown, address pattern)
_WEB = r"^https?://([a-z0-9-]+\.)*({})(/|$)"
AUTHORITIES = [(sport, name, domains[0], _WEB.format("|".join(d.replace(".", r"\.") for d in domains)))
               for sport, name, domains in (
                   ("AFL", "AFL Official", ("afl.com.au",)), ("NRL", "NRL Official", ("nrl.com",)),
                   ("NBA", "NBA Official", ("nba.com",)), ("CRICKET", "Cricket Australia", ("cricket.com.au",)),
                   ("TENNIS", "ATP and WTA", ("atptour.com", "wtatennis.com")),
                   ("COMBAT", "UFC and BoxRec", ("ufc.com", "boxrec.com")))]


def seed_authorities(conn):
    for sport, name, domain, pattern in AUTHORITIES:
        for market_type in ("MATCH", "LINE"):
            conn.execute("INSERT OR IGNORE INTO settlement_authority VALUES (?,?,?,?,?,?,?)",
                         (sport, market_type, name, domain, pattern, "owner", "2026-12-28T00:00:00Z"))
