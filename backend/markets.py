import re

"""What is fetched. Sports are matched by Betfair's own names; ids are read at boot."""
RACING = ("TB", "HRN", "GRY")
RAIL = ("TB", "HRN", "GRY", "AFL", "NRL", "NBA", "TENNIS", "CRICKET", "COMBAT")
NAMES = {"TB": "Horse", "HRN": "Harness", "GRY": "Greyhound", "AFL": "AFL", "NRL": "NRL", "NBA": "NBA", "WNBL": "WNBL",
         "TENNIS": "Tennis", "CRICKET": "Cricket", "COMBAT": "UFC and boxing"}
TEMPORARY = ("HRN",)  # until World Championships is named
# Betfair event type name -> sport. Any type not listed is ignored.
EVENT_TYPES = {"Australian Rules": "AFL", "Rugby League": "NRL", "Basketball": "NBA", "Tennis": "TENNIS",
               "Cricket": "CRICKET", "Boxing": "COMBAT", "Mixed Martial Arts": "COMBAT"}
NO_LEAGUE = "Fights with no league named"  # boxing is often listed without a competition
# Every name the feed returns is kept. These five start switched on; all else starts off.
SEEDED = {"AFL": r"^AFL$", "NRL": r"^NRL$", "NBA": r"^NBA( 20\d\d.*)?$", "CRICKET": r"(Big Bash|\bBBL\b)", "COMBAT": r"\bUFC\b|Boxing|" + NO_LEAGUE,
          # The summer events and the Slams carry no ATP or WTA in their names. Recheck before January.
          "TENNIS": r"\b(ATP|WTA)\b|Australian Open|French Open|Roland Garros|Wimbledon|US Open|United Cup|"
                    r"Brisbane|Sydney|Adelaide|Melbourne Summer|Hobart|Auckland"}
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


# Prices are pulled per market once it is this close to its start, and again this often.
PRICE_WINDOW_MINUTES, PRICE_EVERY_MINUTES = 30, 5  # how close to start; how often it is checked
# Twelve fetches a day, each kind with its own counter so none can block another:
# two set cycles (the governor's count), seven price pulls (tapped locks draw on
# these) and three closing prices.
CYCLES_A_DAY = 2
PRICE_PULLS_A_DAY, PRICE_PULL_GAP_MINUTES, PRICE_PULL_CAP = 300, 4, 40
# One pull: the five nearest jumps, then three of the nearest other sport, so a
# multi can have legs from two sports.
PULL_NEAREST, PULL_OTHER_SPORT, OTHER_SPORT_HOURS = 30, 10, 24
# The sweep prices everything a board could show: soon-to-start often, the rest hourly.
SWEEP_EVERY_MINUTES, SWEEP_SOON_HOURS, SWEEP_SOON_MINUTES, SWEEP_LATER_MINUTES = 10, 2, 15, 60
SWEEP_CAP, SWEEP_BATCH = 200, 40
PULL_LEAD_MINUTES = 15     # a pull waits until the nearest jump is this close, leaving time to lock
STALE_AFTER_MINUTES = 30   # an older price is shown as STALE and cannot be acted on
FUTURES_CAP = 20           # priced once a cycle, nearest to resolution first
BOOK_RANGE = (1.00, 1.15)  # the raw back book a market must sit in, before de-vig
PP_TOLERANCE = 0.15        # secondary check, logged only: p x price against 1/coverage


def quote(runner):
    """(back, lay, matched), or None for a runner with no real price: a side that
    is missing or has no size. Matched is stored but never judged: the delayed
    Betfair key reports 0 for every runner."""
    ex, sides = runner.get("ex", {}), []
    for side in ("availableToBack", "availableToLay"):
        best = (ex.get(side) or [{}])[0]
        if not (best.get("price") or 0) > 1.0 or not (best.get("size") or 0) > 0:
            return None
        sides.append(best["price"])
    return sides[0], sides[1], runner.get("totalMatched") or 0.0


def mid(back, lay):
    """One over the average of the two implied probabilities."""
    return 2 / (1 / back + 1 / lay) if lay else back


def book(backs):
    return sum(1 / price for price in backs)


def book_ok(backs):
    backs = list(backs)
    return len(backs) >= 2 and BOOK_RANGE[0] <= book(backs) <= BOOK_RANGE[1]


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
TICKET_HOURS = 48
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
