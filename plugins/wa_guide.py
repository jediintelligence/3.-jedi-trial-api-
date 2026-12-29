"""WA fitness, boxing, wellness and beauty guide for J.E.D.I. and I.R.I.S.

Shows real places from data/wa_places.json (gyms, boxing clubs, Pilates, yoga, parkrun,
free outdoor gyms, leisure centres, lashes, spray tan, skin and cosmetic clinics, day spas)
across Perth, Mandurah and regional WA up to Port Hedland. Every place, phone number,
weekly hours and star rating comes from its Google Maps listing, read on the date in the
file (checked_on). The AI never makes up a place: it points the shopper to this card.
Also: free apps (data/free_apps.json) and the free J.E.D.I. boxing program.
"""
import json
import math
import os
import re
from datetime import datetime, timedelta, timezone

NAME = "waguide"
TITLE = "WA fitness and wellbeing guide"
DESCRIPTION = ("Real WA gyms, boxing clubs, Pilates, yoga, parkruns, free outdoor gyms and beauty places "
               "with phone, hours and Google rating, plus free apps and a free boxing program.")

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_places = None
_apps = None
_suburbs = None

# What the shopper is looking for -> place types, most specific first.
WANTS = [
    (r"parkrun|park run|free (5|five) ?k|free run", ["parkrun"]),
    (r"outdoor gym|free gym|calisthenics|exercise equipment in (a|the) park", ["outdoor_gym"]),
    (r"run club|running (club|group)|boot ?camp|outdoor (fitness|training|group|class)", ["outdoor_group", "parkrun"]),
    (r"muay thai|kick ?box|boxing (gym|club|class|classes|coach|trainer)|box(ing)? near|where.*box|"
     r"learn (to )?box|boxing in\b|sparring", ["boxing"]),
    (r"\bmma\b|martial arts|jiu ?jitsu|bjj|karate|taekwondo|judo|self defen", ["martial_arts", "boxing"]),
    (r"cross ?fit", ["crossfit"]),
    (r"reformer|pilates", ["pilates"]),
    (r"yoga", ["yoga"]),
    (r"lash|brow", ["lashes_brows"]),
    (r"spray ?tan|tanning|\btan\b", ["spray_tan"]),
    (r"skin check|mole|skin cancer", ["skin_check"]),
    (r"botox|anti ?wrinkle|injectable|filler|lip (filler|flip)|cosmetic (clinic|nurse|doctor)",
     ["cosmetic_clinic"]),
    (r"skin (clinic|care|treatment)|facial|acne|peel|laser|dermal", ["skin_clinic", "cosmetic_clinic"]),
    (r"day spa|massage|\bspa\b|float", ["day_spa"]),
    (r"beauty (salon|therap)|waxing|\bnails?\b|make ?up artist", ["beauty_salon", "lashes_brows"]),
    (r"pool|swim|aquatic|leisure cent|rec(reation)? cent|pcyc", ["leisure_centre"]),
    (r"\bgyms?\b|fitness cent|24 ?(hour|hr|/7)|weights|personal trainer|\bpt\b|work ?out near|train(ing)? near",
     ["gym", "crossfit"]),
]
FREE = re.compile(r"\bfree\b|cheap|no money|can'?t afford|low cost|budget|save money", re.I)
NEAR = re.compile(r"near|close|around|in\b|at\b|local|where|find|recommend|best|good|any\b", re.I)
PROGRAM = re.compile(r"boxing (program|plan|routine|workout|training plan|for beginners)|learn (how )?to box|"
                     r"how (do i|to) (start )?box|teach me (to )?box|beginner box|box(ing)? at home|"
                     r"free boxing (training|session|class)", re.I)
GEAR = re.compile(r"glove|shorts|shoes|leggings|\bmat\b|bands|wraps|bottle|\bbag\b|\btop\b|shirt|outfit|costume|wig|"
                  r"mouthguard|headgear|skipping rope|dumbbell|kettlebell|protein|supplement|lotion|serum|kit\b", re.I)
