"""Points shoppers to the store's matching range pages (collections)."""
import json
import os
import re
import time
import urllib.request

NAME = "ranges"
TITLE = "Shop the range"
DESCRIPTION = "Links the question to the store's matching range pages, read live from the store."

_cache = {"at": 0, "items": []}


def _collections():
    if time.time() - _cache["at"] < 3600 and _cache["items"]:
        return _cache["items"]
    base = os.environ.get("STORE_URL", "https://strayacommandcentre.myshopify.com").rstrip("/")
    req = urllib.request.Request(base + "/collections.json?limit=250",
                                 headers={"Accept": "application/json", "User-Agent": "straya-ai-search"})
    with urllib.request.urlopen(req, timeout=4) as r:
        data = json.loads(r.read(2_000_000).decode())
    items = [{"title": c.get("title", ""), "handle": c.get("handle", "")}
             for c in data.get("collections", []) if c.get("handle") and c.get("handle") != "frontpage"]
    _cache.update(at=time.time(), items=items)
    return items


def _words(text):
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 2}


GENDERED = {"women", "womens", "men", "mens", "man", "woman", "ladies", "lady", "girls", "girl", "boys", "boy",
            "guys", "guy", "female", "male", "her", "his"}


def run(question, terms):
    asked = _words(question)
    want = _words(question + " " + " ".join(terms))
    scored = []
    for c in _collections():
        gendered = _words(c["title"] + " " + c["handle"].replace("-", " ")) & GENDERED
        if gendered and not (gendered & asked):
            continue  # the store is unisex: only show a gendered range when the shopper asked for it
        hit = len(want & _words(c["title"] + " " + c["handle"].replace("-", " ")))
        if hit:
            scored.append((hit, c))
    scored.sort(key=lambda x: -x[0])
    ranges = [{"title": c["title"], "url": "/collections/" + c["handle"]} for _, c in scored[:3]]
    return {"ranges": ranges} if ranges else None
