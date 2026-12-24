"""Token usage and cost of a command run, per agent and overall, as the Legacyleap TUI recorded it.

`usage --start`  records when the run began (marker file under .legacyleap/usage/).
`usage`          reads the TUI's session database (read-only), finds the session that ran the command (the
                 top-level session of this directory active most recently, or --session ID), adds up its
                 assistant messages since the marker plus those of every subagent session below it,
                 groups them by agent, and writes <specs-dir>/usage-<run>-<start time to the millisecond>.json, so every run keeps its own report.

The cost is the figure the TUI itself stored for each message, so it matches the cost shown in the TUI.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import sqlite3
from pathlib import Path

from facts_common import ToolError, now_iso, write_json

TOKEN_KEYS = ("input", "output", "reasoning", "cache_read", "cache_write")


def _marker(ctx, run):
    return ctx.root / ".legacyleap" / "usage" / f"{run}.start"


def _parse_ts(text):
    try:
        ts = _dt.datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=_dt.timezone.utc)


def _db_path(args):
    if args.db:
        return Path(args.db)
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "legacyleap" / "legacyleap-tui.db"


def _zero():
    return {key: 0 for key in TOKEN_KEYS}


def _tokens_of(data):
    tok = data.get("tokens") or {}
    cache = tok.get("cache") or {}
    return {"input": tok.get("input") or 0, "output": tok.get("output") or 0, "reasoning": tok.get("reasoning") or 0,
            "cache_read": cache.get("read") or 0, "cache_write": cache.get("write") or 0}


def _run_session(conn, root, since_ms, session_id):
    """The session that ran the command: the one given, else the top-level session of *root* active most recently."""
    if session_id:
        row = conn.execute("SELECT id FROM session WHERE id = ?", (session_id,)).fetchone()
    else:
        row = conn.execute(
            "SELECT id FROM session WHERE directory = ? AND parent_id IS NULL AND time_updated >= ? "
            "ORDER BY time_updated DESC LIMIT 1", (str(root), since_ms)).fetchone()
    return row[0] if row else None


def _messages(db, root, since_ms, session_id=None):
    """Return (session id, assistant message data) for the run session and every subagent session below it."""
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        top = _run_session(conn, root, since_ms, session_id)
        if top is None:
            return None, []
        rows = conn.execute(
            "WITH RECURSIVE tree(id) AS (SELECT ? UNION ALL SELECT s.id FROM session s JOIN tree t ON s.parent_id = t.id) "
            "SELECT m.data FROM message m JOIN tree ON m.session_id = tree.id WHERE m.time_created >= ?",
            (top, since_ms)).fetchall()
    finally:
        conn.close()
    out = []
    for (raw,) in rows:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if data.get("role") == "assistant" and data.get("tokens") is not None:
            out.append(data)
    return top, out


def build_report(messages):
    by_agent = {}
    for data in messages:
        agent = data.get("agent") or data.get("mode") or "unknown-agent"
        entry = by_agent.setdefault(agent, {"agent": agent, "requests": 0, "models": set(), "tokens": _zero(), "cost_usd": 0.0})
        entry["requests"] += 1
        if data.get("modelID"):
            entry["models"].add(data["modelID"])
        for key, value in _tokens_of(data).items():
            entry["tokens"][key] += value
        entry["cost_usd"] += data.get("cost") or 0
    agents = sorted(by_agent.values(), key=lambda a: a["cost_usd"], reverse=True)
    total = {"requests": 0, "tokens": _zero(), "cost_usd": 0.0}
    for a in agents:
        a["models"] = sorted(a["models"])
        total["requests"] += a["requests"]
        total["cost_usd"] += a["cost_usd"]
        for key in TOKEN_KEYS:
            total["tokens"][key] += a["tokens"][key]
        a["cost_usd"] = round(a["cost_usd"], 4)
    total["cost_usd"] = round(total["cost_usd"], 4)
    return {"agents": agents, "total": total}


def cmd_usage(ctx, args):
    marker = _marker(ctx, args.run)
    if args.start:
        marker.parent.mkdir(parents=True, exist_ok=True)
        stamp = _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")
        marker.write_text(stamp + "\n", encoding="utf-8")
        return {"ok": True, "run": args.run, "started": stamp}, 0
    if args.since:
        since = _parse_ts(args.since)
        if since is None:
            raise ToolError(f"--since is not an ISO timestamp: {args.since}", 1)
    elif marker.is_file():
        since = _parse_ts(marker.read_text(encoding="utf-8"))
        if since is None:
            raise ToolError(f"start marker is not readable: {marker}", 2)
    else:
        raise ToolError(f"no start marker for run '{args.run}'; run `usage --start --run {args.run}` first or pass --since", 1)
    db = _db_path(args)
    if not db.is_file():
        raise ToolError(f"TUI session database not found: {db}", 2, hint="pass --db with its path")
    try:
        session, messages = _messages(db, ctx.root, int(since.timestamp() * 1000), args.session)
    except sqlite3.Error as exc:
        raise ToolError(f"cannot read the TUI session database: {exc}", 2)
    report = build_report(messages)
    if not report["agents"]:
        return {"ok": False, "error": "no session of this project has recorded usage since the start of the run",
                "searched": str(db), "directory": str(ctx.root), "since": since.isoformat()}, 1
    report.update({"run": args.run, "session": session, "since": since.isoformat(), "generated": now_iso(), "currency": "USD", "source": str(db)})
    stamp = since.astimezone(_dt.timezone.utc).strftime("%Y%m%dT%H%M%S") + f"{since.microsecond // 1000:03d}Z"
    out = ctx.specs / f"usage-{args.run}-{stamp}.json"
    write_json(out, report)
    report["written"] = str(out.relative_to(ctx.root)) if out.is_relative_to(ctx.root) else str(out)
    report["ok"] = True
    return report, 0
