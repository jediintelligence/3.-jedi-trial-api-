"""What each provider says it does with what it is sent. Read from the provider's
own pages on 28 December 2026; recheck before relying on it."""

READ_ON = "28 December 2026"
NOTICES = {
    "gemini": {"trains": "YES", "source": "https://ai.google.dev/terms",
               "says": "On the free tier Google uses what is sent and returned to improve its products, and "
                       "people may review it. Google says not to send personal or confidential information."},
    "groq": {"trains": "NO", "source": "https://console.groq.com/docs/your-data",
             "says": "Not kept by default. It may be logged for up to 30 days for faults or suspected abuse."},
    "openrouter": {"trains": "DEPENDS", "source": "https://openrouter.ai/docs/guides/privacy/logging",
                   "says": "Each free model has its own provider and some may train on prompts. An account "
                           "setting can block those providers."},
    "cloudflare": {"trains": "NO", "source": "https://developers.cloudflare.com/workers-ai/platform/privacy/",
                   "says": "Cloudflare says it does not use Workers AI content to train models."},
}
