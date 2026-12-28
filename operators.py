"""Seed rows for operator_registry. Loaded by db.init_db()."""


# Stage 2 check, Sat 26 Dec 2026. OK means the live site and its terms page both loaded.
# Deep links are landing pages: no per-market link format has been verified.
CHECKED_AT = "2026-12-26T09:35:00Z"
_RACING = ["Horse racing", "Greyhounds", "Harness racing"]


def _op(name, health="UNVERIFIED", note="", link=None, terms=None, sports=(),
        commission=0.00, preferred_singles=0, supports_multis=0, futures=False):
    return {
        "name": name,
        "health": health,
        "note": note,
        "deep_link_template": link,
        "terms_url": terms,
        "sports": list(sports),
        "verified_by": "Claude" if health == "OK" else None,
        "verified_at": CHECKED_AT if health == "OK" else None,
        "health_checked_at": CHECKED_AT,
        "commission": commission,
        "market_types": ["MATCH", "FUTURES"] if futures else ["MATCH"],
        "preferred_singles": preferred_singles,
        "supports_multis": supports_multis,
    }


OPERATORS = [
    _op("Betfair AU", commission=0.05, preferred_singles=1,
        note="Site blocked the checker's location. Check from Australia."),
    _op("Palmerbet", health="OK", futures=True,
        link="https://www.palmerbet.com/", supports_multis=1,
        terms="https://www.palmerbet.com/content/terms-conditions",
        sports=_RACING + ["American football", "Australian rules", "Basketball", "Boxing",
                          "Cricket", "Martial arts", "Rugby league", "Soccer", "Tennis"]),
    _op("TopSport", health="DEAD", note="Moved into Betr. The TopSport address opens Betr."),
    _op("Boombet", health="DEAD", note="Ceased operating."),
    _op("PointsBet", preferred_singles=1,
        terms="https://pointsbet.com.au/terms-and-conditions",
        note="Pages never finished loading for the checker."),
    _op("bet365", health="OK", supports_multis=1, futures=True,
        link="https://www.bet365.com.au/",
        terms="https://help.bet365.com.au/s/en-au/terms-and-conditions",
        sports=_RACING + ["American football", "Australian rules", "Baseball", "Basketball",
                          "Boxing", "Cricket", "Cycling", "Darts", "Esports", "Golf",
                          "Ice hockey", "MMA", "Motor sports"]),
    _op("Sportsbet", supports_multis=1, futures=True,
        terms="https://helpcentre.sportsbet.com.au/hc/en-us/articles/115004802547-Sportsbet-Rules-Terms-Conditions",
        note="Live site blocked the checker's location. Check from Australia."),
    _op("Ladbrokes", supports_multis=1, futures=True,
        note="Site blocked the checker's location. Check from Australia."),
    _op("Betr", note="Added 26 Dec. Not checked yet."),
]
BY_ID = {op["name"].lower().replace(" ", "_"): op for op in OPERATORS}

# Buttons on the boards. Put a web address in "url" to switch one on.
BUTTONS = [{"id": key, "name": op["name"], "url": ""} for key, op in BY_ID.items() if op["health"] != "DEAD"]
