# Straya AI search

Small service on Render that turns a shopper's question into product search terms for the Straya Command Centre store.

- `GET /search?q=gear for a beginner boxer` returns `{"mode","reply","terms"}`.
- AI keys (any one is enough), set only in Render's Environment page: `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`.
- No key: keyword mode, still works.
- `GET /health` lists which AI keys are set (names only).
