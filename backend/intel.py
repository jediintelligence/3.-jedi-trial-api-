"""The engine's job sheet: what each AI is for, what it looks for, where it would
research, and how it has really done. Nothing here changes a pick or a lock.

A source marked False is wanted but not connected. No agent is said to read it."""
import os
import time

import engine

from backend import evidence, store

WEATHER_FEED = ("MET Norway: track and wind at the start", True)
RACECARD = ("Racecard: draw, weight, rider or driver, recent finishes", True)

# sport: (name, form looks for, set-up looks for, research wanted)
SPORTS = {
    "TB": ("thoroughbred", ["Recent finishes, newest counting most", "Times and margins against the same class",
                            "Fitness: days since the last run", "Horses going up or down in class"],
           ["Barrier at this track and distance", "Weight carried against recent runs", "Track rating: wet or dry record",
            "Likely pace in the race"],
           [RACECARD, ("Stewards' reports: checked, slow away, vet notes", False), ("Sectional times", False),
            ("Gear changes and trials", False)]),
    "HRN": ("harness", ["Mile rates at this distance", "Recent finishes", "Driver and trainer form", "Breaking gait"],
            ["Front row or back row draw", "Mobile or standing start", "Track size and lead advantage", "Conditions"],
            [RACECARD, ("Stewards' reports", False), ("Mile rates and sectionals", False)]),
    "GRY": ("greyhound", ["First split speed", "Recent finishes and times", "Days between runs", "Grade changes"],
            ["Box draw against running style", "Weight change", "Track record at the distance", "Interference risk"],
            [("Starts and box results by track since 2024 (Betfair archive)", True), ("Split times and run comments", False)]),
    "AFL": ("AFL", ["Recent scores and margins", "Home and away record", "Days of rest"],
            ["Venue and travel", "Selected team and late outs", "Wet weather"],
            [("Squiggle: results and fixtures", True), ("Team lists and late outs", False), ("Injury list", False)]),
    "NRL": ("NRL", ["Recent scores and margins", "Home and away record", "Days of rest"],
            ["Venue and travel", "Named team, halves and hooker", "Wet weather"],
            [("Results feed", False), ("Team lists and late changes", False), ("Injury and suspension list", False)]),
    "NBA": ("basketball", ["Recent scores", "Home and road record", "Back to back games"],
            ["Travel and rest", "Starters and injury report", "Pace match-up"],
            [("Results feed", False), ("Official injury report", False), ("Starting line-ups", False)]),
    "TENNIS": ("tennis", ["Recent match results", "Record on this surface", "Time spent on court lately"],
               ["Surface and conditions", "Rest and travel", "Retirement and injury risk"],
               [("Results and rankings feed", False), ("Order of play and withdrawals", False)]),
    "CRICKET": ("one-day cricket", ["Recent results", "Batting and bowling form", "Record at the ground"],
                ["Pitch and toss", "Selected eleven", "Rain risk"],
                [("Scores feed", False), ("Team news", False), ("Pitch reports", False)]),
    "COMBAT": ("UFC and boxing", ["Recent bouts and how they ended", "Strength of opposition", "Time since the last bout"],
               ["Style match-up, reach and stance", "Weigh-in and late notice", "Rounds scheduled"],
               [("Records feed", False), ("Weigh-ins and replacements", False)]),
}

SHARED = {
    "WEATHER": ("Say when rain or wind changes who is favoured, and stay silent when it does not.",
                ["Wet track", "Strong wind at the start", "Which runners it helps or hurts"],
                [WEATHER_FEED, ("Official track rating at the course", False)]),
    "SCRATCHINGS": ("Never let a withdrawn runner stay in a pick.",
                    ["Runners gone since the last fetch", "Late notes typed on the card"],
                    [("Field read at each price fetch", True), ("Stewards' late scratchings feed", False),
                     ("News feed", False)]),
    "PRICE": ("Show where the money has moved between fetches, so no pick is taken at a stale price.",
              ["Prices shortening or drifting", "A price below the floor", "Old prices"],
              [("Betfair exchange prices", True), ("Other bookmaker prices inside this agent", False)]),
    "SKEPTIC": ("Argue the pick loses, without seeing a price. Veto only on a real fact.",
                ["A reason the pick cannot win", "Missing information", "Over-reliance on one run"],
                [RACECARD, WEATHER_FEED]),
    "COACH": ("Write one lesson for each wrong pick and suggest at most three changes a week.",
              ["Which check should have caught the miss", "The same miss happening twice", "Costly short-priced losers"],
              [("Exchange results", True), ("Official results, once typed into the ledger", True)]),
    "FENCE": ("Hold the floor: nothing locks unless it passes every gate.",
              ["Price below floor", "Stale or thin data", "Paper stake too large"], [("Stored prices and gates", True)]),
    "FORGE": ("Test every change in the shadows before it counts.",
              ["Does the change beat the version in use", "Is the sample big enough"],
              [("Shadow reads", True), ("Exchange results", True)]),
}

