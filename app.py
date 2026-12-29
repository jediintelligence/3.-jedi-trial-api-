"""Straya AI search: turns a shopper's plain question into product search terms.

The store's search box sends the question here; this service asks a free AI
(Groq, then Gemini, then OpenRouter, whichever key is set) for a short reply
and up to 4 search terms. With no key, or if every AI fails, it falls back to
a keyword helper, so the search box always works. Products themselves come
from the store's own Shopify search, so the catalogue never has to be copied.
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict, defaultdict, deque

from flask import Flask, Response, jsonify, request

import plugins

app = Flask(__name__)

ALLOWED_ORIGINS = {
    o.strip().rstrip("/")
    for o in os.environ.get(
        "ALLOWED_ORIGINS",
        "https://strayacommandcentre.myshopify.com,"
        "https://strayacommandcentre.com.au,"
        "https://www.strayacommandcentre.com.au,"
        "https://xzaqxu-5q.myshopify.com",
    ).split(",")
    if o.strip()
}
MAX_Q = 160
AI_TIMEOUT = float(os.environ.get("AI_TIMEOUT", "4"))
PER_MINUTE = int(os.environ.get("PER_IP_PER_MINUTE", "20"))
DAILY_AI_CAP = int(os.environ.get("DAILY_AI_CAP", "1500"))

SYSTEM_PROMPT = (
    "You help shoppers at Straya Command Centre, an Australian online store for all ages "
    "selling sports gear, boxing and fight training, gym and fitness, health and wellness "
    "products, and cosplay. Turn the shopper's question into product search terms. "
    "Reply with JSON only, exactly: "
    '{"reply": "one friendly sentence, under 20 words, Australian English", '
    '"terms": ["boxing gloves", "hand wraps"]} '
    "Give up to 4 terms, most likely first, using plain product words that would appear in "
    "product titles (for example: boxing gloves, hand wraps, skipping rope, yoga mat). "
    "Everything here is unisex and for every walk of life: never assume or mention whether the shopper "
    "is a girl, guy, man or woman, speak to them as you, and never add gendered words to the search terms "
    "unless the shopper used them first. "
    "Never give medical advice or health claims. If the question is not about shopping in "
    "these areas, or asks for anything adult, weapons or drugs, return an empty terms list "
    "and a reply that points them back to the store's ranges."
)

PERSONAS = {
    "jedi": {
        "name": "J.E.D.I.",
        "side": "Sports, boxing, fight training, gym and fitness gear",
        "order": ["groq", "cloudflare", "gemini", "openrouter"],
        "voice": (
            "You are J.E.D.I., the store's sports coach, the gold glove. Your side of the store is sports, "
            "boxing and fight training, gym and fitness gear and team sports. Speak like a direct, "
            "encouraging Aussie coach. Lean your search terms toward training gear when the question allows."
        ),
    },
    "iris": {
        "name": "I.R.I.S.",
        "side": "Health and wellness for everyone, mindset, recovery and worldwide cosplay",
        "order": ["gemini", "groq", "cloudflare", "openrouter"],
        "voice": (
            "You are I.R.I.S., the store's wellness and style guide, the blue rose. Your side of the store is "
            "health and wellness for everyone, mindset and focus, rest and recovery, and worldwide "
            "cosplay. Speak warmly and calmly, like a thoughtful friend. Lean your search terms toward "
            "wellness, comfort and cosplay when the question allows."
        ),
    },
}


def persona_prompt(p):
    if p in PERSONAS:
        return PERSONAS[p]["voice"] + " If the question belongs to the other side of the store, still help. " + SYSTEM_PROMPT
    return SYSTEM_PROMPT


STOP = set(
    """a an and any are as at be best buy can do does find for from get gift give good great have
    help i im i'm in is it looking me my need needs of on or please recommend show some something
    stuff that the their them they this to want what whats what's which who will with you your
    got any cheap new kids kid adult adults man men woman women boy girl boys girls
    beginner beginners starter start starting gear things thing item items product products after
    before really very ideal suitable around under over price cost dollars bucks wear use using
    hi hey hello thanks mate""".split()
)
SYNONYMS = {
    "boxer": ["boxing gloves", "hand wraps"],
    "boxing": ["boxing gloves", "hand wraps", "punching bag"],
    "mma": ["mma gloves", "shin guards"],
    "ufc": ["mma gloves", "shin guards"],
    "muay": ["muay thai shorts", "shin guards"],
    "gym": ["dumbbells", "resistance bands", "gym bag"],
    "workout": ["resistance bands", "dumbbells", "yoga mat"],
    "fitness": ["resistance bands", "dumbbells", "skipping rope"],
    "cardio": ["skipping rope", "fitness tracker"],
    "run": ["running", "water bottle"],
    "running": ["running", "water bottle"],
    "yoga": ["yoga mat", "yoga blocks"],
    "pilates": ["pilates", "yoga mat"],
    "stretch": ["foam roller", "resistance bands"],
    "sore": ["foam roller", "massage gun"],
    "recovery": ["foam roller", "massage gun"],
    "sleep": ["sleep", "eye mask"],
    "wellness": ["wellness", "massage"],
    "cosplay": ["cosplay costume", "cosplay wig"],
    "costume": ["costume", "cosplay"],
    "party": ["costume", "party"],
    "halloween": ["halloween costume", "mask"],
    "footy": ["football", "afl"],
    "cricket": ["cricket bat", "cricket"],
    "soccer": ["soccer ball", "shin guards"],
    "basketball": ["basketball"],
    "tennis": ["tennis"],
    "swim": ["swimming goggles", "swim"],
    "bike": ["cycling", "bike"],
    "hydration": ["water bottle", "shaker"],
    "protein": ["shaker bottle"],
}

_cache = OrderedDict()
_cache_lock = threading.Lock()
_hits = defaultdict(deque)
_hits_lock = threading.Lock()
_ai_day = {"day": "", "count": 0}


def _norm(q):
    q = re.sub(r"\s+", " ", (q or "").strip())[:MAX_Q]
    return q


def keyword_terms(q):
    words = re.findall(r"[a-z0-9']+", q.lower())
    terms = []
    for w in words:
        for t in SYNONYMS.get(w, []):
            if t not in terms:
                terms.append(t)
    plain = [w for w in words if w not in STOP and w not in SYNONYMS and len(w) > 2]
    if plain and len(terms) < 3:
        phrase = " ".join(plain[:2])
        if phrase not in terms:
            terms.append(phrase)
    return terms[:4]


def _post_json(url, payload, headers):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "straya-ai-search/1.0", **headers},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=AI_TIMEOUT) as r:
        return json.loads(r.read().decode())


def _env(*names):
    for n in names:
        v = os.environ.get(n, "").strip()
        if v:
            return v
    return ""


def _ask_openai_style(url, key, model, q, extra_headers=None, system=SYSTEM_PROMPT):
    body = {
        "model": model,
        "temperature": 0.2,
        "max_tokens": 200,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": q},
        ],
    }
    if "gpt-oss" in model:  # a thinking model: keep its thinking short and leave room for the answer
        body.update(reasoning_effort="low", max_tokens=700)
    data = _post_json(url, body, {"Authorization": "Bearer " + key, **(extra_headers or {})})
    return data["choices"][0]["message"]["content"]


def _ask_gemini(key, model, q, system=SYSTEM_PROMPT):
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        + model
        + ":generateContent"
    )
    data = _post_json(
        url,
        {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": q}]}],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 200,
                "responseMimeType": "application/json",
                "thinkingConfig": {"thinkingBudget": 0},
            },
        },
        {"x-goog-api-key": key},
    )
    return data["candidates"][0]["content"]["parts"][0]["text"]


_models = {}
_models_lock = threading.Lock()
PREFER = {
    "groq": ["llama-3.3-70b-versatile", "llama-4-scout", "llama-4-maverick", "gpt-oss-20b", "gpt-oss-120b",
             "qwen3-32b", "llama3-70b", "llama-3.1-8b-instant", "llama"],
    "openrouter": ["llama-3.3-70b", "gemma-3-27b", "mistral-small", "qwen", "llama", "gemma", "deepseek"],
    "gemini": ["flash-lite-latest", "flash-latest", "flash-lite", "flash"],
}
SKIP = ("whisper", "guard", "tts", "embed", "vision", "image", "audio", "compound", "orpheus", "prompt")


def _get_json(url, headers):
    req = urllib.request.Request(url, headers={"User-Agent": "straya-ai-search/1.0", **headers})
    with urllib.request.urlopen(req, timeout=AI_TIMEOUT) as r:
        return json.loads(r.read(3_000_000).decode())


def _pick(name, ids):
    ids = [i for i in ids if not any(x in i.lower() for x in SKIP)]
    for want in PREFER[name]:
        for i in ids:
            if want in i:
                return i
    return ids[0] if ids else None


def model_for(name, key):
    """Free models come and go, so ask each provider which ones it has now (kept 12 hours)."""
    env = {"groq": "GROQ_MODEL", "openrouter": "OPENROUTER_MODEL", "gemini": "GEMINI_MODEL"}[name]
    if os.environ.get(env):
        return os.environ[env]
    with _models_lock:
        hit = _models.get(name)
        if hit and time.time() - hit[1] < 43200:
            return hit[0]
    if name == "groq":
        ids = [m["id"] for m in _get_json("https://api.groq.com/openai/v1/models",
                                          {"Authorization": "Bearer " + key}).get("data", [])]
    elif name == "openrouter":
        ids = [m["id"] for m in _get_json("https://openrouter.ai/api/v1/models", {}).get("data", [])
               if str(m.get("id", "")).endswith(":free")]
    else:
        data = _get_json("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                         {"x-goog-api-key": key})
        ids = [m["name"].split("/", 1)[-1] for m in data.get("models", [])
               if "generateContent" in m.get("supportedGenerationMethods", []) and "gemini" in m.get("name", "")]
    model = _pick(name, sorted(ids))
    if not model:
        raise ValueError("no free model")
    with _models_lock:
        _models[name] = (model, time.time())
    return model


def forget_model(name):
    with _models_lock:
        _models.pop(name, None)


def providers():
    out = []
    k = _env("GROQ_API_KEY", "PROVIDER_GROQ_KEY")
    if k:
        out.append(("groq", lambda q, s, k=k: _ask_openai_style(
            "https://api.groq.com/openai/v1/chat/completions", k, model_for("groq", k), q, system=s)))
    k = _env("CLOUDFLARE_API_KEY", "PROVIDER_CLOUDFLARE_KEY")
    acct = _env("CLOUDFLARE_ACCOUNT_ID", "PROVIDER_CLOUDFLARE_ACCOUNT")
    if k and acct:
        out.append(("cloudflare", lambda q, s, k=k, a=acct: _ask_cloudflare(
            k, a, os.environ.get("CLOUDFLARE_MODEL", "@cf/meta/llama-3.1-8b-instruct"), q, system=s)))
    k = _env("GEMINI_API_KEY", "PROVIDER_GEMINI_KEY")
    if k:
        out.append(("gemini", lambda q, s, k=k: _ask_gemini(k, model_for("gemini", k), q, system=s)))
    k = _env("OPENROUTER_API_KEY", "PROVIDER_OPENROUTER_KEY")
    if k:
        out.append(("openrouter", lambda q, s, k=k: _ask_openai_style(
            "https://openrouter.ai/api/v1/chat/completions", k, model_for("openrouter", k), q,
            {"X-Title": "Straya AI search"}, system=s)))
    return out


def _ask_cloudflare(key, account, model, q, system=SYSTEM_PROMPT):
    data = _post_json(
        "https://api.cloudflare.com/client/v4/accounts/" + account + "/ai/run/" + model,
        {
            "max_tokens": 200,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": q},
            ],
        },
        {"Authorization": "Bearer " + key},
    )
    res = data["result"]["response"]
    return res if isinstance(res, str) else json.dumps(res)


def parse_ai(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise ValueError("no json")
    obj = json.loads(m.group(0))
    reply = str(obj.get("reply", "")).strip()[:200]
    terms = []
    for t in obj.get("terms", []) or []:
        t = re.sub(r"[^\w\s'&-]", "", str(t)).strip().lower()[:40]
        if t and t not in terms:
            terms.append(t)
    return reply, terms[:4]


def _ai_budget_ok():
    day = time.strftime("%Y-%m-%d", time.gmtime())
    if _ai_day["day"] != day:
        _ai_day.update(day=day, count=0)
    if _ai_day["count"] >= DAILY_AI_CAP:
        return False
    _ai_day["count"] += 1
    return True


def answer(q, allow_ai=True, persona=""):
    if allow_ai and _ai_budget_ok():
        start = time.time()
        plist = providers()
        if persona in PERSONAS:
            order = PERSONAS[persona]["order"]
            plist.sort(key=lambda p: order.index(p[0]) if p[0] in order else 99)
        system = persona_prompt(persona)
        for name, fn in plist:
            if time.time() - start > 5.5:
                break
            try:
                reply, terms = parse_ai(fn(q, system))
                if terms or reply:
                    return {"mode": "ai", "provider": name, "persona": persona or None, "reply": reply, "terms": terms}
            except urllib.error.HTTPError as e:
                detail = ""
                try:
                    detail = re.sub(r"[^\w .,:'-]", "", e.read(400).decode("utf-8", "ignore"))[:160]
                except Exception:
                    pass
                app.logger.warning("provider %s failed: HTTP %s %s", name, e.code, detail)
                if e.code == 404:
                    forget_model(name)
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError,
                    IndexError, TypeError, json.JSONDecodeError, OSError) as e:
                app.logger.warning("provider %s failed: %s", name, type(e).__name__)
    terms = keyword_terms(q)
    reply = "Here's what matches your search." if terms else "Try a sport, a fitness goal or a costume idea."
    return {"mode": "keyword", "provider": None, "persona": persona or None, "reply": reply, "terms": terms}


def _rate_ok(ip):
    now = time.time()
    with _hits_lock:
        dq = _hits[ip]
        while dq and now - dq[0] > 60:
            dq.popleft()
        if len(dq) >= PER_MINUTE:
            return False
        dq.append(now)
        if len(_hits) > 5000:
            _hits.clear()
        return True


@app.after_request
def cors(resp):
    origin = (request.headers.get("Origin") or "").rstrip("/")
    if origin in ALLOWED_ORIGINS:
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Vary"] = "Origin"
        resp.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/health")
def health():
    return jsonify(ok=True, ai=[n for n, _ in providers()], models={n: m for n, (m, _) in _models.items()},
                   plugins=[p["name"] for p in plugins.listing() if p["on"]])


@app.get("/plugins")
def plugin_list():
    return jsonify(plugins.listing())


@app.get("/search")
def search():
    q = _norm(request.args.get("q"))
    if len(q) < 2:
        return jsonify(mode="none", reply="", terms=[]), 200
    persona = (request.args.get("persona") or "").lower()
    if persona not in PERSONAS:
        persona = ""
    key = persona + "|" + q.lower()
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return jsonify(_cache[key])
    ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()
    result = answer(q, allow_ai=_rate_ok(ip), persona=persona)
    result["extras"] = plugins.run_all(q, result.get("terms", []))
    if result["mode"] == "ai":
        with _cache_lock:
            _cache[key] = result
            if len(_cache) > 800:
                _cache.popitem(last=False)
    return jsonify(result)


NAMES = {"groq": "Groq", "gemini": "Google Gemini", "openrouter": "OpenRouter (free models)",
         "cloudflare": "Cloudflare Workers AI"}


def _esc(t):
    return (str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


@app.get("/")
def root():
    on = [n for n, _ in providers()]
    rows = "".join(
        '<li><span>' + _esc(NAMES[n]) + '</span><b class="' + ("on" if n in on else "off") + '">'
        + ("Connected" if n in on else "No key") + "</b></li>" for n in NAMES)
    plug = "".join(
        '<li><span><strong>' + _esc(p["title"]) + "</strong><br><small>" + _esc(p["description"])
        + '</small></span><b class="' + ("on" if p["on"] else "off") + '">' + ("On" if p["on"] else "Off")
        + "</b></li>" for p in plugins.listing())
    html = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Ask Straya engine</title>
<style>body{margin:0;background:#FAF6EC;color:#211A12;font:16px/1.5 system-ui,sans-serif}
main{max-width:560px;margin:0 auto;padding:28px 18px}h1{font:700 28px/1.15 Georgia,serif;margin:0 0 6px}
p{margin:0 0 18px;color:#4A3F31}h2{font:600 12px/1 system-ui;letter-spacing:.2em;text-transform:uppercase;color:#A3124B;margin:26px 0 10px}
ul{list-style:none;margin:0;padding:0;display:grid;gap:8px}li{display:flex;justify-content:space-between;align-items:center;gap:12px;
background:#fff;border:1px solid rgba(184,134,11,.45);border-radius:14px;padding:12px 14px}small{color:#6B5F4D}
b{font-size:12px;letter-spacing:.12em;text-transform:uppercase;padding:5px 10px;border-radius:999px;white-space:nowrap}
b.on{background:#F6E3A1;color:#6E520C}b.off{background:#EEE8DC;color:#6B5F4D}</style>
<main><h1>Ask Straya engine</h1><p>The free AI behind the search box on Straya Command Centre.
It tries each connected AI in turn and falls back to keyword search, so shoppers always get an answer.</p>
<h2>Assistants</h2><ul>""" + "".join(
        '<li><span><strong>Ask ' + _esc(v["name"]) + '</strong><br><small>' + _esc(v["side"])
        + '. Asks ' + _esc(NAMES[v["order"][0]]) + ' first.</small></span><b class="on">On</b></li>'
        for v in PERSONAS.values()) + """</ul>
<h2>Free AI</h2><ul>""" + rows + """</ul><h2>Plug-ins</h2><ul>""" + plug + """</ul></main></html>"""
    return Response(html, mimetype="text/html")


if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", "8000")))
