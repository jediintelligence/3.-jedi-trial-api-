"""Calls, tokens, time and failures per agent and per provider."""
import csv
import io

from datetime import datetime, timezone

from backend import providers, store


def per_agent(conn, name):
    found = store.rows(conn, "SELECT agent, status, tokens, latency_ms FROM agent_call")
    mine = [r for r in found if name in r["agent"].split("~")[0].split("+")]
    timed = [r["latency_ms"] for r in mine if r["latency_ms"] is not None]
    return {"calls": len(mine), "failures": sum(r["status"] != "OK" for r in mine),
            "tokens": sum(r["tokens"] or 0 for r in mine),
            "latency_ms": round(sum(timed) / len(timed)) if timed else None}


def per_provider(conn):
    return {r[0]: {"calls": r[1], "rate_limited": r[2], "breaker_s": r[3]} for r in conn.execute(
        "SELECT provider, COUNT(*), SUM(CASE WHEN status = '429' THEN 1 ELSE 0 END), SUM(breaker_s) "
        "FROM agent_call GROUP BY provider").fetchall()}


def export(conn):
    out = io.StringIO()
    writer = csv.writer(out)
    columns = ("day_awst", "agent", "provider", "model", "market_id", "status", "tokens", "latency_ms", "breaker_s")
    writer.writerow(("record",) + columns)
    for row in conn.execute(f"SELECT {', '.join(columns)} FROM agent_call ORDER BY at_epoch").fetchall():
        writer.writerow(("call",) + tuple(row))
    for row in conn.execute("SELECT made_at_utc, agent, field, status FROM agent_proposal "
                            "ORDER BY made_at_utc").fetchall():
        writer.writerow(("proposal", row[0], row[1], "", "", row[2], row[3], "", "", ""))
    now = datetime.now(timezone.utc)
    for limit in store.rows(conn, "SELECT * FROM provider_limit ORDER BY provider"):
        flag = "" if providers.fresh(limit, now) else "STALE LIMITS"
        writer.writerow(("limit", limit["measured_at_utc"], "", limit["provider"], limit["model"], "",
                         flag or "CURRENT", "", "", ""))
    return out.getvalue()