PLACE_WORDS = re.compile(r"near|where|class|club|studio|place|book|salon|clinic|centre|center", re.I)
APPS = re.compile(r"\bapps?\b", re.I)
APP_TOPIC = re.compile(r"fitness|workout|train|gym|run|exercise|yoga|pilates|health|mind|calm|meditat|box", re.I)

ALIASES = {"freo": "Fremantle", "hedland": "Port Hedland", "south hedland": "Port Hedland",
           "kalgoorlie": "Kalgoorlie-Boulder", "kalgoorlie-boulder": "Kalgoorlie-Boulder", "boulder": "Kalgoorlie-Boulder",
           "perth cbd": "Perth", "the city": "Perth", "cbd": "Perth", "joondy": "Joondalup",
           "mandurah": "Mandurah", "rocko": "Rockingham", "vic park": "Victoria Park",
           "port hedland": "Port Hedland", "margs": "Margaret River"}
CLOSED = {"permanently_closed"}


def _load():
    global _places, _apps, _suburbs
    if _places is None:
        with open(os.path.join(HERE, "data", "wa_places.json"), encoding="utf-8") as f:
            _places = [p for p in json.load(f) if p.get("status") not in CLOSED]
        with open(os.path.join(HERE, "data", "free_apps.json"), encoding="utf-8") as f:
            _apps = json.load(f)
        pts = {}
        for p in _places:
            for key in (p.get("suburb"), p.get("region")):
                if key and p.get("lat") is not None and key not in ("Perth metro", "unknown"):
                    pts.setdefault(key, []).append((p["lat"], p["lon"]))
        _suburbs = {k: (sum(a for a, _ in v) / len(v), sum(b for _, b in v) / len(v)) for k, v in pts.items()}
        _suburbs.setdefault("Perth", (-31.9523, 115.8613))
    return _places


def _dist(a, b):
    return math.hypot((a[0] - b[0]) * 111, (a[1] - b[1]) * 111 * math.cos(math.radians(a[0])))


def _where(q):
    ql = " " + q.lower() + " "
    for alias, name in sorted(ALIASES.items(), key=lambda kv: -len(kv[0])):
        if re.search(r"\b" + re.escape(alias) + r"\b", ql) and name in _suburbs:
            return name
    for name in sorted(_suburbs, key=len, reverse=True):
        if len(name) >= 4 and re.search(r"\b" + re.escape(name.lower()) + r"\b", ql):
            return name
    m = re.search(r"\b6\d\d\d\b", q)
    if m:
        hits = [p for p in _places if p.get("postcode") == m.group(0)]
        if hits:
            return hits[0]["suburb"]
    return None


def _wanted(q):
    for rx, types in WANTS:
        if re.search(rx, q, re.I):
            return types
    return None


def _today():
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%a")


def _card(p, here=None):
    hours = None
    if p.get("hours_week"):
        for part in p["hours_week"].split("; "):
            if part.startswith(_today()):
                hours = part[4:]
    c = {"name": p["name"], "kind": p["type_label"], "suburb": (p.get("suburb") if (p.get("suburb") or "x")[0].isupper() else None) or p.get("region"),
         "phone": p.get("phone"), "website": p.get("website"), "today": hours, "free": p.get("free", False)}
    if p.get("rating"):
        c["rating"] = "%.1f stars from %s Google reviews" % (p["rating"], p.get("rating_count") or 0)
    if here:
        c["km"] = round(_dist(here, (p["lat"], p["lon"])), 1)
    if p.get("status") == "temporarily_closed":
        c["note"] = "Listed as temporarily closed"
    return c


def _score(p):
    r = p.get("rating") or 0
    n = p.get("rating_count") or 0
    return r * math.log10(n + 1) + (2 if p.get("free") else 0)