TOOLS_WANTED = {"TB": ["Sectional times", "Stewards' reports"], "HRN": ["Sectional times", "Stewards' reports"],
                "GRY": ["Greyhound form"], "AFL": ["Team lists"], "NRL": ["Team lists", "Results feed"],
                "NBA": ["Injury report", "Results feed"], "TENNIS": ["Results feed"], "CRICKET": ["Team news"],
                "COMBAT": ["Fighter records"]}


def charter(name):
    if name in SHARED:
        goal, finds, research = SHARED[name]
        return {"goal": goal, "finds": finds, "research": research, "wanted": []}
    code, _, kind = name.partition("_")
    if code not in SPORTS or kind not in ("FORM", "STRUCTURE"):
        return None
    sport, form, setup, research = SPORTS[code]
    what = "recent form" if kind == "FORM" else "the set-up of the event"
    return {"goal": f"Pick the {sport} winner from {what} and beat the "
                    f"market favourite over at least 100 scored races.",
            "finds": form if kind == "FORM" else setup,
            "research": research + ([] if kind == "FORM" or code in ("AFL", "NBA", "TENNIS", "COMBAT") else [WEATHER_FEED]),
            "wanted": TOOLS_WANTED[code]}


def names():
    return [f"{s}_{k}" for s in SPORTS for k in ("FORM", "STRUCTURE")] + list(SHARED)


def briefing(name):
    """The same job, as words for a model."""
    found = charter(name)
    if not found:
        return ""
    said = f"Goal: {found['goal']} Look for: {'; '.join(found['finds'])}."
    told = orders(name)
    return f"{said} Coaches' orders: {' '.join(told)}" if told else said


MILESTONES = (("First race scored", lambda n, ahead: n >= 1), ("30 races scored", lambda n, ahead: n >= 30),
              ("100 races scored", lambda n, ahead: n >= 100), ("Ahead of the favourite over 100", lambda n, ahead: n >= 100 and ahead))


def achievements(score):
    n = score["races"] if score else 0
    ahead = bool(score) and score["won"] > score["favourite_won"]
    return [{"name": name, "done": test(n, ahead)} for name, test in MILESTONES]


def performance(conn):
    """{agent: how its top pick did, and the favourite on the same races}, from what
    each agent had published before the start."""
    races = [r for r in evidence.resulted(conn) if r[3]]
    held = evidence.load(conn, [r[0] for r in races])
    tally = {}
    for market_id, _, start, winners, removed in races:
        market = evidence.tracks_from(held[market_id], start).get("market")
        if not market:
            continue
        market = evidence.without(market, removed)
        if not market:
            continue
        for agent, read in evidence._agents(held[market_id], start, "win_prob").items():
            if not agent.endswith(("_FORM", "_STRUCTURE")) and agent != "WEATHER":
                continue
            read = evidence.without(read, removed)
            if not read or max(read.values()) - min(read.values()) < 1e-9:  # no view is not a pick
                continue
            row = tally.setdefault(agent, [0, 0.0, 0.0])
            row[0] += 1
            row[1] += evidence.score(read, winners)[2]
            row[2] += evidence.score(market, winners)[2]
    return {a: {"races": n, "won": round(100 * w / n, 1), "favourite_won": round(100 * f / n, 1)}
            for a, (n, w, f) in tally.items()}


_kept = [0.0, None]


def cached_performance(conn, seconds=600):
    if _kept[1] is None or time.monotonic() - _kept[0] > seconds:
        _kept[:] = [time.monotonic(), performance(conn)]
    return _kept[1]


def leg_results(conn, legs):
    """For each {runner, after} or {runner, market_id}: won, lost, void or None. The
    market is the first one with that runner starting after the bet was made."""
    out = []
    for leg in legs:
        market_id = leg.get("market_id")
        if not market_id:
            found = conn.execute(
                "SELECT m.market_id FROM display_market m WHERE m.event_start_utc > ? AND EXISTS "
                "(SELECT 1 FROM quote_history q WHERE q.market_id = m.market_id AND q.runner = ?) "
                "ORDER BY m.event_start_utc LIMIT 1", (leg["after"], leg["runner"])).fetchone()
            market_id = found[0] if found else None
        rows = dict(conn.execute("SELECT runner, status FROM race_result WHERE market_id = ?",
                                 (market_id,)).fetchall()) if market_id else {}
        status = rows.get(leg["runner"])
        won = sum(v == "WINNER" for v in rows.values())
        out.append("won" if status == "WINNER" and won == 1 else
                   "lost" if status == "LOSER" and won else
                   "void" if status == "REMOVED" else None)
    return out


