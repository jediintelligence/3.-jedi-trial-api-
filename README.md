# JEDI trial API (staging only)

## Data does not persist
This runs on Render's free plan, where the filesystem is ephemeral.
The SQLite file resets on every deploy and on every sleep/wake,
so seeded accounts and tokens stored in it are lost.
Re-seed before running the staging gate. Do not use for production.

## Base URL
Read `RENDER_EXTERNAL_URL` (set automatically by Render) first,
with `STAGING_BASE_URL` as the fallback.

## Environment variables
`ODDS_API_KEY`, `STAGING_BASE_URL`, `TEST_TOKEN_1`, `TEST_TOKEN_2`

## Staging gate
`python gate.py` with `STAGING_BASE_URL` and `SERVICE_TOKEN` (same value as on
the server, 32 characters or more). The service token can only send an empty
`/settle`, so it cannot write. Exit 0 means every check passed.

## Sign-in and confirming
Members sign in with an invite code; the same code reattaches to the same member.
The owner makes a code in the database (see `ops/invite.sql`). `/confirm` needs a
second member. With none, the member who entered a result may send
`self_confirm: true`; the row is marked SELF-CONFIRMED.

## Router stage (not enforced here)
- `preferred_singles` on an operator.
- Router rule 3: the net multi must beat the best single by 3%.

## Multi commission
With the current seed, the multi commission path is unexercised in
production: every operator that supports multis has 0 commission.
It exists for exchanges that offer multis later.

## Read-only shell
Served at `/`. Constitution and playbook stay out of this public repo: add them as
Render secret files and set `CONSTITUTION_PATH` and `PLAYBOOK_PATH`.

## Quote fetcher
`python fetcher.py` with `BETFAIR_APP_KEY` (delayed), `BETFAIR_USER`, `BETFAIR_PASS`.
Missing or refused credentials print RED and exit 1. It writes to the local
database. On Render the app also runs it in a background loop (scheduler.py),
on the governor's schedule; the free plan stops that loop while asleep.
`python fetcher.py --record tests/fixtures/betfair_recorded.json` saves real
market replies (no key, password or session token) to replace the fixture. The test fixture is hand-built,
not recorded. The fair price is the average of the best back and best lay probabilities (one source).

`python3 probe.py` checks once whether Betfair answers this host. It does not run by itself.
`GET /probe` (token required) runs the same check on the server.

## Betfair relay
The fetcher calls Betfair through `supabase/functions/betfair-relay` (Sydney),
because Betfair refuses Render's address. Set the same random value (32+
characters) as `RELAY_SECRET` on Render and on Supabase. `BETFAIR_ROUTE=direct`
skips the relay. `/probe` answers only when `PROBE_ENABLED=1`.

## Owed before the app is sold

- Racing WA (RWWA) written consent, before any automated collection from their
  sites. Not requested or granted yet; no scraper exists.
- A paid Open-Meteo plan. The free weather service is for non-commercial use only.
- Betfair commercial approval. Betfair app keys are for personal betting only.
- An external keep-warm ping. Render's free plan puts the service to sleep when
  idle, so fetching and alerts only run while it is awake.
