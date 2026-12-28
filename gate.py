"""Staging gate. Prints PASS or RED per check; exit 0 only if every check passes.

Needs RENDER_EXTERNAL_URL or STAGING_BASE_URL and SERVICE_TOKEN (32 characters
or more, the same value as on the server). It does not use member sign-in.
The token is never printed.
"""
import os
import sys
import urllib.error
import urllib.request

TIMEOUT = 90  # a sleeping free-plan service is slow to wake


class TransportError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch(url, token=None, post=False):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        req = urllib.request.Request(url, data=b"{}" if post else None, headers=headers)
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=TIMEOUT) as r:
            return r.status, r.headers
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers
    except Exception as exc:
        # Type name only: messages can echo header values.
        raise TransportError(type(exc).__name__) from None


def run(fetch=fetch):
    base = (os.getenv("RENDER_EXTERNAL_URL") or os.getenv("STAGING_BASE_URL") or "").rstrip("/")
    results = []

    def check(name, ok, note=""):
        results.append(bool(ok))
        print(f"{'PASS' if ok else 'RED '}  {name}{'  (' + note + ')' if note else ''}")

    check("https scheme", base.startswith("https://"))
    if not results[0]:
        return 1
    service = os.getenv("SERVICE_TOKEN", "")
    try:
        _, headers = fetch(base + "/health")
        check("HSTS present", "max-age=" in (headers.get("Strict-Transport-Security") or ""))

        status, headers = fetch("http://" + base[len("https://"):] + "/health")
        check("http returns 301 to https",
              status == 301 and (headers.get("Location") or "").startswith("https://"),
              f"got {status}")

        status, _ = fetch(base + "/settle", post=True)
        check("401 on missing token", status == 401, f"got {status}")

        status, _ = fetch(base + "/settle", "x" * 43, post=True)
        check("401 on wrong token", status == 401, f"got {status}")

        if len(service) >= 32:
            seen = []
            for _ in range(61):
                seen.append(fetch(base + "/settle", service, post=True)[0])
                if seen[-1] in (401, 429):
                    break
            check("429 past 60/min", seen == [400] * 60 + [429],
                  f"{seen.count(400)} accepted, last {seen[-1]}")
        else:
            check("429 past 60/min", False, "SERVICE_TOKEN missing or short")
    except TransportError as exc:
        print(f"RED   transport error ({exc})")
        return 1
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(run())
