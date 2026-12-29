"""What each agent says with no model: plain rules, same shape as a model's answer."""
import agent_read
import fusion

from backend.plugins import registry


def _answer(probabilities=None, veto=(), note=""):
    return {"probabilities": probabilities or {}, "veto": list(veto), "note": note}


def _plugin(sheet, name, market_id):
    return registry.run(name, market_id, sheet["plugins"])


def _prices(sheet, market_id):
    return {r: v["price"] for r, v in _plugin(sheet, "get_live_odds", market_id).get("runners", {}).items()}


def _market(sheet, market_id):
    if sheet["scope"] != "SHARED":
        if sheet["name"] == "AFL_FORM":
            from backend import afl, dispatch, store
            def forecast(conn):
                row = conn.execute("SELECT event_start_utc FROM market WHERE market_id=? AND sport='AFL'",
                                   (market_id,)).fetchone()
                return afl.matched(conn, row[0], dispatch.live_runners(conn, market_id)) if row else None
            pick = store.run(forecast)
            if pick:
                return _answer(pick, note="Frozen AFL team ratings. Draws count half.")
        return _answer(note="No independent sport forecast available.")
    prices = _prices(sheet, market_id)
    book = fusion.devig(prices)[0] if prices else None
    if not book:
        return _answer(note="No usable prices, so no read.")
    return _answer({r: round(p, 4) for r, p in book.items()}, note="Market share with the margin removed.")


def _skeptic(sheet, market_id):
    """Sees no price, so with no model it has no case to make."""
    return _answer(note="No AI was asked, so there is no case against.")


def _racecard(sheet, market_id, scorers):
    rows = _plugin(sheet, "get_runner_profile", market_id).get("runners", [])
    rows = [{**r, "form_record": _form(r["form_record"])} for r in rows]
    read = agent_read._probabilities(rows, scorers) if rows else None
    if not read:
        return _answer(note="Not enough racecard data, so no read.")
    names = {r["selection_id"]: r["name"] for r in rows}
    return _answer({names[s]: round(p, 4) for s, p in read.items()}, note="Racecard rule, not yet tested.")


def _form(stored):
    import json
    try:
        return json.loads(stored) if stored else None
    except ValueError:
        return None


def _structure(sheet, market_id):
    return _racecard(sheet, market_id, agent_read.RULES[sheet["name"]])


def _weather(sheet, market_id):
    sky = _plugin(sheet, "get_weather_track", market_id).get("conditions")
    scorers = []
    if sky and sky["wet"] and _sport(market_id) == "TB":
        scorers.append(agent_read._weight)
    if sky and sky["windy"] and _sport(market_id) in ("TB", "HRN", "GRY"):
        scorers.append(agent_read._barrier)
    if not scorers:
        return _answer(note="Calm, dry or unknown: nothing to separate the field.")
    return _racecard(sheet, market_id, scorers)


def _sport(market_id):
    from backend import store
    row = store.run(lambda c: c.execute("SELECT sport FROM market WHERE market_id = ?", (market_id,)).fetchone())
    return row[0] if row else None


def _scratchings(sheet, market_id):
    found = _plugin(sheet, "get_scratchings", market_id)
    if not found.get("available"):
        return _answer(note="The field has not been read yet, so nothing is ruled out.")
    gone = [s["runner"] for s in found["scratched"]]
    return _answer(veto=gone, note=f"{len(gone)} scratched since the earlier fetch.")


def _coach(sheet, market_id):
    return _answer(note="The coach reads results after they are settled.")


def _drift(sheet, market_id):
    """How far each runner's market share moved since the last fetch. The level stays in the fusion."""
    found = _plugin(sheet, "get_live_odds", market_id).get("runners", {})
    both = {r: v for r, v in found.items() if v.get("previous_price")}
    now = fusion.devig({r: v["price"] for r, v in both.items()})[0] if both else None
    before = fusion.devig({r: v["previous_price"] for r, v in both.items()})[0] if both else None
    if not now or not before:
        return {**_answer(note="No earlier price yet, so no drift."), "drift": {}}
    moved = {r: round(now[r] - before[r], 4) for r in now if abs(now[r] - before[r]) >= 0.0005}
    return {**_answer(note=f"{len(moved)} runner(s) moved since the last fetch."), "drift": moved,
            "shares": {r: [round(before[r], 4), round(now[r], 4)] for r in moved}}


PATHS = {"structure": _structure, "form": _structure, "market": _market, "skeptic": _skeptic, "drift": _drift,
         "weather": _weather, "scratchings": _scratchings, "coach": _coach}


def read(sheet, market_id):
    return PATHS[sheet["rules_path"]](sheet, market_id)
