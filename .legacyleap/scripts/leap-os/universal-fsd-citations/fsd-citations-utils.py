#!/usr/bin/env python3
"""State machine for the universal-fsd-citations agent.

``start`` converts a finished FSD Markdown to the BlockNote editor contract,
saves it uncited, and prints the first ``launch`` action. ``step`` collects the
finders' answers, retries a failed batch once, launches the next wave, and at
the end assembles, validates and saves the cited contract. Every command
prints one JSON action on stdout.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
FSD_SCRIPTS = SCRIPT_DIR.parent / "fsd"
PERSIST_SCRIPT = SCRIPT_DIR.parent / "mongodb-fsd-citations" / "persist_fsd.py"
for path in (FSD_SCRIPTS, SCRIPT_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from claims import extract_claims, make_batches, merge_results, usable_result  # noqa: E402
from editor_contract import validate_contract  # noqa: E402
from md_contract import DEFAULT_TITLE, build_contract, parity_problems, parse_document  # noqa: E402
from source_code import SourceCodeError, attach_code, mcm_code_fetcher  # noqa: E402

FINDER_AGENT = "universal-fsd-citation-finder"
LAUNCHER_AGENT = "universal-fsd-citations"
BATCH_TITLE_RE = re.compile(r"Cite (b_\d{4})\b")
# The TUI session store that records each session's tokens and cost (read-only here).
TUI_DB_ENV = "LEGACYLEAP_TUI_DB"
DEFAULT_TUI_DB = Path.home() / ".local" / "share" / "legacyleap" / "legacyleap-tui.db"
# Optional USD per million tokens, used only when the gateway reports no cost.
PRICE_IN_ENV = "FSD_CITATIONS_PRICE_INPUT_PER_MTOK"
PRICE_OUT_ENV = "FSD_CITATIONS_PRICE_OUTPUT_PER_MTOK"
USAGE_LOOKBACK_MS = 60_000
WORK_DIR = Path(".legacyleap") / "fsd-citations"
INPUT_GLOBS = (
    "comprehend/functional_doc/*/Latest_FSD_Document/Latest_fsd.md",
    "comprehend/functional_doc/*/Latest_fsd.md",
)
VERSION_RE = re.compile(r"v_?(\d+)(?:_refine)?")
PLAIN_ID_RE = re.compile(r"[A-Za-z0-9_.-]+")
SCOPE_APPLICATION = "application"
SCOPE_PROJECT = "project"
SCOPES = (SCOPE_APPLICATION, SCOPE_PROJECT)
DOC_TYPE = "fsd"
MAX_ATTEMPTS = 2
DEFAULT_MAX_PARALLEL = 4
DEFAULT_BATCH_SIZE = 25
OFF = ("off", "no", "false", "0")


class Failure(Exception):
    """A run cannot start or finish; the message is reported as an error action."""


def emit(payload: Dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def parse_raw(raw: str) -> Dict[str, str]:
    """``key=value`` words, plus one bare word as the input path."""
    try:
        words = shlex.split(raw)
    except ValueError:
        words = raw.split()
    found: Dict[str, str] = {}
    for word in words:
        key, sep, value = word.partition("=")
        if sep and re.fullmatch(r"[a-z_]+", key):
            found[key] = value
        elif "input" not in found:
            found["input"] = word
    return found


def resolve_input(root: Path, given: str) -> Path:
    """The FSD Markdown: a file, a folder holding one, or the newest CLI output."""
    if given:
        path = Path(given)
        path = path if path.is_absolute() else root / path
        candidates = [path] if path.is_file() else [
            path / "Latest_FSD_Document" / "Latest_fsd.md", path / "Latest_fsd.md"
        ]
    else:
        candidates = sorted(
            (p for pattern in INPUT_GLOBS for p in root.glob(pattern)),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise Failure(f"no FSD Markdown found ({given or 'comprehend/functional_doc/*'})")


def resolve_ids(root: Path, args: Dict[str, str]) -> Dict[str, Any]:
    """The stored document key and the project the finders read.

    ``app_id`` is the application id, or the project id when there is none.
    ``scope=project`` stores a project-level document; the default stores an
    application-level one, whose ``projectId`` is null.
    """
    metadata = read_json(root / ".legacyleap" / "metadata.json") or {}
    project_id = args.get("project_id") or str(metadata.get("project_id") or "") or root.name
    app_id = args.get("application_id") or str(metadata.get("application_id") or "") or project_id
    scope = args.get("scope", SCOPE_APPLICATION).lower()
    if scope not in SCOPES:
        raise Failure(f"scope must be one of {', '.join(SCOPES)}")
    for name, value in (("application id", app_id), ("project id", project_id)):
        if not PLAIN_ID_RE.fullmatch(value):
            raise Failure(f"{name} {value!r} is not a plain id")
    return {
        "app_id": app_id,
        "doc_project_id": project_id if scope == SCOPE_PROJECT else None,
        "project_id": project_id,
    }


def work_dir_name(ids: Dict[str, Any]) -> str:
    """One folder per stored document, kept to one path segment for the finders' write permission."""
    if ids["doc_project_id"] is None:
        return ids["app_id"]
    return f"{ids['app_id']}__{ids['doc_project_id']}"