def pipeline(conn):
    """The engine as one line of steps, each with what is really in it now."""
    now = engine.now_utc()
    one = lambda sql, *args: conn.execute(sql, args).fetchone()[0]
    locks = one("SELECT COUNT(*) FROM trial_ticket WHERE chain_seq IS NOT NULL")
    resulted = one("SELECT COUNT(*) FROM trial_ticket t WHERE t.chain_seq IS NOT NULL AND EXISTS "
                   "(SELECT 1 FROM race_result r WHERE r.market_id = t.market_id AND r.runner = t.selection)")
    return [
        {"step": "Prices", "figure": one("SELECT COUNT(*) FROM display_market m WHERE m.event_start_utc > ? AND EXISTS "
                                         "(SELECT 1 FROM quote_history q WHERE q.market_id = m.market_id)", now),
         "unit": "upcoming markets priced"},
        {"step": "Agent reads", "figure": one("SELECT COUNT(DISTINCT s.market_id) FROM signal s JOIN display_market m "
                                              "ON m.market_id = s.market_id WHERE m.event_start_utc > ? AND "
                                              "s.feature LIKE ?", now, "%.win_prob"), "unit": "upcoming markets read"},
        {"step": "Locked picks", "figure": locks, "unit": "on paper"},
        {"step": "Results", "figure": resulted, "unit": "locks with an exchange result"},
        {"step": "Coach", "figure": one("SELECT COUNT(*) FROM coach_note WHERE ticket_id NOT LIKE 'PLAN-%' AND ticket_id NOT LIKE 'TOP-%'"), "unit": "lessons written"},
        {"step": "Changes on trial", "figure": one("SELECT COUNT(*) FROM agent_proposal WHERE status = 'SHADOW'"),
         "unit": "running in shadow"},
    ]


PAUSED_WHY = "Betting is paused while the AI engine is built. No new picks are locked."


def paused():
    """On unless switched off, so publishing this is what stops the betting."""
    return os.getenv("BETTING_PAUSED", "1") != "0"


# The coaches set the orders; the sport AIs carry them out. "applies" is the sports
# each one directs, empty meaning all of them.
COACHES = (
    {"code": "COACH", "title": "Head coach", "applies": (),
     "job": "Reads every miss, writes the lesson, and proposes changes to the other AIs.",
     "order": "Say which fact you relied on most, and what would have changed your pick.",
     "plugins": ["Results feed", "Own pick history"]},
    {"code": "WEATHER", "title": "Weather coach", "applies": ("TB", "HRN", "GRY", "AFL", "NRL", "CRICKET", "TENNIS"),
     "job": "Tells each outdoor sport when rain, heat or wind changes the contest.",
     "order": "Check the weather coach first; say if wet or windy conditions change your pick.",
     "plugins": ["MET Norway forecast", "Official track rating"]},
    {"code": "SCRATCHINGS", "title": "Injury and team news coach", "applies": (),
     "job": "Watches scratchings, injuries, suspensions and late changes for every sport.",
     "order": "Never pick anyone listed as out; lower your view when a key name is in doubt.",
     "plugins": ["Official scratchings", "Team lists", "Injury reports"]},
    {"code": "PRICE", "title": "Market coach (Betfair and bookmakers)", "applies": (),
     "job": "The only one that reads prices. Works from plain rules so prices stay out of outside AI.",
     "order": "Do not look at prices; judge the contest only.",
     "plugins": ["Betfair exchange prices", "PuntersEdge bookmaker prices"]},
    {"code": "FUTURES", "title": "Greyhound and futures coach", "applies": ("GRY",),
     "job": "Box statistics and early speed for the dogs, and season-long markets for all sports.",
     "order": "Start with first split and box draw; say when there is no form to judge.",
     "plugins": ["Greyhound form", "Box statistics", "Season ladders and fixtures"]},
    {"code": "SKEPTIC", "title": "Sceptic", "applies": (),
     "job": "Argues the pick loses, without seeing a price.",
     "order": "Name the one fact most likely to make you wrong.",
     "plugins": ["Racecard or team sheet"]},
    {"code": "FENCE", "title": "Gatekeeper (rules)", "applies": (),
     "job": "Nothing locks unless it passes every gate.",
     "order": "Give no view when the data is missing or old.",
     "plugins": ["Stored prices and gates"]},
    {"code": "FORGE", "title": "Test lab (rules)", "applies": (),
     "job": "Trials every change in the shadows before it counts.",
     "order": "",
     "plugins": ["Shadow reads", "Results feed"]},
)

