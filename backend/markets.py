"""What is fetched. Sports are matched by Betfair's own names; ids are read at boot."""
import re

RACING = ("TB", "HRN", "GRY")
RAIL = ("TB", "HRN", "GRY", "AFL", "NRL", "NBA", "TENNIS", "CRICKET", "COMBAT")
NAMES = {"TB": "Horse", "HRN": "Harness", "GRY": "Greyhound", "AFL": "AFL", "NRL": "NRL", "NBA": "NBA",
         "TENNIS": "Tennis", "CRICKET": "Cricket", "COMBAT": "UFC and boxing"}
TEMPORARY = ("HRN",)  # until World Championships is named
# Betfair event type name -> sport. Any type not listed is ignored.
EVENT_TYPES = {"Australian Rules": "AFL", "Rugby League": "NRL", "Basketball": "NBA", "Tennis": "TENNIS",
               "Cricket": "CRICKET", "Boxing": "COMBAT", "Mixed Martial Arts": "COMBAT"}
# Competitions allowed, matched against Betfair's competition name. None: every one.
COMPETITIONS = {
    "AFL": r"^(AFL|AFL Premiership|Australian Football League)( 20\d\d)?$",
    "NRL": r"^(NRL|NRL Premiership|National Rugby League)( 20\d\d)?$",
    "NBA": r"^NBA( 20\d\d.*)?$",
    "CRICKET": r"(Big Bash|One Day International|Twenty20 International|T20 International)",
    "TENNIS": r"(\bATP\b|\bWTA\b|Australian Open|French Open|Wimbledon|US Open)",
    "COMBAT": None,
}
BLOCKED = r"(Women's Big Bash|Under \d\d|U\d\d\b|Challenger|ITF|Doubles|Reserves|Pre.?Season)"
MARKET_ONLY = ("COMBAT",)  # no telemetry, so never a model read
MATCH_CODES = ["MATCH_ODDS"]
LINE_CODES = ["HANDICAP"]
FUTURES_CODES = ["OUTRIGHT_WINNER", "WINNER", "TOURNAMENT_WINNER"]
# Futures only where an authority can settle them, with the season's last day.
FUTURES = {"AFL": "2027-09-25T12:00:00Z", "NRL": "2027-10-03T12:00:00Z"}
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


def allowed(sport, competition):
    pattern = COMPETITIONS[sport]
    if competition and re.search(BLOCKED, competition, re.I):
        return False
    return pattern is None or bool(competition and re.search(pattern, competition, re.I))


def seed_authorities(conn):
    for sport, name, domain, pattern in AUTHORITIES:
        for market_type in ("MATCH", "LINE"):
            conn.execute("INSERT OR IGNORE INTO settlement_authority VALUES (?,?,?,?,?,?,?)",
                         (sport, market_type, name, domain, pattern, "owner", "2026-12-28T00:00:00Z"))