def resolve_version(md_path: Path, given: str) -> int:
    if given:
        if not given.isdigit():
            raise Failure("version must be a whole number")
        return int(given)
    for parent in md_path.parents:
        # Only the version folder of the FSD (comprehend/functional_doc/v_<n> or v<n>_refine);
        # a workspace that lives under some unrelated ``v2`` folder must not count.
        match = VERSION_RE.fullmatch(parent.name)
        if match and parent.parent.name == "functional_doc":
            return int(match.group(1))
    return 0


def mermaid_reader(md_path: Path):
    """Read a diagram's .mmd: as linked, beside the Markdown, or by name in mermaid_diagram_images/."""
    base = md_path.parent

    def read(target: str) -> Optional[str]:
        linked = Path(target)
        for candidate in (
            linked if linked.is_absolute() else base / linked,
            base / "mermaid_diagram_images" / linked.name,
        ):
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8", errors="replace")
        return None

    return read


def system_name(md_path: Path) -> str:
    data = read_json(md_path.parent / "Latest_fsd.json") or {}
    name = data.get("system_name") if isinstance(data, dict) else None
    return f"{name} - {DEFAULT_TITLE}" if isinstance(name, str) and name.strip() else DEFAULT_TITLE


def persist(root: Path, state: Dict[str, Any], contract_path: Path) -> Tuple[bool, str]:
    """Save one contract through persist_fsd.py; returns (ok, its last line)."""
    if not state["persist"]:
        return False, "persist=off"
    key = ["--app-id", state["app_id"], "--type", DOC_TYPE, "--version", str(state["version"])]
    if state["doc_project_id"] is not None:
        key += ["--project-id", state["doc_project_id"]]
    result = subprocess.run(
        [sys.executable, str(PERSIST_SCRIPT), *key, "--editor-json", str(contract_path)],
        cwd=state["project_root"], capture_output=True, text=True, check=False,
    )
    output = (result.stdout + result.stderr).strip().splitlines()
    return result.returncode == 0, output[-1] if output else f"exit {result.returncode}"


def load_state(work_root: Path) -> Dict[str, Any]:
    state = read_json(work_root / "state.json")
    if not isinstance(state, dict):
        raise Failure(f"no run state in {work_root}")
    return state


def save_state(work_root: Path, state: Dict[str, Any]) -> None:
    write_json(work_root / "state.json", state)


def batch_paths(work_root: Path, batch_id: str) -> Tuple[Path, Path]:
    folder = work_root / "batches"
    return folder / f"{batch_id}.json", folder / f"{batch_id}.result.json"