# name: (status, cost). Status is ready, key (free or paid sign-up needed),
# permission (the owner must say yes first) or none (nothing suitable found).
PLUGINS = {
    "Racecard": ("ready", "Included with current price plan"),
    "Betfair exchange prices": ("ready", "Already connected; commercial licence needed to sell"),
    "PuntersEdge bookmaker prices": ("ready", "Current plan; AI use needs their yes"),
    "Stored prices and gates": ("ready", "Built in"),
    "Shadow reads": ("ready", "Built in"),
    "Own pick history": ("ready", "Built in"),
    "Racecard or team sheet": ("ready", "Racing only today"),
    "Squiggle (AFL)": ("ready", "Free"),
    "Results feed": ("ready", "Exchange results only; not official"),
    "MET Norway forecast": ("ready", "Free, commercial use allowed with credit"),
    "Official track rating": ("permission", "Racing authorities"),
    "Official scratchings": ("permission", "Racing authorities; today read from price fetches"),
    "Team lists": ("permission", "Leagues; no free permitted feed found"),
    "Injury reports": ("permission", "Leagues; basketball via BallDontLie, tier to be checked"),
    "Krok Odds racing form": ("key", "Free 50 credits a month, then A$79.99 a month"),
    "Stewards' reports": ("permission", "Racing authorities; personal use only today"),
    "Sectional times": ("key", "Krok Odds lists them; coverage to be checked"),
    "Greyhound form": ("key", "Krok Odds, or ask Greyhound Racing Victoria (FastTrack)"),
    "Box statistics": ("permission", "Greyhound Racing Victoria or WA"),
    "Season ladders and fixtures": ("key", "Squiggle for AFL; BallDontLie for basketball"),
    "BallDontLie": ("key", "Free plan 5 requests a minute, 1 league; paid from US$9.99 a month"),
    "Cricsheet (past matches)": ("key", "Free, commercial use allowed with credit; not connected yet"),
    "Cricket fixtures and team news": ("none", "No free permitted feed found"),
    "NRL results and teams": ("none", "No free permitted feed; write to the NRL"),
    "Tennis results": ("key", "Paid feed; BallDontLie covers ATP and WTA"),
    "Fight records": ("key", "BallDontLie has MMA; no boxing source found"),
}

NEEDS = {
    "TB": ["Racecard", "Krok Odds racing form", "Sectional times", "Stewards' reports", "Official track rating"],
    "HRN": ["Racecard", "Krok Odds racing form", "Sectional times", "Stewards' reports"],
    "GRY": ["Greyhound form", "Box statistics", "Sectional times"],
    "AFL": ["Squiggle (AFL)", "Team lists", "Injury reports", "MET Norway forecast"],
    "NRL": ["NRL results and teams", "Injury reports", "MET Norway forecast"],
    "NBA": ["BallDontLie", "Injury reports"],
    "TENNIS": ["Tennis results", "MET Norway forecast"],
    "CRICKET": ["Cricsheet (past matches)", "Cricket fixtures and team news", "MET Norway forecast"],
    "COMBAT": ["Fight records"],
}


def engine_map():
    plug = lambda n: {"name": n, "status": PLUGINS[n][0], "cost": PLUGINS[n][1]}
    return {"paused": paused(), "why": PAUSED_WHY,
            "coaches": [{"code": c["code"], "title": c["title"], "job": c["job"], "order": c["order"],
                         "plugins": [plug(n) for n in c["plugins"]]} for c in COACHES],
            "sports": [{"code": k, "sport": v[0], "form": v[1], "setup": v[2],
                        "coaches": [c["title"] for c in COACHES if not c["applies"] or k in c["applies"]],
                        "plugins": [plug(n) for n in NEEDS[k]]} for k, v in SPORTS.items()]}


def orders(name):
    """What the coaches tell this AI. The market coach's line goes to everyone."""
    sport, _, kind = name.partition("_")
    if kind not in ("FORM", "STRUCTURE"):
        return []
    return [c["order"] for c in COACHES if c["order"] and (not c["applies"] or sport in c["applies"])]
