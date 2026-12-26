"""Seed rows for operator_registry. Not yet loaded: waiting on engine.py's schema."""


def _op(name, commission=0.00, preferred_singles=0, supports_multis=0, futures=False):
    return {
        "name": name,
        "health": "UNVERIFIED",
        "commission": commission,
        "market_types": ["MATCH", "FUTURES"] if futures else ["MATCH"],
        "preferred_singles": preferred_singles,
        "supports_multis": supports_multis,
    }


OPERATORS = [
    _op("Betfair AU", commission=0.05, preferred_singles=1),
    _op("Palmerbet"),
    _op("TopSport"),
    _op("Boombet"),
    _op("PointsBet", preferred_singles=1),
    _op("bet365", supports_multis=1, futures=True),
    _op("Sportsbet", supports_multis=1, futures=True),
    _op("Ladbrokes", supports_multis=1, futures=True),
]
