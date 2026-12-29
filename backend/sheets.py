"""Agent sheets. The files in backend/agents are version 1, read once at start
and never written. A later version is a row in agent_version."""
import json
from pathlib import Path
from types import MappingProxyType

from backend import store
from backend.plugins import registry

FOLDER = Path(__file__).parent / "agents"
FIELDS = ("name", "scope", "model_role", "exact_role", "guiding_method", "plugins", "output_schema",
          "failure_mode", "rules_path", "version", "promotion_record", "weight")
EDITABLE = ("guiding_method", "plugins", "chain", "weight")


def _load():
    found = {}
    for path in sorted(FOLDER.glob("*.json")):
        sheet = json.loads(path.read_text())
        absent = [f for f in FIELDS if f not in sheet]
        unknown = [p for p in sheet.get("plugins", ()) if p not in registry.PLUGINS]
        if absent or unknown:
            raise ValueError(f"{path.name}: missing {absent}, unknown plugins {unknown}")
        found[sheet["name"]] = MappingProxyType(sheet)
    return MappingProxyType(found)


BASE = _load()
SPORTS = tuple(sorted({s["scope"] for s in BASE.values() if s["scope"] != "SHARED"}))


def current(conn, name):
    """The sheet in force, as a fresh dict."""
    row = conn.execute("SELECT version, sheet FROM agent_version WHERE agent = ? AND current = 1",
                       (name,)).fetchone()
    sheet = {**json.loads(row[1]), "version": row[0]} if row else dict(BASE[name])
    if sheet["scope"] != "SHARED":
        from backend.dispatch import PRICED
        sheet["plugins"] = [p for p in sheet["plugins"] if p not in PRICED]
    return sheet


def check_change(field, value):
    if field not in EDITABLE:
        raise ValueError(f"only {', '.join(EDITABLE)} can be changed")
    if field == "guiding_method":
        if not isinstance(value, str) or not value.strip() or len(value) > 2000:
            raise ValueError("guiding method must be text of up to 2000 characters")
        return value.strip()
    if field == "weight":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 2:
            raise ValueError("weight must be a number from 0 to 2")
        return float(value)
    if not isinstance(value, list) or len(set(map(str, value))) != len(value):
        raise ValueError(f"{field} must be a list without repeats")
    from backend import providers
    allowed = registry.PLUGINS if field == "plugins" else providers.FREE
    if any(v not in allowed for v in value):
        raise ValueError(f"unknown entry in {field}")
    return value


def new_version(conn, name, field, value, reason, now):
    sheet = current(conn, name)
    sheet[field] = check_change(field, value)
    last = conn.execute("SELECT MAX(version) FROM agent_version WHERE agent = ?", (name,)).fetchone()[0]
    version = (last or 1) + 1
    sheet["version"] = version
    sheet["promotion_record"] = sheet["promotion_record"] + [{"version": version, "at": now, "reason": reason}]
    conn.execute("UPDATE agent_version SET current = 0 WHERE agent = ?", (name,))
    conn.execute("INSERT INTO agent_version (agent, version, sheet, reason, made_at_utc, current) "
                 "VALUES (?,?,?,?,?,1)", (name, version, json.dumps(dict(sheet)), reason, now))
    return version


def bench(conn, name, off, now):
    """The owner takes an agent off the board, or puts it back. A benched agent is not read."""
    sheet = current(conn, name)
    sheet["benched"] = bool(off)
    last = conn.execute("SELECT MAX(version) FROM agent_version WHERE agent = ?", (name,)).fetchone()[0]
    sheet["version"] = (last or 1) + 1
    reason = "Moved to the bench by the owner" if off else "Returned to the board by the owner"
    sheet["promotion_record"] = sheet["promotion_record"] + [{"version": sheet["version"], "at": now, "reason": reason}]
    conn.execute("UPDATE agent_version SET current = 0 WHERE agent = ?", (name,))
    conn.execute("INSERT INTO agent_version (agent, version, sheet, reason, made_at_utc, current) "
                 "VALUES (?,?,?,?,?,1)", (name, sheet["version"], json.dumps(sheet), reason, now))
    return sheet["version"]


def revert(conn, name):
    """Back one version. Version 1 is the file."""
    version = current(conn, name)["version"]
    if version <= 1:
        raise ValueError("already on the first version")
    conn.execute("UPDATE agent_version SET current = 0 WHERE agent = ?", (name,))
    older = conn.execute("SELECT MAX(version) FROM agent_version WHERE agent = ? AND version < ?",
                         (name, version)).fetchone()[0]
    if older:
        conn.execute("UPDATE agent_version SET current = 1 WHERE agent = ? AND version = ?", (name, older))
    return older or 1


def record_decision(conn, name, text, now):
    """Write an owner's call onto the version in force."""
    version = current(conn, name)["version"]
    if not conn.execute("SELECT 1 FROM agent_version WHERE agent = ? AND version = ?", (name, version)).fetchone():
        conn.execute("INSERT INTO agent_version (agent, version, sheet, reason, made_at_utc, current) "
                     "VALUES (?,?,?,?,?,1)", (name, version, json.dumps(current(conn, name)), "file", now))
    conn.execute("UPDATE agent_version SET decision = COALESCE(decision || ' | ', '') || ? "
                 "WHERE agent = ? AND version = ?", (text, name, version))


__all__ = ["BASE", "SPORTS", "current", "new_version", "revert", "check_change", "store"]
