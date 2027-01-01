"""Free providers, and the paid ones as named slots that are switched off.

A provider is usable only with a key in its environment variable and limits
that were read from the account within the last week. No model is named here:
it arrives with the measured limits. Nothing here ever returns or logs a key.
"""
import json
import os
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TIMEOUT = 20
AGENT = "jedi-trial/1.0"  # the library's default name is refused by some providers
last = threading.local()  # .model: what the reply to this thread's latest call said answered
MEASURED_FOR = timedelta(days=7)

FREE = {
    "gemini": {"name": "Google Gemini", "env": ("PROVIDER_GEMINI_KEY",), "resets": "America/Los_Angeles"},
    "groq": {"name": "Groq", "env": ("PROVIDER_GROQ_KEY",), "resets": "UTC"},
    "openrouter": {"name": "OpenRouter (free models only)", "env": ("PROVIDER_OPENROUTER_KEY",), "resets": "UTC"},
    "cloudflare": {"name": "Cloudflare Workers AI",
                   "env": ("PROVIDER_CLOUDFLARE_KEY", "PROVIDER_CLOUDFLARE_ACCOUNT"), "resets": "UTC"},
}
PAID = {"anthropic": "Claude", "openai": "ChatGPT", "xai": "Grok", "venice": "Venice",
        "mistral": "Mistral", "cerebras": "Cerebras"}


class Failed(Exception):
    """A call that did not produce text. status is 429, 'TIMEOUT' or 'ERROR'."""

    def __init__(self, status, code=None):
        super().__init__(str(status))
        self.status, self.code = status, code
        self.refused = code in (400, 401, 403, 404)  # asking again would get the same answer


def missing(provider):
    return [name for name in FREE[provider]["env"] if not os.getenv(name)]


def provider_day(provider, now):
    return now.astimezone(ZoneInfo(FREE[provider]["resets"])).strftime("%Y-%m-%d")


def check_limits(provider, model, rpm, rpd):
    if provider not in FREE:
        raise ValueError("only the free providers can be set up")
    if not isinstance(model, str) or not model or any(c in model for c in " ?#"):
        raise ValueError("model must be the provider's model name")
    if provider == "openrouter" and not model.endswith(":free"):
        raise ValueError("OpenRouter models must end in :free")
    if provider == "gemini" and "/" in model:
        raise ValueError("give the Gemini model name without a path")
    for value in (rpm, rpd):
        if not isinstance(value, int) or isinstance(value, bool) or not 0 < value <= 100000:
            raise ValueError("rpm and rpd must be whole numbers read from the account")


def fresh(limit, now):
    if not limit:
        return False
    measured = datetime.strptime(limit["measured_at_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return now - measured <= MEASURED_FOR


def _post(url, headers, body):
    request = urllib.request.Request(url, json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "User-Agent": AGENT, **headers})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read(1_000_000))
    except urllib.error.HTTPError as exc:
        raise Failed(429 if exc.code == 429 else "ERROR", exc.code) from None  # the message could echo the request
    except TimeoutError:
        raise Failed("TIMEOUT") from None
    except (OSError, ValueError):
        raise Failed("ERROR") from None


def call(provider, model, system, user, post=_post):
    """(text, tokens or None). Raises Failed."""
    key = os.environ[FREE[provider]["env"][0]]
    last.model = None
    try:
        if provider == "gemini":
            data = post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                        {"x-goog-api-key": key},
                        {"systemInstruction": {"parts": [{"text": system}]},
                         "contents": [{"role": "user", "parts": [{"text": user}]}],
                         "generationConfig": {"responseMimeType": "application/json",
                                              "thinkingConfig": {"thinkingLevel": "low"}}})
            text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
            last.model = data.get("modelVersion")
            return text, data.get("usageMetadata", {}).get("totalTokenCount")
        url = {"groq": "https://api.groq.com/openai/v1/chat/completions",
               "openrouter": "https://openrouter.ai/api/v1/chat/completions"}.get(provider)
        if provider == "cloudflare":
            account = os.environ["PROVIDER_CLOUDFLARE_ACCOUNT"]
            url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions"
        body = {"model": model, "messages": [{"role": "system", "content": system},
                                             {"role": "user", "content": user}]}
        if provider in ("groq", "cloudflare") and "gpt-oss" in model:  # the free limits count tokens
            body["reasoning_effort"] = "low"
        if provider == "cloudflare":  # its default of 256 cuts the answer off
            body["max_tokens"] = 4096
        if provider == "openrouter":  # only hosts that do not keep or train on what is sent
            body["provider"] = {"data_collection": "deny"}
        data = post(url, {"Authorization": f"Bearer {key}"}, body)
        last.model = data.get("model")
        return data["choices"][0]["message"]["content"], (data.get("usage") or {}).get("total_tokens")
    except (KeyError, IndexError, TypeError):
        raise Failed("ERROR") from None
