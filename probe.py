"""One-off Betfair reachability check: python3 probe.py

Uses a placeholder app key and junk credentials, and names itself honestly.
"""
import json
import re
import urllib.error
import urllib.request

import fetcher


def _requests():
    """Reachability checks only: a placeholder app key and junk credentials."""
    head = {"User-Agent": "BetTruth/0.1 (+https://jedi-trial-api.onrender.com)",
            "Accept": "application/json,text/plain,*/*",
            "Accept-Language": "en-AU,en;q=0.9",
            "X-Application": "probe-placeholder"}
    return {
        "login": urllib.request.Request(
            fetcher.LOGIN_URL, method="POST",
            headers={**head, "Content-Type": "application/x-www-form-urlencoded"},
            data=b"username=probe-not-a-user&password=not-a-password"),
        "listEventTypes": urllib.request.Request(
            fetcher.API + "listEventTypes/", method="GET", headers=head),
    }


def check(req, opener=urllib.request.urlopen):
    """JSON with an answer in it is REACHABLE; a web page or no reply is BLOCKED."""
    try:
        with opener(req, timeout=30) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as exc:
        status, body = exc.code, exc.read()
    except Exception as exc:
        return f"BLOCKED status=TRANSPORT body=NONE ({type(exc).__name__})"
    try:
        answer = json.loads(body)
    except ValueError:
        text = body[:4000].decode("utf-8", "replace")
        kind = "HTML" if "<html" in text.lower() else "OTHER"
        title = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
        words = " ".join((title.group(1) if title else text).split())[:80]
        cloudflare = " cloudflare" if "cloudflare" in text.lower() else ""
        return f"BLOCKED status={status} body={kind}{cloudflare} says={words!r}"
    found = json.dumps(answer)
    codes = re.findall(r'"(?:error|errorCode|faultstring)": "([A-Za-z0-9_-]+)"', found)
    return f"REACHABLE status={status} body=JSON error={','.join(codes) or 'none'}"


def main():
    for name, req in _requests().items():
        print(f"probe {name}: {check(req)}", flush=True)


if __name__ == "__main__":
    main()