def launch_next(work_root: Path, state: Dict[str, Any]) -> Dict[str, Any]:
    """Mark up to max_parallel pending batches running and print their tasks."""
    pending = [b for b, info in state["batches"].items() if info["status"] == "pending"]
    tasks = []
    total = len(state["batches"])
    state["waves"] = state.get("waves", 0) + 1
    state["last_mark"] = time.time()
    for batch_id in pending[: state["max_parallel"]]:
        info = state["batches"][batch_id]
        info["status"] = "running"
        info["attempts"] += 1
        info["wave"] = state["waves"]
        info["launched_at"] = time.time()
        batch_file, result_file = batch_paths(work_root, batch_id)
        result_file.unlink(missing_ok=True)
        tasks.append(
            {
                "agent": FINDER_AGENT,
                "description": f"Cite {batch_id} ({int(batch_id[2:])}/{total})",
                "prompt": (
                    f"batch={batch_file}\nresult={result_file}\n"
                    f"application_id={state['app_id']} project_id={state['project_id']}"
                ),
            }
        )
    save_state(work_root, state)
    done = sum(1 for info in state["batches"].values() if info["status"] == "done")
    return {
        "action": "launch",
        "work_root": str(work_root),
        "note": f"{done}/{total} batches done, launching {len(tasks)}",
        "tasks": tasks,
    }


def collect(work_root: Path, state: Dict[str, Any]) -> None:
    """Mark each running batch done when its result file is usable, else retry or fail it."""
    for batch_id, info in state["batches"].items():
        if info["status"] != "running":
            continue
        _, result_file = batch_paths(work_root, batch_id)
        result = read_json(result_file)
        if usable_result(result):
            info["status"] = "done"
        else:
            info["status"] = "pending" if info["attempts"] < MAX_ATTEMPTS else "failed"
        info["seconds"] = round(time.time() - info.get("launched_at", time.time()), 2)


def mark(state: Dict[str, Any], name: str, wave: Optional[int] = None) -> None:
    """Record the seconds since the previous mark under ``name`` (wave: the finder wave it covers)."""
    now = time.time()
    state.setdefault("timings", []).append(
        {"name": name, "seconds": round(now - state["last_mark"], 2), "wave": wave}
    )
    state["last_mark"] = now


def _zero() -> Dict[str, Any]:
    return {"tokens_input": 0, "tokens_output": 0, "cost": 0.0, "sessions": 0}


def _rate(name: str) -> Optional[float]:
    try:
        return float(os.environ[name])
    except (KeyError, ValueError):
        return None


def _price(bucket: Dict[str, Any]) -> Optional[float]:
    """The cost the gateway reported; else an estimate from the price env vars; else None."""
    if bucket["cost"] > 0:
        return round(bucket["cost"], 4)
    rate_in, rate_out = _rate(PRICE_IN_ENV), _rate(PRICE_OUT_ENV)
    if rate_in is None or rate_out is None:
        return None
    return round(bucket["tokens_input"] * rate_in / 1e6 + bucket["tokens_output"] * rate_out / 1e6, 4)


def _sum(values: List[Optional[float]]) -> Optional[float]:
    known = [value for value in values if value is not None]
    return round(sum(known), 4) if known else None


