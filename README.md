# Straya AI search

Small service on Render that turns a shopper's question into product search terms for the Straya Command Centre store.

- `GET /search?q=gear for a beginner boxer` returns `{"mode","reply","terms"}`.
- AI keys (any one is enough), set only in Render's Environment page: `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`.
- No key: keyword mode, still works.
- `GET /health` lists which AI keys are set (names only).

## WA guide plug-in (waguide)
`plugins/wa_guide.py` shows real WA places (gyms, boxing, Pilates, yoga, parkrun, free outdoor gyms,
leisure centres, lashes, spray tan, skin and cosmetic clinics, day spas) from `data/wa_places.json`,
plus free apps (`data/free_apps.json`) and the free J.E.D.I. boxing program. Phones, weekly hours and
Google ratings come from each place's Google Maps listing, checked 29 Dec 2026. Switch off with
PLUGINS_OFF=waguide. Master copy lives in Supabase (jedi-trial project, schema wa_guide).