def find(q, persona="", limit=4):
    _load()
    types = _wanted(q)
    if not types:
        return None
    free = bool(FREE.search(q))
    if free and types and set(types) & {"gym", "crossfit"}:
        types = ["outdoor_gym", "parkrun", "leisure_centre"] + types
    where = _where(q)
    pool = [p for p in _places if p["type"] in types and p.get("lat") is not None]
    if not pool:
        return None
    here = _suburbs.get(where) if where else None
    far = False
    if here:
        close = [p for p in pool if _dist(here, (p["lat"], p["lon"])) <= 25]
        far = not close
        pool = close or pool
        pool.sort(key=lambda p: (_dist(here, (p["lat"], p["lon"])) - min(_score(p), 12) * 0.4))
    else:
        metro = [p for p in pool if p["region"] in ("Perth metro", "Mandurah and Peel")]
        pool = sorted(metro or pool, key=_score, reverse=True)
    if free:
        pool.sort(key=lambda p: not p.get("free"))
    label = {"parkrun": "parkruns", "outdoor_gym": "free outdoor gyms", "boxing": "boxing clubs",
             "martial_arts": "martial arts and MMA gyms", "pilates": "Pilates studios", "yoga": "yoga studios",
             "lashes_brows": "lash and brow studios", "spray_tan": "spray tan studios",
             "skin_check": "skin check clinics", "cosmetic_clinic": "cosmetic clinics",
             "skin_clinic": "skin clinics", "day_spa": "day spas", "beauty_salon": "beauty salons",
             "leisure_centre": "leisure centres and pools", "gym": "gyms", "crossfit": "CrossFit gyms",
             "outdoor_group": "outdoor groups and run clubs"}.get(types[0], "places")
    if where and far:
        title = "Closest %s we have to %s (none listed within 25 km yet)" % (label, where)
    else:
        title = ("Real %s near %s" % (label, where)) if where else ("Top-rated %s in Perth" % label)
    out = {"title": title, "places": [_card(p, here) for p in pool[:limit]],
           "note": ("Phone, hours and Google ratings from each place's Google Maps listing, checked 29 Dec 2026. "
                    "Hours were read in the holiday week, so call ahead.")}
    if not where:
        out["ask"] = "Tell me your suburb or town for places closer to you."
    if types[0] == "cosmetic_clinic":
        out["note"] += " Cosmetic injections are a medical treatment: book a consult with the clinic's doctor or nurse first."
    if types[0] == "skin_check":
        out["note"] += " For a worrying spot, see your GP."
    return out


PROGRAM_CARD = {
    "title": "J.E.D.I. free boxing program: start here",
    "steps": [
        "Safety first: see your GP first if you have heart, blood pressure, joint or head-injury history.",
        "Gear: hand wraps, 12 to 16 oz bag gloves, a mouthguard, water.",
        "Week 1: stance and guard. Hands by your cheeks, elbows down, chin tucked.",
        "Week 2: footwork. Step forward, back and sideways without crossing your feet.",
        "Week 3: the jab. Snap it out and back, breathe out on every punch.",
        "Week 4: the cross, then the 1-2. Turn the back foot and hip.",
        "Each session: 8 min warm-up, 12 min skill, 5 rounds of 2 min on and 1 min easy, 5 min body, 5 min cool-down.",
        "No hitting another person until a coach says you're ready. Head knock: stop and see a doctor.",
    ],
    "note": "Weeks 5 to 12 add hooks, uppercuts, defence, combos and pad work. Ask J.E.D.I. for a boxing club near you.",
}


def apps(persona=""):
    _load()
    pick = [a for a in _apps if not persona or persona in a["buddy"]]
    return {"title": "Free apps worth downloading", "apps": [
        {"name": a["name"], "for": a["for"], "cost": a["cost"]} for a in pick],
        "note": "Prices checked 29 Dec 2026."}


def run(question, terms):
    if PROGRAM.search(question):
        return {"program": PROGRAM_CARD}
    if APPS.search(question) and APP_TOPIC.search(question):
        return apps()
    if GEAR.search(question) and not PLACE_WORDS.search(question):
        return None  # a product question: the store's search handles it
    if NEAR.search(question) or (_load() and _where(question)):
        return find(question)
    return None