def usage_by_batch(state: Dict[str, Any]) -> Dict[str, Any]:
    """Tokens and cost per finder batch (all attempts) and for the launcher, from the TUI session store.

    Only sessions started in this project folder from a little before this run
    are counted. Returns ``source`` "tui-db", or "unavailable" with a reason.
    """
    db_path = Path(os.environ.get(TUI_DB_ENV) or DEFAULT_TUI_DB)
    if not db_path.is_file():
        return {"source": "unavailable", "reason": f"no TUI database at {db_path}",
                "launcher": _zero(), "batches": {}}
    since = int(state.get("started_ms", 0)) - USAGE_LOOKBACK_MS
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
        try:
            rows = conn.execute(
                "SELECT agent, title, cost, tokens_input, tokens_output FROM session "
                "WHERE directory = ? AND time_created >= ?",
                (state["project_root"], since),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return {"source": "unavailable", "reason": f"TUI database unreadable: {exc}",
                "launcher": _zero(), "batches": {}}
    launcher = _zero()
    batches: Dict[str, Dict[str, Any]] = {}
    for agent, title, cost, tokens_in, tokens_out in rows:
        match = BATCH_TITLE_RE.search(title or "")
        if match and agent == FINDER_AGENT:
            bucket = batches.setdefault(match.group(1), _zero())
        elif agent == LAUNCHER_AGENT:
            bucket = launcher
        else:
            continue
        bucket["tokens_input"] += tokens_in or 0
        bucket["tokens_output"] += tokens_out or 0
        bucket["cost"] += cost or 0.0
        bucket["sessions"] += 1
    return {"source": "tui-db", "launcher": launcher, "batches": batches}


def step_rows(state: Dict[str, Any], usage: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One row per step: seconds, and the tokens and cost of the finder batches it ran.

    A batch that was retried is counted in the wave of its last attempt.
    """
    rows = []
    for entry in state.get("timings", []):
        row = {"name": entry["name"], "seconds": entry["seconds"], "tokens_input": None,
               "tokens_output": None, "cost": None}
        if entry.get("wave"):
            members = [usage["batches"].get(b, _zero()) for b, info in state["batches"].items()
                       if info.get("wave") == entry["wave"]]
            row["tokens_input"] = sum(m["tokens_input"] for m in members)
            row["tokens_output"] = sum(m["tokens_output"] for m in members)
            row["cost"] = _sum([_price(m) for m in members])
        rows.append(row)
    return rows


def _tokens(count: int) -> str:
    if count >= 1_000_000:
        return f"{count / 1_000_000:.2f}M"
    if count >= 1_000:
        return f"{count / 1_000:.1f}k"
    return str(count)


def _money(value: Optional[float]) -> str:
    return "n/a" if value is None else f"${value:.4f}"


def finish(work_root: Path, state: Dict[str, Any]) -> Dict[str, Any]:
    """Merge every answer, build and validate the cited contract, save it, and report."""
    document = read_json(work_root / "document.json")
    claims = read_json(work_root / "claims.json") or []
    answers: List[Any] = []
    for batch_id, info in state["batches"].items():
        if info["status"] == "done":
            answers.extend(read_json(batch_paths(work_root, batch_id)[1])["claims"])

    citations, cited, counts = merge_results(claims, answers)
    contract, fallback = build_contract(document, cited)
    used = {key for block_id, pairs in cited.items() if block_id not in fallback for _, key in pairs}
    contract["citations"] = {key: value for key, value in citations.items() if key in used}
    try:
        no_code = attach_code(contract["citations"], mcm_code_fetcher())
    except SourceCodeError as exc:
        raise Failure(f"cannot read the cited parts' code from MCM: {exc}") from exc
    if no_code:
        state["notes"].append(f"parts with no code in MCM: {len(no_code)}")
    errors = validate_contract(contract)
    if errors:
        contract, _ = build_contract(document)
        state["notes"].append("cited contract invalid, saved uncited: " + "; ".join(errors[:3]))
    contract_path = work_root / "fsd-editor.contract.json"
    write_json(contract_path, contract)
    nothing_cited = bool(claims) and counts["cited"] == 0
    if nothing_cited:
        # Every finder failed or found nothing: keep whatever is stored for this key.
        saved, persist_line = False, "not saved: no claim was cited, the stored document is unchanged"
    else:
        saved, persist_line = persist(work_root, state, contract_path)
    mark(state, "merge and save final")

    failed = sorted(b for b, info in state["batches"].items() if info["status"] == "failed")
    unplaced = sum(len(cited[block_id]) for block_id in fallback)
    cited_claims = 0 if errors else counts["cited"] - unplaced
    confidences = [c["confidence"] for c in contract["citations"].values()]
    usage = usage_by_batch(state)
    steps = step_rows(state, usage)
    launcher = usage["launcher"]
    members = list(usage["batches"].values()) + [launcher]
    result = {
        "status": (
            "failed" if nothing_cited or (state["persist"] and not saved)
            else "partial" if failed or errors or fallback else "completed"
        ),
        "appId": state["app_id"],
        "projectId": state["doc_project_id"],
        "type": DOC_TYPE,
        "version": state["version"],
        "input": state["input"],
        "claims": counts["claims"],
        "cited_claims": cited_claims,
        "citations": len(contract["citations"]),
        "average_confidence": round(sum(confidences) / len(confidences), 2) if confidences else 0,
        "dropped_answers": counts["dropped_answers"],
        "failed_batches": failed,
        "uncited_blocks": fallback,
        "persisted": saved,
        "persist": persist_line,
        "notes": state["notes"],
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "total_seconds": round(sum(row["seconds"] for row in steps), 2),
        "timings": steps,
        "launcher_usage": {**launcher, "cost": _price(launcher)},
        "batch_usage": {
            b: {"attempts": state["batches"][b]["attempts"],
                "seconds": state["batches"][b].get("seconds"),
                "tokens_input": usage["batches"][b]["tokens_input"],
                "tokens_output": usage["batches"][b]["tokens_output"],
                "cost": _price(usage["batches"][b])}
            for b in sorted(usage["batches"])
        },
        "total_tokens_input": sum(m["tokens_input"] for m in members),
        "total_tokens_output": sum(m["tokens_output"] for m in members),
        "total_cost": _sum([_price(m) for m in members]),
        "usage_source": usage["source"],
        "usage_reason": usage.get("reason", ""),
    }
    write_json(work_root / "result.json", result)
    lines = report_lines(result)
    (work_root / "report.md").write_text(report_markdown(result, lines), encoding="utf-8")
    state["phase"] = "done"
    save_state(work_root, state)
    return {"action": "done", "work_root": str(work_root), "lines": lines}


def report_lines(result: Dict[str, Any]) -> List[str]:
    share = round(100 * result["cited_claims"] / result["claims"]) if result["claims"] else 0
    lines = [
        f"status: {result['status']}",
        f"cited {share}% of {result['claims']} claims with {result['citations']} citations, "
        f"average confidence {result['average_confidence']}",
        f"saved appId={result['appId']} projectId={result['projectId']} "
        f"type={result['type']} version={result['version']}: "
        f"{'yes' if result['persisted'] else 'no'} ({result['persist']})",
    ]
    if result["failed_batches"]:
        lines.append(f"failed batches: {', '.join(result['failed_batches'])}")
    if result["dropped_answers"]:
        lines.append(f"answers dropped for a bad claim id, confidence or source: {result['dropped_answers']}")
    lines.extend(result["notes"])
    if "total_seconds" in result:
        lines.append(f"time: {result['total_seconds']}s over {len(result['timings'])} steps")
        for row in result["timings"]:
            tokens = ("" if row["tokens_input"] is None else
                      f", {_tokens(row['tokens_input'])} in / {_tokens(row['tokens_output'])} out, "
                      f"cost {_money(row['cost'])}")
            lines.append(f"  step {row['name']}: {row['seconds']}s{tokens}")
        launcher = result["launcher_usage"]
        lines.append(f"  launcher (orchestration): {_tokens(launcher['tokens_input'])} in / "
                     f"{_tokens(launcher['tokens_output'])} out, cost {_money(launcher['cost'])}")
        lines.append(f"tokens: {_tokens(result['total_tokens_input'])} in / "
                     f"{_tokens(result['total_tokens_output'])} out")
        cost_note = (f"{_money(result['total_cost'])}" if result["total_cost"] is not None
                     else "n/a (gateway reported none; set "
                          f"{PRICE_IN_ENV} and {PRICE_OUT_ENV} to estimate)")
        lines.append(f"cost: {cost_note}")
        if result["usage_source"] != "tui-db":
            lines.append(f"usage not read: {result['usage_reason']}")
    return lines


def report_markdown(result: Dict[str, Any], lines: List[str]) -> str:
    """report.md: the summary lines, then one table per step and per finder batch."""
    out = ["# FSD citations", ""] + [f"- {line}" for line in lines if not line.startswith("  ")]
    out += ["", "## Steps", "", "| Step | Seconds | Tokens in | Tokens out | Cost |", "|---|---|---|---|---|"]
    for row in result.get("timings", []):
        tin = "-" if row["tokens_input"] is None else _tokens(row["tokens_input"])
        tout = "-" if row["tokens_output"] is None else _tokens(row["tokens_output"])
        out.append(f"| {row['name']} | {row['seconds']} | {tin} | {tout} | {_money(row['cost'])} |")
    launcher = result.get("launcher_usage", {})
    if launcher:
        out.append(f"| launcher (all waves) | - | {_tokens(launcher['tokens_input'])} | "
                   f"{_tokens(launcher['tokens_output'])} | {_money(launcher['cost'])} |")
    out += ["", "## Finder batches", "", "| Batch | Attempts | Seconds | Tokens in | Tokens out | Cost |",
            "|---|---|---|---|---|---|"]
    for batch, row in result.get("batch_usage", {}).items():
        out.append(f"| {batch} | {row['attempts']} | {row['seconds']} | {_tokens(row['tokens_input'])} | "
                   f"{_tokens(row['tokens_output'])} | {_money(row['cost'])} |")
    return "\n".join(out) + "\n"


def cmd_start(args: argparse.Namespace) -> Dict[str, Any]:
    started = time.time()
    root = Path(args.root).resolve()
    raw = parse_raw(args.raw or "")
    md_path = resolve_input(root, raw.get("input", ""))
    ids = resolve_ids(root, raw)
    version = resolve_version(md_path, raw.get("version", ""))
    try:
        max_parallel = int(raw.get("max_parallel") or DEFAULT_MAX_PARALLEL)
        batch_size = int(raw.get("batch_size") or DEFAULT_BATCH_SIZE)
    except ValueError as exc:
        raise Failure("max_parallel and batch_size must be whole numbers") from exc
    if max_parallel < 1 or batch_size < 1:
        raise Failure("max_parallel and batch_size must be at least 1")

    markdown = md_path.read_text(encoding="utf-8")
    try:
        document, notes = parse_document(markdown, mermaid_reader(md_path), system_name(md_path))
        uncited, _ = build_contract(document)
    except ValueError as exc:
        raise Failure(f"cannot convert {md_path}: {exc}") from exc
    problems = validate_contract(uncited) + parity_problems(markdown, uncited, document["title_added"])
    if problems:
        raise Failure(f"conversion of {md_path} is not faithful: " + "; ".join(problems[:5]))

    work_root = root / WORK_DIR / work_dir_name(ids)
    if work_root.exists():
        shutil.rmtree(work_root)
    claims = extract_claims(document)
    batches = make_batches(claims, batch_size)
    write_json(work_root / "document.json", document)
    write_json(work_root / "claims.json", claims)
    for index, batch in enumerate(batches, 1):
        write_json(batch_paths(work_root, f"b_{index:04d}")[0], {"claims": batch})
    uncited_path = work_root / "fsd-editor.uncited.json"
    write_json(uncited_path, uncited)

    state = {
        **ids,
        "version": version,
        "input": str(md_path),
        "project_root": str(root),
        "persist": raw.get("persist", "on").lower() not in OFF,
        "max_parallel": max_parallel,
        "phase": "citing",
        "notes": notes,
        "batches": {f"b_{i:04d}": {"status": "pending", "attempts": 0}
                    for i in range(1, len(batches) + 1)},
        "started_ms": int(started * 1000),
        "last_mark": started,
        "timings": [],
        "waves": 0,
    }
    mark(state, "convert")
    save_state(work_root, state)
    if not batches:
        return finish(work_root, state)
    action = launch_next(work_root, state)
    action["note"] = (
        f"converted {len(document['blocks'])} blocks, {len(claims)} claims in "
        f"{len(batches)} batches; " + action["note"]
    )
    return action


def cmd_step(args: argparse.Namespace) -> Dict[str, Any]:
    work_root = Path(args.work_root).resolve()
    state = load_state(work_root)
    if state.get("phase") == "done":
        return {"action": "done", "work_root": str(work_root),
                "lines": report_lines(read_json(work_root / "result.json"))}
    running = any(info["status"] == "running" for info in state["batches"].values())
    collect(work_root, state)
    if running:
        mark(state, f"finders wave {state['waves']}", wave=state["waves"])
    if any(info["status"] == "pending" for info in state["batches"].values()):
        return launch_next(work_root, state)
    return finish(work_root, state)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="State machine for the universal-fsd-citations agent.")
    sub = parser.add_subparsers(dest="command", required=True)
    start = sub.add_parser("start", help="convert the FSD, save it uncited, print the first action")
    start.add_argument("--raw", default="", help="the text the caller typed; may be empty")
    start.add_argument("--root", default=".", help="the project folder")
    start.set_defaults(handler=cmd_start)
    step = sub.add_parser("step", help="collect the finders' answers and print the next action")
    step.add_argument("--work-root", required=True)
    step.set_defaults(handler=cmd_step)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        emit(args.handler(args))
    except Failure as exc:
        emit({"action": "error", "message": str(exc)})
        return 1
    except Exception as exc:  # the launcher reads one JSON action, never a traceback
        emit({"action": "error", "message": f"{type(exc).__name__}: {exc}"})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
