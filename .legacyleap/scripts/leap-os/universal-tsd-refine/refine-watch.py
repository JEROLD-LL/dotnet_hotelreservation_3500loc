#!/usr/bin/env python3
"""Clean live log of a universal-tsd-refine run: agents, tool calls, milestones, time, progress %.

  refine-watch.py --project <project_dir> [--since-ms <epoch ms>] [--session <id>] [--quiet] [--once]

Reads the legacyleap-tui session database read-only (agents and their tool calls) and the run's
state.json (versions, scores). One line per event, for example:

  22:41:07 +05:58 [ 47%] ▶ shard-editor   Shard 3 edit
  22:41:12 +06:03 [ 47%]   │ shard-editor 3  read s_3.json
  22:42:50 +07:41 [ 52%]   │ shard-editor 3  check-shard v1.3 → ok, repeats 2
  22:43:31 +08:22 [ 55%] ✓ shard-editor   Shard 3 edit  2m24s · 14 tools · in 412k (91% cached) · out 19k · $0.33
  22:44:02 +08:53 [ 58%] ◆ v1 edited (6 parts merged, 10,912 words, repeats 21)
  22:46:01 +10:52 [ 72%] ◆ v1 scored 9.41  cor 9.9 cov 9.6 dep 9.5 dom 9.2 dia 9.6 rea 8.9  claims 34 (0 wrong)

--quiet hides the tool lines of subagents. The run exits when the main session is idle and the
state says published (or the TUI is gone, when --once is not used it keeps polling until then).
Cost uses Sonnet 5.5 list prices ($/MTok): input 2, cache write 2.5, cache read 0.10, output 10.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

DB = Path(os.environ.get("TUI_DB") or Path.home() / ".local/share/legacyleap/legacyleap-tui.db")
PRICE = {"in": 2.0, "write": 2.5, "read": 0.10, "out": 10.0}
# expected minutes per phase (measured on the 12 Nov runs); only used for progress % and ETA
EXPECT = {"evidence": 4.0, "write": 3.0, "repair": 1.0, "judge": 3.0, "fix": 2.0}
SKIP_TOOLS = {"todowrite", "todoread"}
SHORT_AGENT = re.compile(r"^universal-tsd-")


def short_agent(name: str) -> str:
    return SHORT_AGENT.sub("", name or "agent")


def fmt_k(n: float) -> str:
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e3 else str(int(n))


def fmt_dur(sec: float) -> str:
    sec = int(round(sec))
    return f"{sec // 60}m{sec % 60:02d}s" if sec >= 60 else f"{sec}s"


HAIKU_PRICE = {"in": 0.10, "write": 0.125, "read": 0.01, "out": 0.50}


def cost_of(fresh, write, read, out, model: str = "") -> float:
    k = HAIKU_PRICE if "haiku" in (model or "") else PRICE
    return (fresh * k["in"] + write * k["write"] + read * k["read"] + out * k["out"]) / 1e6


def tool_summary(tool: str, state: dict) -> str:
    inp = state.get("input") or {}
    out = state.get("output") or ""
    status = state.get("status")
    if status == "error":
        err = str(state.get("error") or "")
        why = "denied" if "prevents you from using" in err else err.strip().split("\n")[0][:70]
        what = inp.get("command") or inp.get("filePath") or inp.get("pattern") or ""
        return f"{tool} ✗ {why}  ({str(what).strip()[:60]})"
    if tool == "read":
        extra = f" @{inp['offset']}" if inp.get("offset") else ""
        return f"read {Path(str(inp.get('filePath', ''))).name}{extra}"
    if tool == "edit":
        delta = len(str(inp.get("newString", ""))) - len(str(inp.get("oldString", "")))
        return f"edit {Path(str(inp.get('filePath', ''))).name} ({'+' if delta >= 0 else ''}{delta} chars)"
    if tool == "write":
        return f"write {Path(str(inp.get('filePath', ''))).name} ({len(str(inp.get('content', '')))} chars)"
    if tool in ("grep", "glob"):
        where = Path(str(inp.get("path") or "")).name
        return f"{tool} '{str(inp.get('pattern', ''))[:50]}'" + (f" in {where}" if where else "")
    if tool == "bash":
        cmd = str(inp.get("command", ""))
        calls = re.findall(r"(?:tsd-refine-utils\.py|\$U)\s+([a-z][a-z-]+)([^;&|\n]*)", cmd)
        if calls:
            labels = []
            for sub, rest in calls:
                ver = re.search(r"--version (\d+)", rest)
                shard = re.search(r"--shard (\d+)", rest)
                labels.append(sub + (f" v{ver.group(1)}" if ver else "") + (f".{shard.group(1)}" if shard else ""))
            return f"{' + '.join(labels)} → {script_result(calls[-1][0], out)}"
        first = cmd.strip().split("\n")[0]
        return f"bash {first[:80]}"
    if tool == "validate_mermaid":
        ok = "valid" in out.lower() and "invalid" not in out.lower()
        return f"validate_mermaid → {'ok' if ok else out.strip()[:60]}"
    if tool.startswith("mcm_") or "_mcm_" in tool:
        arg = inp.get("query") or inp.get("pattern") or inp.get("symbol") or inp.get("path") or ""
        return f"{tool} '{str(arg)[:50]}'"
    if tool == "skill":
        return f"skill {inp.get('name', '')}"
    return tool


def script_result(sub: str, out: str) -> str:
    exit_m = re.search(r"exit=(\d+)", out)
    try:
        start = out.index("{")
        data, _ = json.JSONDecoder().raw_decode(out[start:])
    except (ValueError, json.JSONDecodeError):
        data = None
    if isinstance(data, dict):
        if "ok" in data:
            bits = ["ok" if data["ok"] else f"{len(data.get('errors') or [])} errors"]
            for key, label in (("repeats_here", "repeats"), ("repeats_left", "repeats"), ("code_speak_left", "code-speak")):
                if key in data:
                    bits.append(f"{label} {data[key]}")
            return ", ".join(bits)
        if "shards" in data:
            return f"{len(data['shards'])} parts"
        if "overall" in data:
            return f"overall {data['overall']}"
        keys = [k for k in ("version", "status", "token", "target", "project_id") if k in data]
        if keys:
            return ", ".join(f"{k}={Path(str(data[k])).name if k == 'target' else data[k]}" for k in keys)
        return "ok"
    line = out.strip().split("\n")[0] if out.strip() else ""
    return (line[:70] + (f" (exit {exit_m.group(1)})" if exit_m else "")) or "done"


class Watch:
    def __init__(self, args):
        self.project = Path(args.project).resolve()
        self.quiet = args.quiet
        self.since = args.since_ms or 0
        self.root = args.session
        self.t0 = None
        self.seen_parts: set = set()
        self.seen_sessions: set = set()
        self.done_sessions: set = set()
        self.session_info: dict = {}
        self.state_sig = {}
        self.phase_start = {}
        self.published = False
        self.work_root = None
        self.buffer: list = []

    # ------------------------------------------------------------ io
    def db(self):
        return sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)

    def out(self, mark: str, text: str, when: float | None = None) -> None:
        self.buffer.append((when or time.time(), mark, text))

    def flush(self) -> None:
        for when, mark, text in sorted(self.buffer, key=lambda e: e[0]):
            self.print_line(mark, text, when)
        self.buffer = []

    def print_line(self, mark: str, text: str, now: float) -> None:
        if self.t0 is None:
            self.t0 = now
        rel = fmt_dur(now - self.t0) if now - self.t0 >= 60 else f"{int(now - self.t0)}s"
        pct, eta = self.progress(now)
        stamp = datetime.fromtimestamp(now).strftime("%H:%M:%S")
        print(f"{stamp} +{rel:>6} [{pct:3d}%] {mark} {text}" + (f"   (ETA ≤{eta})" if eta and mark in "◆▶" else ""),
              flush=True)

    # ------------------------------------------------------------ progress
    def load_state(self):
        if not self.work_root:
            base = self.project / ".legacyleap/tsd-refine"
            if base.is_dir():
                for d in base.iterdir():
                    if (d / "state.json").is_file() and (d / "state.json").stat().st_mtime * 1000 >= self.since:
                        self.work_root = d
        if not self.work_root:
            return None
        try:
            return json.loads((self.work_root / "state.json").read_text())
        except (OSError, json.JSONDecodeError):
            return None

    def progress(self, now: float):
        state = self.load_state()
        if self.published:
            return 100, ""
        if not state:
            return 0, ""
        rounds = int((state.get("inputs") or {}).get("max_fix_rounds", 2))
        plan = [("evidence", EXPECT["evidence"]), ("write1", EXPECT["write"]), ("judge1", EXPECT["judge"])]
        for i in range(2, rounds + 2):
            plan += [(f"write{i}", EXPECT["fix"]), (f"judge{i}", EXPECT["judge"])]
        phase, cur = state.get("phase"), int(state.get("current") or 0)
        done = set()
        if phase != "evidence":
            done.add("evidence")
        for k in range(1, cur):
            done |= {f"write{k}", f"judge{k}"}
        if phase == "judge":
            done.add(f"write{cur}")
        current = next((name for name, _ in plan if name not in done), plan[-1][0])
        total = sum(w for _, w in plan)
        got = sum(w for name, w in plan if name in done)
        started = self.phase_start.setdefault(current, now)
        expect = dict(plan).get(current, 2.0)
        got += min(0.9, (now - started) / 60 / expect) * expect
        return min(99, int(100 * got / total)), f"{max(0.0, total - got):.0f} min (max; stops early on threshold)"

    # ------------------------------------------------------------ events
    def find_root(self, con) -> str | None:
        if self.root:
            return self.root
        row = con.execute(
            "SELECT id, time_created FROM session WHERE parent_id IS NULL AND directory=? AND time_created>=? "
            "ORDER BY time_created DESC LIMIT 1", (str(self.project), self.since)).fetchone()
        if row:
            self.root = row[0]
            self.t0 = row[1] / 1000
        return self.root

    def tree(self, con) -> list:
        return con.execute(
            "WITH RECURSIVE t(id) AS (SELECT ? UNION ALL SELECT s.id FROM session s JOIN t ON s.parent_id=t.id) "
            "SELECT s.id, s.parent_id, s.title, s.agent, s.time_created, s.time_updated, s.tokens_input, "
            "s.tokens_output, s.tokens_cache_read, s.tokens_cache_write, s.model FROM session s JOIN t ON s.id=t.id "
            "ORDER BY s.time_created", (self.root,)).fetchall()

    def label(self, sid: str) -> str:
        info = self.session_info.get(sid, {})
        agent = short_agent(info.get("agent", ""))
        m = re.search(r"(?:Shard|Part)\s+(\d+)", info.get("title", ""), re.I)
        return f"{agent} {m.group(1)}" if m else agent

    def poll(self) -> None:
        with self.db() as con:
            if not self.find_root(con):
                return
            sessions = self.tree(con)
            for sid, parent, title, agent, created, updated, tin, tout, tread, twrite, _model in sessions:
                self.session_info[sid] = {"title": title, "agent": agent, "created": created, "parent": parent}
                if sid not in self.seen_sessions:
                    self.seen_sessions.add(sid)
                    if parent:
                        short_title = re.sub(r" *\(@.*\)$", "", title)   # outside the f-string: a backslash in one fails before Python 3.12
                        self.out("▶", f"{short_agent(agent):<20} {short_title}", created / 1000)
                    else:
                        self.out("▶", f"run started · {short_agent(agent)} · {title}", created / 1000)
            ids = [s[0] for s in sessions]
            marks = ",".join("?" * len(ids))
            rows = con.execute(
                f"SELECT id, session_id, time_created, data FROM part WHERE session_id IN ({marks}) "
                "AND json_extract(data,'$.type')='tool' AND json_extract(data,'$.state.status') IN ('completed','error') "
                "ORDER BY time_updated", ids).fetchall()
            by_id = {s[0]: s for s in sessions}
            for pid, sid, created, data in rows:
                if pid in self.seen_parts:
                    continue
                self.seen_parts.add(pid)
                part = json.loads(data)
                tool, state = part.get("tool", ""), part.get("state") or {}
                end = ((state.get("time") or {}).get("end") or created) / 1000
                if tool == "task":
                    child = ((state.get("metadata") or {}).get("sessionId"))
                    self.finish(child, by_id.get(child), end, state)
                    continue
                if tool in SKIP_TOOLS:
                    continue
                is_main = not self.session_info.get(sid, {}).get("parent")
                if self.quiet and not is_main:
                    continue
                who = "main" if is_main else self.label(sid)
                self.out("│", f"  {who:<16} {tool_summary(tool, state)}", end)
        self.milestones()
        self.flush()

    def finish(self, sid, row, end, state) -> None:
        if not sid or sid in self.done_sessions:
            return
        self.done_sessions.add(sid)
        title = re.sub(r" *\(@.*\)$", "", (state.get("title") or (row[2] if row else "")))
        if not row:
            self.out("✓", f"{'subagent':<20} {title}", end)
            return
        _, _, _, agent, created, updated, tin, tout, tread, twrite, model = row
        with self.db() as con:
            ntools = con.execute("SELECT count(*) FROM part WHERE session_id=? AND json_extract(data,'$.type')='tool'",
                                 (sid,)).fetchone()[0]
        prompt = (tin or 0) + (tread or 0) + (twrite or 0)
        cached = 100 * (tread or 0) / max(1, prompt)
        usd = cost_of(tin or 0, twrite or 0, tread or 0, tout or 0, str(model or ""))
        mark = "✗" if state.get("status") == "error" else "✓"
        self.out(mark, f"{short_agent(agent):<20} {title}  {fmt_dur(end - created / 1000)} · {ntools} tools · "
                       f"in {fmt_k(prompt)} ({cached:.0f}% cached) · out {fmt_k(tout or 0)} · ${usd:.2f}", end)

    def milestones(self) -> None:
        state = self.load_state()
        if not state:
            return
        seen = getattr(self, "_seen", 0)
        events = state.get("timeline", [])
        for ev in events[seen:]:
            try:
                when = datetime.strptime(ev["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=__import__("datetime").timezone.utc).timestamp()
            except (KeyError, ValueError):
                when = None
            rest = {k: v for k, v in ev.items() if k not in ("at", "event", "dims")}
            dims = ev.get("dims")
            text = ev["event"] + (" " + " ".join(f"{k}={v}" for k, v in rest.items()) if rest else "")
            if dims:
                text += "  " + " ".join(f"{k[:4]} {v:.1f}" for k, v in dims.items())
            self.out("■" if ev["event"] == "published" else "◆", text, when)
            if ev["event"] == "published":
                self.published = True
        self._seen = len(events)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--since-ms", type=int, default=0)
    ap.add_argument("--session")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--once", action="store_true", help="print everything so far and exit")
    ap.add_argument("--pid", type=int, help="stop when this process exits")
    args = ap.parse_args()
    w = Watch(args)
    while True:
        try:
            w.poll()
        except sqlite3.Error:
            pass
        if args.once:
            return 0
        if args.pid and not _alive(args.pid):
            time.sleep(2)
            w.poll()
            return 0
        time.sleep(2)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


if __name__ == "__main__":
    sys.exit(main())
