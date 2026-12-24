#!/usr/bin/env python3
"""State machine for the universal-fsd-refine agent (any source language).

Derived from leap-os php-fsd-refine; see docs/universal-fsd-refine.md. A run is
fact base -> plan -> write -> check -> judge -> fix. This script does every step
that needs no model: it plans, assembles and checks versions, scores, decides
the next step and publishes. The agent only runs `start`, launches the tasks
each printed action lists, and runs `step` after them, so a run can be audited
and resumed from the work root alone.

Work root (<project>/.legacyleap/fsd-refine/<project_id>/):
  input/Draft_fsd.md                  byte-exact copy of the CLI draft
  source, source_profile.json         link to the source tree and what it holds
  mcm_digest.json                     summary of the scan's meta_cognitive_model.json
  evidence.json                       the fact base, written by universal-fsd-evidence-collector
  facts.json, plan.json, skeleton.md  the plan: one home section per fact, diagram slots, names
  packets/v_<n>_*.md                  what each writer task gets (write, fix or repair)
  parts/v_<n>/p_<k>.md                one file per `##` part, written by universal-fsd-writer
  versions/v_<n>.md                   assembled versions; v_0 is the draft with
                                      long prose lines wrapped for the read tool
  snapshots/v_<n>.md                  pristine copy of every finished version
  evaluations/v_<n>/correctness.json  written by universal-fsd-correctness-evaluator
  evaluations/v_<n>/quality.json      written by universal-fsd-quality-evaluator
  evaluations/v_<n>/scores.json       computed by `score`
  state.json, report.md, result.json

Exit codes: 0 ok, 1 usage or state error, 2 a subagent output must be redone
(score, check-draft, lint), 3 no application code found (check-evidence).
"""

from __future__ import annotations

import argparse
import contextlib
import fnmatch
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Callable, Dict, Iterator, List, NamedTuple, Optional, Tuple

SCHEMA_VERSION = 1
AGENT_NAME = "universal-fsd-refine"

WEIGHTS = {
    "coverage": 0.25,
    "correctness": 0.25,
    "depth": 0.15,
    "domain": 0.15,
    "diagrams": 0.10,
    "readability": 0.10,
}
QUALITY_DIMENSIONS = ("coverage", "domain", "depth", "diagrams", "readability")
VERDICT_CREDIT = {"VERIFIED": 1.0, "PARTIAL": 0.5, "UNSUPPORTED": 0.0, "CONTRADICTED": 0.0}
CONTRADICTED_PENALTY = 0.5
MIN_CLAIMS = 5

# legacyleap-ai _FSD_KPI_FIELDS; the flow reads them from Latest_fsd_metrics.json.
KPI_FIELDS = (
    "business_functions",
    "user_roles",
    "user_journeys",
    "business_rules",
    "integration_points",
    "issues_anomalies",
)
EVIDENCE_LISTS = (
    "frameworks",
    "modules",
    "entry_points",
    "user_roles",
    "entities",
    "business_rules",
    "integrations",
    "jobs",
)
STRUCTURE_LISTS = ("modules", "entry_points", "entities")
# a finished collection has something in each group: what the system does, what it keeps, what it checks or says,
# and how people reach it (C# monolith, Dec 9: functions and entities alone passed, and the FSD had no screens)
EVIDENCE_REQUIRED_GROUPS = (("business_functions",), ("entities",), ("business_rules", "messages"),
                            ("screens", "entry_points", "journeys"))
# code with view files also needs each of these (an application with pages has screens, messages and journeys)
UI_REQUIRED_LISTS = ("screens", "journeys", "messages")
# the collector prompt's per-category limits ("up to N"): a category that reaches its limit may have lost items
EVIDENCE_CAPS = {"frameworks": 10, "modules": 40, "business_functions": 30, "screens": 40, "entry_points": 150,
                 "user_roles": 30, "entities": 80, "business_rules": 80, "messages": 200, "integrations": 40,
                 "jobs": 40, "journeys": 25}

DEFAULT_THRESHOLD = 9.5
MAX_ITERATIONS_LIMIT = 10
PLATEAU_DELTA = 0.05
MIN_LENGTH_RATIO = 0.5  # CLI drafts repeat rules in several sections; removing repetition is allowed
MAX_REPORTED = 30

# The TUI read tool cuts every line at 2000 characters and appends "...".
READ_LINE_LIMIT = 2000
WRAP_AT = 1000
MIN_WRAP = 200

PUBLISH_STATUSES = (
    "threshold_met",
    "partial_services",  # microservices mode: one or more services produced no FSD; the others are published
    "max_iterations",
    "plateau",
    "loop_error",
    "passthrough_no_application_code",
    "passthrough_not_php",  # accepted for state written by php-fsd-refine
    "passthrough_evidence_unavailable",
    "passthrough_evaluation_failed",
)
# init publishes the draft under this status, so the flow still gets a document
# if the agent stops before its final publish.
PROVISIONAL_STATUS = "in_progress"
# legacyleap-ai find_fsd_output accepts exactly one fresh file matching this.
PUBLISH_GLOB = "*/comprehend/functional_doc/*/Latest_fsd.md"

# legacyleap-ai _validate_fsd_content rejects a document whose opening contains these.
REFUSAL_WINDOW = 1500
REFUSAL_MARKERS = (
    "i apologize",
    "i'm sorry",
    "sorry, but",
    "unable to access",
    "difficulties accessing",
    "cannot access",
    "don't have access",
    "do not have access",
    "system restrictions",
    "template that you can fill",
    "template you can fill",
)
META_PATTERNS = (
    (re.compile(r"\bmcm_[a-z_]+"), "tool name"),
    (re.compile(r"\bMCP\b"), "MCP mention"),
    (re.compile(r"\b(evidence|correctness|quality|scores|state)\.json\b"), "work file name"),
    (re.compile(r"\b(correctness|coverage|quality|readability|depth|overall) score\b", re.I), "score talk"),
    (re.compile(r"\[(VERIFIED|PARTIAL|UNSUPPORTED|CONTRADICTED)\]"), "verdict label"),
    (
        re.compile(r"\b(verified|confirmed|checked) (against|in|from) (the )?(source|code|codebase|repository)\b", re.I),
        "verification note",
    ),
    (re.compile(r"\b(refinement|evaluation) (iteration|round|pass|loop)\b", re.I), "process note"),
)

HEADING_RE = re.compile(r"^#{1,3}\s+\S")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
MERMAID_OPEN_RE = re.compile(r"^\s*```\s*mermaid\b")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)")
MERMAID_TYPE_RE = re.compile(
    r"^(flowchart|graph|sequenceDiagram|classDiagram|stateDiagram(-v2)?|erDiagram|journey|"
    r"gantt|pie|mindmap|timeline|quadrantChart|requirementDiagram|gitGraph|block-beta)\b"
)
MERMAID_THEME_RE = re.compile(r"^\s*(%%\{|style\s|classDef\s|linkStyle\s)|:::[A-Za-z_]")
BLOCK_START_RE = re.compile(r"^(([-*+]|\d+[.)])(\s|$)|#|>|\||```|~~~|<|[=\-_*]{3,}\s*$)")
SENTENCE_END_RE = re.compile(r"[.!?][\"')\]]?\s+(?=[A-Z])")
LIST_ITEM_RE = re.compile(r"^(\s*)([-*+]|\d+[.)])(\s+)")
QUOTE_RE = re.compile(r"^(\s*>\s?)+")


class Failure(Exception):
    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# A launch action for a microservices application can list 20+ tasks of ~4.5K characters each (75 KB on one line).
# The TUI cuts a line it shows at 2,000 characters and grep at 64 KB, so the orchestrator could not read its own
# task list. Past this size each prompt goes to a file under the work root and the task carries a short pointer.
BIG_ACTION_CHARS = 20000


def spill_prompts(payload: dict) -> dict:
    """The launch action with every prompt written to <work_root>/packets/_prompts/ and replaced by a short pointer.

    Under packets/ because the writer may read only packets, parts, evidence and the code: a prompt file elsewhere
    is refused by its read rules and the writer never starts."""
    root = Path(payload["work_root"])
    folder = root / "packets" / "_prompts"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    tasks = []
    for i, task in enumerate(payload.get("tasks") or []):
        prompt = task.get("prompt") or ""
        path = folder / f"{stamp}-{i:02d}.md"
        path.write_text(prompt, encoding="utf-8")
        tasks.append({**task, "prompt": f"Your full task input is in {path}. Read that file first: it is this task's prompt "
                                       f"(key=value inputs and instructions), exactly as if it had been given here.\nprompt_file={path}"})
    return {**payload, "tasks": tasks}


def emit(payload) -> None:
    text = json.dumps(payload, ensure_ascii=False)
    if (isinstance(payload, dict) and payload.get("action") == "launch" and payload.get("work_root")
            and len(text) > BIG_ACTION_CHARS):
        text = json.dumps(spill_prompts(payload), indent=1, ensure_ascii=False)
    print(text)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_json(path: Path, payload) -> None:
    write_atomic(path, (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise Failure(f"missing {path}")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Failure(f"{path} is not valid JSON: {exc}")


def _json_obj(path: Path) -> dict:
    """A model-written JSON file as an object: {} when it is missing, unreadable or not an object (a judge that wrote
    a list must never stop the run at publish)."""
    try:
        data = read_json(path)
    except Failure:
        return {}
    return data if isinstance(data, dict) else {}


def fresh_dir(folder: Path) -> None:
    """An empty folder at `folder` (whatever it held before is removed)."""
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)


# ---------------------------------------------------------------- state


def load(work_root: str) -> Tuple[Path, dict]:
    root = Path(work_root).absolute()
    path = root / "state.json"
    if not path.is_file():
        raise Failure(f"no state at {path}; run init first")
    return root, read_json(path)


def save(root: Path, state: dict) -> None:
    write_json(root / "state.json", state)


def version_file(root: Path, n: int) -> Path:
    return root / "versions" / f"v_{n}.md"


def snapshot_file(root: Path, n: int) -> Path:
    return root / "snapshots" / f"v_{n}.md"


def eval_dir(root: Path, n: int) -> Path:
    return root / "evaluations" / f"v_{n}"


def entry_for(state: dict, n: int) -> dict:
    entry = state["versions"].get(str(n))
    if entry is None:
        raise Failure(f"v_{n} does not exist")
    return entry


def version_numbers(state: dict) -> List[int]:
    return sorted(int(key) for key in state["versions"])


def overall_of(state: dict, n: int) -> Optional[float]:
    entry = state["versions"][str(n)]
    return entry["overall"] if entry.get("status") == "scored" else None


V0_RECOVER_SHARE = 0.10   # recover when more than this share of the draft's supported items is missing or still wrong
V0_RECOVER_MARGIN = 0.3   # the recovered version is chosen over the one it fixed unless it scores more than this lower


def recovery_preferred(state: dict, best: Optional[int]) -> Optional[int]:
    """`best`, or the scored recovery version that fixed it when that one scores at most V0_RECOVER_MARGIN lower:
    it puts back the draft's items the code supports, which a judge's small score difference should not undo."""
    if best is None:
        return None
    floor = overall_of(state, best) - V0_RECOVER_MARGIN - 1e-9
    for n in version_numbers(state):
        entry = state["versions"][str(n)]
        score = overall_of(state, n)
        if entry.get("recovery") and entry.get("base") == best and score is not None and score >= floor:
            return best_in_lineage(state, n)
    return best


def best_in_lineage(state: dict, root_version: int) -> int:
    """The best-scored version built on `root_version` (itself, or any version whose `base` chain reaches it; a tie
    goes to the later one): a fix round on top of the recovery version keeps its recovered items."""
    def descends(n: int) -> bool:
        seen = set()
        while n is not None and n not in seen:
            if n == root_version:
                return True
            seen.add(n)
            n = state["versions"].get(str(n), {}).get("base")
        return False
    best = root_version
    for n in version_numbers(state):
        score = overall_of(state, n)
        if score is not None and descends(n) and score >= (overall_of(state, best) or 0):
            best = n
    return best


def best_version(state: dict) -> Optional[int]:
    """Highest overall score; a tie goes to the later version (and a recovery round's version, see
    recovery_preferred, is chosen over the version it fixed); then no_worse_than_draft."""
    best = None
    for n in version_numbers(state):
        score = overall_of(state, n)
        if score is not None and (best is None or score >= overall_of(state, best)):
            best = n
    return no_worse_than_draft(state, recovery_preferred(state, best))


NO_WORSE_MARGIN = 0.5   # a judge dimension this much below the draft's counts as a downgrade
NO_WORSE_SWAP = 0.5     # another written version without a downgrade is chosen when it scores at most this much lower
NO_WORSE_GAIN = 1.0     # a version with a downgrade is published only when it scores at least this much above the draft


def draft_scored(state: dict) -> bool:
    return "0" in (state.get("versions") or {}) and overall_of(state, 0) is not None


def downgrades(state: dict, n: int) -> List[str]:
    """What version n does worse than the scored draft (v_0): a judge dimension more than NO_WORSE_MARGIN lower, or a
    larger share of its checked claims contradicted by the code. Empty when the draft was not scored."""
    if n == 0 or not draft_scored(state) or overall_of(state, n) is None:
        return []
    draft, version = state["versions"]["0"], state["versions"][str(n)]
    out = [f"{key} {version['scores'][key]} < draft {draft['scores'][key]}"
           for key in WEIGHTS if key in (draft.get("scores") or {}) and key in (version.get("scores") or {})
           and version["scores"][key] < draft["scores"][key] - NO_WORSE_MARGIN]

    def share(claims: dict) -> float:
        return int(claims.get("contradicted") or 0) / max(1, int(claims.get("checked") or 0))
    if share(version.get("claims") or {}) > share(draft.get("claims") or {}):
        out.append(f"contradicted claims {(version.get('claims') or {}).get('contradicted')} "
                   f"(draft {(draft.get('claims') or {}).get('contradicted')})")
    return out


def no_worse_than_draft(state: dict, best: Optional[int]) -> Optional[int]:
    """Never publish a refinement that is worse than the draft on some measure when it can be helped: `best` when it
    downgrades nothing; else the best-scored written version that downgrades nothing, when it is within
    NO_WORSE_SWAP of `best`; else the draft itself, unless `best` is at least NO_WORSE_GAIN above it overall (a large
    gain the draft would throw away: replays of 72 QA runs lost F1 every time a refined section went back to the
    draft's, so the guard works per version, not per section)."""
    if best is None or best == 0 or not downgrades(state, best):
        return best
    clean = [n for n in version_numbers(state) if n > 0 and overall_of(state, n) is not None and not downgrades(state, n)]
    if clean:
        alt = max(clean, key=lambda n: (overall_of(state, n), n))
        if overall_of(state, alt) >= overall_of(state, best) - NO_WORSE_SWAP - 1e-9:
            return alt
    if overall_of(state, best) < overall_of(state, 0) + NO_WORSE_GAIN - 1e-9:
        return 0
    return best


def restore_tampered(root: Path, state: dict) -> List[str]:
    """Put back finished versions that a subagent edited by mistake."""
    restored = []
    for n in version_numbers(state):
        entry = state["versions"][str(n)]
        expected = entry.get("sha256")
        path = version_file(root, n)
        if not expected or entry.get("status") in ("editing", "lint_failed", "failed"):
            continue
        if not path.is_file() or sha256_file(path) != expected:
            shutil.copyfile(snapshot_file(root, n), path)
            restored.append(f"v_{n}")
    return restored


def version_summary(state: dict) -> List[dict]:
    summary = []
    for n in version_numbers(state):
        entry = state["versions"][str(n)]
        summary.append(
            {
                "version": n,
                "base": entry.get("base"),
                "status": entry["status"],
                "overall": entry.get("overall"),
                "scores": entry.get("scores"),
                **({"downgrades": downgrades(state, n)} if downgrades(state, n) else {}),
            }
        )
    return summary


# ---------------------------------------------------------------- markdown


def outside_fences(lines: List[str]) -> Iterator[Tuple[int, str]]:
    in_fence = False
    for index, line in enumerate(lines):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            yield index, line


def headings(text: str) -> List[str]:
    return [line.strip() for _, line in outside_fences(text.split("\n")) if HEADING_RE.match(line)]


def missing_headings(expected: List[str], actual: List[str]) -> List[str]:
    missing = []
    position = 0
    for heading in expected:
        try:
            position = actual.index(heading, position) + 1
        except ValueError:
            missing.append(heading)
    return missing


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text))


def wrappable(line: str) -> bool:
    if line.startswith(("    ", "\t")):
        return False
    if line.lstrip().startswith(("#", "|", "<", "!", "[")):
        return False
    return line.count("|") < 2


def continuation_prefix(line: str) -> str:
    quote = QUOTE_RE.match(line)
    if quote:
        return quote.group(0)
    item = LIST_ITEM_RE.match(line)
    if item:
        return " " * len(item.group(0))
    return re.match(r"^\s*", line).group(0)


def safe_cut(line: str, cut: int) -> bool:
    before, after = line[:cut], line[cut:].lstrip()
    if not after or BLOCK_START_RE.match(after):
        return False
    if before.count("`") % 2 or before.count("**") % 2:
        return False
    return before.count("[") == before.count("]") and before.count("(") == before.count(")")


def find_cut(line: str, floor: int) -> Optional[int]:
    low = max(MIN_WRAP, floor + 1)
    sentence_ends = [m.end() for m in SENTENCE_END_RE.finditer(line, 0, WRAP_AT + 1)]
    spaces = [m.end() for m in re.finditer(r"\s+", line[: WRAP_AT + 1])]
    for candidates in (sentence_ends, spaces):
        for cut in reversed(candidates):
            if low <= cut <= WRAP_AT and safe_cut(line, cut):
                return cut
    return None


def split_line(line: str) -> List[str]:
    prefix = continuation_prefix(line)
    pieces: List[str] = []
    rest = line
    while len(rest) > WRAP_AT:
        cut = find_cut(rest, len(prefix) if pieces else 0)
        if cut is None:
            break
        pieces.append(rest[:cut].rstrip())
        rest = prefix + rest[cut:].lstrip()
    pieces.append(rest)
    return pieces


def soft_wrap(text: str) -> Tuple[str, int]:
    """Split long prose lines at sentence boundaries; Markdown renders them unchanged."""
    out: List[str] = []
    wrapped = 0
    in_fence = False
    for line in text.split("\n"):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence or len(line) <= WRAP_AT or not wrappable(line):
            out.append(line)
            continue
        pieces = split_line(line)
        wrapped += len(pieces) > 1
        out.extend(pieces)
    return "\n".join(out), wrapped


class MermaidValidator:
    def __init__(self, path: Path) -> None:
        self.path = path

    def check(self, code: str) -> Tuple[bool, str]:
        try:
            done = subprocess.run(
                [sys.executable, str(self.path), "--stdin", "--json"],
                input=code,
                capture_output=True,
                text=True,
                timeout=120,
            )
            out = done.stdout
            payload = json.loads(out[out.index("{") : out.rindex("}") + 1])
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            return False, f"validator failed: {exc}"
        if payload.get("valid"):
            return True, str(payload.get("type", ""))
        return False, str(payload.get("message", "invalid"))


def find_validator(root: Optional[Path]) -> Optional[MermaidValidator]:
    """validate_mermaid.py needs Node 20+ or Bun and calls every diagram invalid without one, so probe it first."""
    override = os.environ.get("FSD_REFINE_MERMAID_VALIDATOR", os.environ.get("PHP_FSD_REFINE_MERMAID_VALIDATOR", ""))
    if override == "none":
        return None
    candidates = [Path(override)] if override else []
    if root is not None:
        candidates.append(root.parent.parent / "tool" / "leap-os" / "validate_mermaid.py")
    candidates.append(Path(".legacyleap/tool/leap-os/validate_mermaid.py"))
    for path in candidates:
        if path.is_file():
            validator = MermaidValidator(path)
            return validator if validator.check("flowchart TD\n    A --> B")[0] else None
    return None


def mermaid_blocks(lines: List[str]) -> Iterator[Tuple[int, List[str]]]:
    index = 0
    while index < len(lines):
        if MERMAID_OPEN_RE.match(lines[index]):
            end = index + 1
            while end < len(lines) and not FENCE_RE.match(lines[end]):
                end += 1
            yield index + 2, lines[index + 1 : end]
            index = end + 1
        else:
            index += 1


def mermaid_errors(line_no: int, body: List[str], validator: Optional[MermaidValidator]) -> List[str]:
    statements = [line.strip() for line in body if line.strip() and not re.match(r"^\s*%%(?!\{)", line)]
    if not statements:
        return [f"line {line_no}: empty mermaid block"]
    errors = []
    if not MERMAID_TYPE_RE.match(statements[0]):
        errors.append(f"line {line_no}: mermaid block must start with a diagram type such as 'flowchart TD'")
    class_diagram = statements[0].startswith("classDiagram")
    for offset, line in enumerate(body):
        stripped = line.strip()
        if MERMAID_THEME_RE.search(stripped) or (not class_diagram and re.match(r"^class\s", stripped)):
            errors.append(f"line {line_no + offset}: mermaid styling is not allowed ({stripped[:60]})")
    if not errors and validator is not None:
        valid, message = validator.check("\n".join(body))
        if not valid:
            errors.append(f"line {line_no}: invalid mermaid: {message[:200]}")
    return errors


def lint(text: str, draft: str, validator: Optional[MermaidValidator]) -> List[str]:
    if not text.strip():
        return ["document is empty"]
    errors: List[str] = []
    lines = text.split("\n")
    if sum(1 for line in lines if FENCE_RE.match(line)) % 2:
        errors.append("a code fence is never closed")
    missing = missing_headings(headings(draft), headings(text))
    if missing:
        errors.append("draft headings missing or out of order: " + "; ".join(missing[:5]))
    draft_words, words = word_count(draft), word_count(text)
    if draft_words and words < MIN_LENGTH_RATIO * draft_words:
        errors.append(f"document shrank to {round(100 * words / draft_words)}% of the draft's words")
    for index, line in outside_fences(lines):
        n = index + 1
        for match in IMAGE_RE.finditer(line):
            if not re.match(r"(?i)(https?|data):", match.group(1)):
                errors.append(f"line {n}: image link to a local file ({match.group(1)[:80]}); use an inline mermaid block")
        if "{width=" in line:
            errors.append(f"line {n}: leftover image attribute {{width=...}}")
        if len(line) > READ_LINE_LIMIT:
            errors.append(f"line {n}: {len(line)} characters; keep lines under {WRAP_AT}")
        elif len(line) == READ_LINE_LIMIT + 3 and line.endswith("..."):
            errors.append(f"line {n}: ends where the read tool truncates lines; restore the full text")
        for pattern, label in META_PATTERNS:
            found = pattern.search(line)
            if found:
                errors.append(f"line {n}: {label} in published text ({found.group(0)})")
    opening = text.strip().lower()[:REFUSAL_WINDOW]
    if opening.startswith("cat:"):
        errors.append("document starts like a file-read error ('cat:')")
    errors.extend(f"refusal-style wording near the top ({marker})" for marker in REFUSAL_MARKERS if marker in opening)
    for line_no, body in mermaid_blocks(lines):
        errors.extend(mermaid_errors(line_no, body, validator))
    return errors


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[*_`#>|]", " ", text.lower())).strip()


# ---------------------------------------------------------------- code-speak and pointers
#
# Patterns the gate (`check-draft`) and `domain-scan` use to find code-speak, implementation detail and
# pointers in a document's prose. They run on the text alone.


# "See the Sign in journey for the complete logic": a statement replaced by a pointer. It reads as tidy
# de-duplication, but the rule loses its condition and outcome, so depth and coverage fall.
DEFERRAL_RE = re.compile(
    r"\b(?:see|refer to|described in|covered in|detailed in)\s+(?:the\s+)?[^.\n]{0,90}?\b(?:journeys?|sections?)\b",
    re.I,
)

CODE_EXTENSIONS = (
    "php|phtml|inc|java|jsp|jspx|kt|kts|scala|groovy|gradle|py|rb|erb|go|rs|cs|cshtml|razor|vb|vbhtml|vbs|aspx|ascx|"
    "asmx|fs|c|h|cc|cpp|hpp|m|mm|swift|js|jsx|mjs|ts|tsx|vue|svelte|dart|lua|pl|pm|sh|bat|ps1|cbl|cob|cpy|jcl|"
    "pli|rpg|rpgle|pas|dpr|dfm|frm|bas|cls|abap|sql|ddl|prc|pkb|pks|json|xml|xsd|wsdl|ya?ml|toml|ini|cfg|conf|"
    "properties|env|db|sqlite|html?|css|scss|less"
)

DOMAIN_PATTERNS = (
    (re.compile(r"\b[\w./-]{2,}\.(?:" + CODE_EXTENSIONS + r")\b"), "file name"),   # 2+ characters: "3 p.m." is a time
    (re.compile(r"\b\w+(?:::|->)\w+"), "code reference"),
    (re.compile(r"\$(?:_[A-Z]+|[a-z]\w*)\b"), "variable"),
    (
        re.compile(
            r"\b[A-Z][A-Za-z]*(?:Controller|Service|Repository|Middleware|Model|Provider|Handler|Manager|Factory"
            r"|Helper|Listener|Policy|Servlet|Action|Bean|Dao|DAO|Impl|Util|Utils|Activity|Fragment|ViewModel"
            r"|Resource|Endpoint|Interceptor|Filter|Adapter|Mapper|Dto|DTO|Entity|Command|Processor)\b"
        ),
        "class name",
    ),
    (re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b"), "snake_case name"),
    (re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+){1,}\b"), "constant name"),
    (re.compile(r"\b[a-z]+[A-Z][A-Za-z0-9]*\b"), "camelCase name"),
    (re.compile(r"\b(?:[a-z]+\.){2,}[A-Za-z]\w*\b"), "package name"),
    (re.compile(r"\b\w+\(\)"), "function call"),
    (re.compile(r"https?://\S+"), "URL"),
    (re.compile(r"(?<![\w/:.])/[A-Za-z0-9_{}-]+(?:/[A-Za-z0-9_{}.:-]+)+"), "URL path"),
    (re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE)\s+/"), "HTTP verb"),
    (re.compile(r"\b(?:SELECT\b.+\bFROM|INSERT INTO|DELETE FROM|CREATE TABLE|UPDATE\s+\w+\s+SET)\b"), "SQL"),
    (
        re.compile(
            r"\b(?:Eloquent|artisan|PDO|ORM|Hibernate|JPA|JDBC|EJB|JSP|Struts|Spring Boot|Django|Flask|ActiveRecord"
            r"|Entity Framework|LINQ|ASP\.NET|CICS|JCL|copybook|(?i:middleware|controllers?|namespaces?|servlets?))\b"
        ),
        "framework term",
    ),
)

# Implementation words that business readers stumble on. The quality evaluator marked these down in the
# 12 Nov runs ("HTML escaping", "seeding", "flash messages", "hashing", "RBAC"). Text inside double quotes
# is skipped: a message the user sees is quoted exactly, whatever words it uses.
JARGON_PATTERNS = (
    (
        re.compile(
            r"\b(?:HTML|CSS|JSON|XML|SQL(?:ite)?|MySQL|PostgreSQL|NoSQL|RBAC|ACL|CSRF|XSS|JWT|OAuth|LDAP|SHA-?\d+"
            r"|MD5|UUID|GUID|REST|SOAP|CRUD|ORM|API|HTTP|HTTPS|AJAX|DOM)\b"
        ),
        "technical acronym",
    ),
    (
        re.compile(
            r"(?i)\b(?:bcrypt|regex(?:es)?|regular expressions?|boolean|null|cookies?|flash (?:messages?|data)"
            r"|hash(?:es|ed|ing)?|escap(?:es|ed|ing)|seed(?:ed|ing)|seed data|payload|query strings?"
            r"|primary keys?|foreign keys?|stack traces?|unix time|epoch|session (?:variables?|ids?|data|store)"
            r"|database (?:tables?|columns?|rows?|schema)|auto-?increment(?:ed|ing)?|transactions? rollback)\b"
        ),
        "technical term",
    ),
    (
        re.compile(
            r"(?i)\b(?:compared as (?:plain )?text|counted in bytes|in bytes|trimm(?:ed|ing)|whitespace|auto-?fill\w*"
            r"|browser|hand-made request|forced request|posting directly|sends? a request|forged (?:form )?submissions?"
            r"|session (?:identifier|fixation|token)|brute[- ]force|cross-site"  # page reloads are interface behaviour (H11)
            r"|by (?:its |the )?id|codes? \d+ ?(?:to|-) ?\d+|YYYY|MM-DD)\b"
        ),
        "implementation detail",
    ),
    (re.compile(r"<[A-Za-z_ ]{2,20}>"), "template placeholder"),
)
DOUBLE_QUOTED_RE =re.compile(r"[\"“][^\"”\n]{1,200}[\"”]")


def domain_hits(text: str) -> List[dict]:
    """Code identifiers and framework talk in prose, tables and headings (code fences are skipped)."""
    hits: List[dict] = []
    for index, line in outside_fences(text.split("\n")):
        line = IMAGE_RE.sub(" ", line)  # a dead image link is the lint's business, not code-speak
        taken: List[Tuple[int, int]] = []
        for pattern, kind in DOMAIN_PATTERNS:
            for match in pattern.finditer(line):
                start, end = match.span()
                if any(start < other_end and other_start < end for other_start, other_end in taken):
                    continue
                taken.append((start, end))
                hits.append({"line": index + 1, "token": match.group(0)[:80], "kind": kind})
        quoted = [m.span() for m in DOUBLE_QUOTED_RE.finditer(line)]
        for pattern, kind in JARGON_PATTERNS:
            for match in pattern.finditer(line):
                start, end = match.span()
                if any(a <= start and end <= b for a, b in quoted):
                    continue
                if any(start < other_end and other_start < end for other_start, other_end in taken):
                    continue
                taken.append((start, end))
                hits.append({"line": index + 1, "token": match.group(0)[:80], "kind": kind})
    return sorted(hits, key=lambda hit: hit["line"])


# ---------------------------------------------------------------- repetition
#
# CLI drafts state one rule in several sections, and an editor that fixes a claim "everywhere it
# appears" multiplies that (the 12 Nov run went from 11 repeat groups in the draft to 46 in v_4, and
# readability stayed near 8). Repeats are found here, without a model: every sentence, list item and
# table row is reduced to word 3-gram shingles; an inverted index over the shingles yields candidate
# pairs (shingles shared by more than REPEAT_MAX_DF statements are skipped as boilerplate), a pair is a
# repeat when it shares >= REPEAT_MIN_SHARED shingles covering >= REPEAT_CONTAINMENT of the shorter one,
# and union-find joins pairs into groups. Cost grows with the number of statements times the average
# posting length, so it stays near-linear as documents grow (a min-hash LSH can replace the index when
# documents reach millions of words). Each group keeps one full statement in its home section; the
# others are to be shrunk to a short mention.

REPEAT_STOPWORDS = frozenset(
    "the a an and or of to in on for is are be by with as at it its this that from was were will can not no "
    "only when if then than into each any all their they them which who what also has have had does do been "
    "may must".split()
)
REPEAT_MIN_WORDS = 6
REPEAT_CONTAINMENT = 0.5
REPEAT_MIN_SHARED = 3
REPEAT_MAX_DF = 40
# Where the full statement of a repeated fact belongs, best first. Sections not listed rank after these.
HOME_SECTIONS = (
    "business logic", "validation rules", "decision points", "primary user journeys", "user actions and outcomes",
    "feature specifications", "core business functions", "business data types", "who uses it", "information flow",
    "user interactions", "external business connections", "glossary", "business value", "what this system does",
)
TABLE_RULE_RE = re.compile(r"^\|?\s*:?-{3,}")
SECTION_NUMBER_RE = re.compile(r"^[\d.]+\s+")


def section_key(title: str) -> str:
    """'3.1 Primary User Journeys - Sign in' / 'Feature Specifications (Listing)' -> the heading, lower case."""
    title = re.split(r"\s+[-–—/:>]\s+|\s*\(", str(title).strip(), maxsplit=1)[0]
    return SECTION_NUMBER_RE.sub("", normalize(title)).strip()


def shingle_set(text: str) -> set:
    words = [w for w in re.findall(r"[a-z0-9']+", str(text).lower()) if w not in REPEAT_STOPWORDS]
    return {" ".join(words[j:j + 3]) for j in range(len(words) - 2)}


LOCATE_CONTAINMENT = 0.4


def locate(phrase: str, items: List[dict], grams: List[set]) -> List[dict]:
    """Statements that say what `phrase` says (the same shingle test as the repeat finder)."""
    probe = shingle_set(phrase)
    if len(probe) < 3:
        return []
    found = []
    for item, g in zip(items, grams):
        shared = len(probe & g)
        if shared >= 3 and shared / max(1, min(len(probe), len(g))) >= LOCATE_CONTAINMENT:
            found.append(item)
    return found


def statements(text: str) -> List[dict]:
    """Sentences, list items and table rows outside code fences, with their line and `###`-level section."""
    found: List[dict] = []
    section = ""
    for index, line in outside_fences(text.split("\n")):
        heading = re.match(r"^(#{2,3})\s+(.*)", line)
        if heading:
            section = heading.group(2).strip()
            continue
        body = line.strip()
        if not body or TABLE_RULE_RE.match(body) or body.startswith("#") or body.startswith("!["):
            continue
        parts = [body] if body.startswith("|") else re.split(r"(?<=[.!?])\s+(?=[A-Z\"'“])", body)
        for part in parts:
            words = [w for w in re.findall(r"[a-z0-9']+", part.lower()) if w not in REPEAT_STOPWORDS]
            if len(words) >= REPEAT_MIN_WORDS:
                found.append({"line": index + 1, "section": section, "text": part, "words": words})
    return found


GLOSSARY_HEADING_RE = re.compile(r"(?i)\bglossary\b")


def repeat_groups(text: str) -> List[List[dict]]:
    """Groups of statements that say the same thing in two or more sections (preamble mentions excluded). The glossary
    is left out: a definition restates what a section says about its term, and the golden glossary does so."""
    items = [item for item in statements(text) if not GLOSSARY_HEADING_RE.search(item["section"])]
    shingles = [{" ".join(item["words"][j:j + 3]) for j in range(len(item["words"]) - 2)} for item in items]
    postings: Dict[str, List[int]] = {}
    for n, grams in enumerate(shingles):
        for gram in grams:
            postings.setdefault(gram, []).append(n)
    shared: Dict[Tuple[int, int], int] = {}
    for ids in postings.values():
        if len(ids) > REPEAT_MAX_DF:
            continue
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                shared[(ids[i], ids[j])] = shared.get((ids[i], ids[j]), 0) + 1
    parent = list(range(len(items)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for (a, b), count in shared.items():
        if items[a]["section"] == items[b]["section"] or not items[a]["section"] or not items[b]["section"]:
            continue
        if count >= REPEAT_MIN_SHARED and count / max(1, min(len(shingles[a]), len(shingles[b]))) >= REPEAT_CONTAINMENT:
            parent[find(a)] = find(b)
    groups: Dict[int, List[dict]] = {}
    for n in range(len(items)):
        groups.setdefault(find(n), []).append(items[n])
    return [members for members in groups.values() if len({m["section"] for m in members}) > 1]


def home_rank(section: str) -> int:
    key = section_key(section)
    return HOME_SECTIONS.index(key) if key in HOME_SECTIONS else len(HOME_SECTIONS)


def repeat_plan(text: str) -> List[dict]:
    """For each repeat group: the statement to keep in full, and the mentions to shrink."""
    plan = []
    for members in repeat_groups(text):
        longest = max(len(m["words"]) for m in members)
        candidates = [m for m in members if len(m["words"]) >= 0.7 * longest]
        keep = min(candidates, key=lambda m: (home_rank(m["section"]), -len(m["words"]), m["line"]))
        # only a mention the kept statement fully covers is shrunk: one with a detail the kept one lacks stays whole
        # (the repair pass shrank repeats that held their own detail, the same loss publish had, Dec 15)
        shrink = [m for m in members if m is not keep and m["section"] != keep["section"]
                  and repeat_covered(m["text"], keep["text"])]
        if shrink:
            plan.append({"keep": keep, "shrink": shrink})
    plan.sort(key=lambda item: -len(item["shrink"]))
    return plan


def repeats_for_brief(plan: List[dict], limit: int = 80) -> List[dict]:
    out = []
    for item in plan[:limit]:
        keep = item["keep"]
        out.append({
            "keep_in": keep["section"],
            "keep_line": keep["line"],
            "keep_text": keep["text"][:240],
            "shrink": [{"section": m["section"], "line": m["line"], "text": m["text"][:240]} for m in item["shrink"]],
        })
    return out


# ---------------------------------------------------------------- evaluations


def common_problems(data, evaluator: str, n: int, token: str) -> List[str]:
    if not isinstance(data, dict):
        return ["evaluation must be a JSON object"]
    problems = []
    if data.get("evaluator") != evaluator:
        problems.append(f"evaluator must be {evaluator!r}")
    if str(data.get("version")) != str(n):
        problems.append(f"version must be {n}")
    if data.get("token") != token:
        problems.append("token does not match this evaluation round (stale or copied output)")
    return problems


def correctness_problems(data, n: int, token: str) -> List[str]:
    problems = common_problems(data, "correctness", n, token)
    if problems:
        return problems
    claims = data.get("claims")
    if not isinstance(claims, list) or len(claims) < MIN_CLAIMS:
        return [f"claims must list at least {MIN_CLAIMS} checked claims"]
    for index, claim in enumerate(claims):
        if not isinstance(claim, dict) or not str(claim.get("claim", "")).strip():
            problems.append(f"claims[{index}] needs a claim")
        elif str(claim.get("verdict", "")).upper() not in VERDICT_CREDIT:
            problems.append(f"claims[{index}] verdict must be one of {', '.join(VERDICT_CREDIT)}")
    return problems[:10]


def quality_problems(data, n: int, token: str) -> List[str]:
    problems = common_problems(data, "quality", n, token)
    if problems:
        return problems
    scores = data.get("scores")
    if not isinstance(scores, dict):
        return ["scores must be an object"]
    for key in QUALITY_DIMENSIONS:
        value = scores.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 10:
            problems.append(f"scores.{key} must be a number from 0 to 10")
    if not isinstance(data.get("gaps", []), list):
        problems.append("gaps must be a list")
    repeats = data.get("repeats", [])
    if not isinstance(repeats, list) or not all(isinstance(r, dict) and isinstance(r.get("sentence"), str)
                                                and isinstance(r.get("earlier"), str) for r in repeats):
        problems.append("repeats must be a list of {sentence, earlier} objects with the exact sentences")
    kpi = data.get("kpi_items", {})
    if not isinstance(kpi, dict) or not all(isinstance(kpi.get(field, []), list) for field in KPI_FIELDS):
        problems.append("kpi_items must map each KPI field to a list of names")
    return problems


def claim_counts(claims: List[dict]) -> Dict[str, int]:
    counts = {verdict.lower(): 0 for verdict in VERDICT_CREDIT}
    for claim in claims:
        counts[str(claim["verdict"]).lower()] += 1
    counts["checked"] = len(claims)
    return counts


def correctness_score(counts: Dict[str, int]) -> float:
    credit = sum(weight * counts[verdict.lower()] for verdict, weight in VERDICT_CREDIT.items())
    raw = 10 * credit / counts["checked"] - CONTRADICTED_PENALTY * counts["contradicted"]
    return round(max(0.0, raw), 2)


def kpi_counts(root: Path, version: Optional[int], text: str) -> Dict[str, int]:
    """Count only the KPI names the quality evaluator listed that really appear in the document."""
    counts = {field: 0 for field in KPI_FIELDS}
    if version is None:
        return counts
    try:
        items = read_json(eval_dir(root, version) / "quality.json").get("kpi_items") or {}
    except Failure:
        return counts
    haystack = normalize(text)
    for field in KPI_FIELDS:
        names = {normalize(name) for name in items.get(field, []) if isinstance(name, str)}
        counts[field] = sum(1 for name in names if name and name in haystack)
    return counts


# ---------------------------------------------------------------- V0 retention
#
# How much of the draft's (V0's) distinctive content survives into a refined version. Units are taken from V0
# outside code fences: headings, **bold labels**, "quoted strings", numbers with their unit, and Title Case terms of
# 2-4 words. A unit is kept when its normalised text occurs in the refined document or, for a heading, label or
# term, when at least 75% (rounded up) of its content words occur in one paragraph. The stopwords and stemming are
# the investigation's own (not REPEAT_STOPWORDS / _stem), so the figures match it.

RETAIN_STOP = frozenset("a an the of and or to in on for with by at from is are be as this that it its into via per all any".split())
RETAIN_SHARE = 0.75
RETAIN_LOST_LIMIT = 50
_RETAIN_SYMBOLS_RE = re.compile(r"[\U0001F300-\U0001FAFF←-⇿☀-➿]")
_RETAIN_FUZZY_KINDS = ("heading", "label", "term")


def _retain_norm(text: str) -> str:
    text = _RETAIN_SYMBOLS_RE.sub(" ", text)
    text = re.sub(r"[*_`#>|\"“”]", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def _retain_words(text: str) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9]+", _retain_norm(text)) if w not in RETAIN_STOP and len(w) > 2]


def _retain_stem(word: str) -> str:
    for suffix in ("ations", "ation", "ings", "ing", "ies", "es", "s", "ed"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _retain_prose(text: str) -> str:
    return "\n".join(line for _, line in outside_fences(text.split("\n")))


def v0_units(text: str) -> List[dict]:
    """The draft's distinctive units, each {"kind", "text", "norm"}, one per (kind, norm), in the order found."""
    prose = _retain_prose(text)
    units: Dict[Tuple[str, str], dict] = {}

    def add(kind: str, raw: str) -> None:
        units.setdefault((kind, _retain_norm(raw)), {"kind": kind, "text": raw, "norm": _retain_norm(raw)})

    for m in re.finditer(r"(?m)^#{1,6}\s+(.*\S)", prose):
        title = re.sub(r"^[\W\d.)\s]*(sub-journey:|primary journey:)?\s*", "", m.group(1), flags=re.I)
        if _retain_words(title):
            add("heading", title)
    for m in re.finditer(r"\*\*([^*\n]{3,80})\*\*", prose):
        label = m.group(1).strip(" :-")
        if 1 <= len(label.split()) <= 8 and _retain_words(label):
            add("label", label)
    for m in re.finditer(r"[\"“]([^\"”\n]{3,200})[\"”]", prose):
        add("quote", m.group(1))
    for m in re.finditer(r"\b(\d+(?:[.,]\d+)?)\s*(%|[A-Za-z]+)", prose):
        if m.group(2).lower() not in ("st", "nd", "rd", "th"):
            add("number", m.group(0))
    for m in re.finditer(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})\b", prose):
        add("term", m.group(1))
    return list(units.values())


def _retain_index(doc: str) -> Tuple[str, List[set]]:
    prose = _retain_prose(doc)
    paragraphs = [{_retain_stem(w) for w in _retain_words(p)} for p in re.split(r"\n\s*\n", prose) if p.strip()]
    return _retain_norm(prose), paragraphs


def _retained_in(unit: dict, doc_norm: str, paragraphs: List[set]) -> bool:
    key = unit["norm"]
    if key and key in doc_norm:
        return True
    if unit["kind"] not in _RETAIN_FUZZY_KINDS:
        return False
    stems = {_retain_stem(w) for w in _retain_words(key)}
    if not stems:
        return True
    need = max(1, math.ceil(RETAIN_SHARE * len(stems)))
    return any(len(stems & paragraph) >= need for paragraph in paragraphs)


def retained(unit: dict, doc: str) -> bool:
    """Whether one V0 unit survives in doc (verbatim, or mostly reworded within one paragraph)."""
    return _retained_in(unit, *_retain_index(doc))


def retention_report(draft: str, doc: str) -> dict:
    """V0 units kept in doc: totals, ratio (3 decimals; None when the draft has no units), per kind, first lost."""
    doc_norm, paragraphs = _retain_index(doc)
    by_kind: Dict[str, List[int]] = {}
    lost: List[str] = []
    for unit in v0_units(draft):
        ok = _retained_in(unit, doc_norm, paragraphs)
        counts = by_kind.setdefault(unit["kind"], [0, 0])
        counts[0] += int(ok)
        counts[1] += 1
        if not ok and len(lost) < RETAIN_LOST_LIMIT:
            lost.append(unit["text"])
    total = sum(t for _, t in by_kind.values())
    kept = sum(k for k, _ in by_kind.values())
    return {"units": total, "kept": kept, "ratio": round(kept / total, 3) if total else None,
            "by_kind": by_kind, "lost": lost}


def publish_target(root: Path, raw: str) -> Path:
    output = Path(raw).absolute()
    if not fnmatch.fnmatchcase(output.as_posix(), PUBLISH_GLOB):
        raise Failure(f"output must match {PUBLISH_GLOB}; got {output}")
    if root in output.parents:
        raise Failure(f"output {output} is inside the work root")
    return output


def published_ledger(root: Path, state: dict, version: Optional[int]) -> Optional[dict]:
    """The V0 ledger of the version being published, kept as the work root's traceability.json (removed when the
    draft itself is published or the draft was not checked). A microservices parent's ledger is joined from the
    services' ledgers at assembly (services_ledger), before this publish."""
    target = root / "traceability.json"
    if state.get("mode") == "services":
        return read_json(target) if version and target.is_file() else None
    target.unlink(missing_ok=True)
    if not version or not ledger_available(root):
        return None
    try:
        ledger = v0_ledger(root, version)
    except (Failure, KeyError, TypeError, ValueError, AttributeError, OSError):
        return None
    write_json(target, ledger)
    return ledger


NEAR_COPY_MIN_WORDS = 5
NEGATION_WORDS = {"no", "not", "never", "cannot", "none", "nor", "only"}
# short words that change what a verb means: "check in" / "check out", "sign in" / "sign up" are different facts
PARTICLE_WORDS = {"in", "on", "up", "out", "off", "by", "to", "down", "over", "back", "away"}
BULLET_LABEL_RE = re.compile(r"^(\s*(?:[-*]|\d+\.)\s+\*\*[^*\n]+\*\*\s*[-\u2013\u2014:]?\s*)(.*)$")
BULLET_RE = re.compile(r"^(\s*(?:[-*]|\d+\.)\s+)(.*)$")


def _copy_stem(word: str) -> str:
    """A word without its plural or verb ending (accounts, lets, booked, booking -> account, let, book, book)."""
    word = word.lower()
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) > 4 and word.endswith(suffix) and not word.endswith("ss"):
            return word[:-len(suffix)]
    return word


VALUE_WORDS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
                "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12", "twenty": "20", "hundred": "100"}


def _copy_key(sentence: str) -> Tuple[frozenset, frozenset]:
    """(content words, value words): lower-cased words that carry meaning, and the case-kept words that carry a
    value (numbers, codes such as ADMIN, quoted texts) which two near-copies must share exactly. A number written
    as a word is its digits ("greater than zero" and "greater than 0" carry the same value)."""
    quoted = set(re.findall(r"[\"\u201c]([^\"\u201d]+)[\"\u201d]", sentence))
    words = [VALUE_WORDS.get(w.lower(), w) for w in re.findall(r"[A-Za-z0-9_']+", sentence.replace("’", "'"))]
    content = {_copy_stem(w) for w in words if (len(w) > 2 and w.lower() not in REPEAT_STOPWORDS)
               or w.lower() in NEGATION_WORDS or w.lower() in PARTICLE_WORDS}
    values = {w for w in words if re.search(r"\d", w) or (len(w) > 1 and w.isupper())} | quoted
    return frozenset(content), frozenset(values)


def split_outside_quotes(text: str) -> List[str]:
    """Sentences of a line, never cut inside a quoted message ("Room type locked. Retry." stays whole)."""
    pieces = re.split(r"(?<=[.!?])\s+(?=[A-Z\"'\u201c])", text)
    out: List[str] = []
    for piece in pieces:
        if out and (out[-1].count('"') % 2 == 1 or out[-1].count("\u201c") > out[-1].count("\u201d")):
            out[-1] += " " + piece
        else:
            out.append(piece)
    return out


def drop_duplicate_sections(text: str) -> str:
    """Keep one `##` section per title: a writer that also wrote another part's section (a second `## Glossary`)
    left two; the longer one stays, in its place."""
    lines = text.split("\n")
    starts = [i for i, line in outside_fences(lines) if re.match(r"^##\s+\S", line)]
    if len(starts) < 2:
        return text
    spans = [(start, (starts[k + 1] if k + 1 < len(starts) else len(lines))) for k, start in enumerate(starts)]
    by_title: Dict[str, List[Tuple[int, int]]] = {}
    for start, end in spans:
        by_title.setdefault(normalize(re.sub(r"^##\s+(\d+(\.\d+)*\.?\s+)?", "", lines[start])), []).append((start, end))
    drop = set()
    for group in by_title.values():
        if len(group) > 1:
            keep = max(group, key=lambda span: sum(len(line) for line in lines[span[0]:span[1]]))
            drop |= {i for span in group if span != keep for i in range(*span)}
    return "\n".join(line for i, line in enumerate(lines) if i not in drop) if drop else text


def has_children(lines: List[str], i: int) -> bool:
    """Line i is followed (past blank lines) by a line indented deeper: a bullet with sub-bullets."""
    indent = len(lines[i]) - len(lines[i].lstrip())
    for line in lines[i + 1:]:
        if line.strip():
            return len(line) - len(line.lstrip()) > indent
    return False


def drop_near_copies(text: str, log: Optional[List[dict]] = None) -> Tuple[str, int]:
    """Remove each sentence that repeats an earlier one (the evaluation's Redundancy counts sentences whose meaning is
    a near-copy of another). A sentence is a copy only when it has the words of one earlier sentence in the same
    order (case, punctuation, plural and verb endings and numbers written as words aside) and the same values; the
    first stays. A word test cannot tell "cancel" from "change", "check in" from "check out" or "can" from "cannot":
    an overlap threshold deleted 42 different facts in one C# monolith FSD (Dec 11), and a subset test still deleted
    "sign in" after "sign up" (PR #98 review): paraphrases are left to the judge-confirmed repeats. Headings, fields, tables, fences,
    images and the glossary (a definition restates its term) are never touched. Returns (text, sentences removed)."""
    lines = text.split("\n")
    seen: set = set()
    removed = 0
    in_glossary = False
    out_of_fence = {i for i, _ in outside_fences(lines)}
    keep: List[Optional[str]] = []
    for i, line in enumerate(lines):
        heading = re.match(r"^(#{1,6})\s+(.*)", line)
        if heading:
            if len(heading.group(1)) <= 2:
                in_glossary = bool(GLOSSARY_HEADING_RE.search(heading.group(2)))
            keep.append(line)
            continue
        body = line.strip()
        # structure stays: a label alone (a journey's or screen's title), a numbered step, fields, tables, fences
        if (i not in out_of_fence or in_glossary or not body or body.startswith(("|", "![", "<", "---"))
                or FIELD_LINE_RE.match(line) or re.fullmatch(r"\*\*[^*]+\*\*[.:]?", body) or re.match(r"^\d+\.\s", body)):
            keep.append(line)
            continue
        match = BULLET_LABEL_RE.match(line) or BULLET_RE.match(line)
        prefix, rest = (match.group(1), match.group(2)) if match else ("", line)
        sentences = split_outside_quotes(rest)
        kept = []
        dropped_here: List[str] = []
        lead = body.startswith("**")   # a bold-led paragraph or bullet: its first sentence names its subject
        for index, sentence in enumerate(sentences):
            if lead and index == 0 and not BULLET_LABEL_RE.match(line):
                kept.append(sentence)
                continue
            words, values = _copy_key(sentence)
            # every word in order (stems, numbers as digits): "must"/"may", "and"/"or" and word order all count
            key = (tuple(_copy_stem(VALUE_WORDS.get(w.lower(), w)) for w in re.findall(r"[A-Za-z0-9_']+", sentence.replace("’", "'"))),
                   values)
            if len(words) >= NEAR_COPY_MIN_WORDS:
                if key in seen:
                    removed += 1
                    dropped_here.append(sentence.strip())
                    continue
                seen.add(key)
            kept.append(sentence)
        if len(kept) == len(sentences):
            keep.append(line)
        elif kept and " ".join(kept).strip():
            keep.append(prefix + " ".join(kept))
        elif has_children(lines, i):
            keep.append(line)   # its sub-bullets would move under the bullet before it
            removed -= len(sentences) - len(kept)
            dropped_here = []
        else:
            keep.append(None)   # nothing left but a label or a bullet mark: the line goes
        if log is not None:
            log.extend({"step": "exact copy", "sentence": d, "kept": "the same sentence, said earlier"} for d in dropped_here)
    return "\n".join(line for line in keep if line is not None), removed


def _repeat_score(key: Tuple[frozenset, frozenset, bool], other: Tuple[frozenset, frozenset, bool]) -> Optional[float]:
    """The Jaccard of two sentences' content words when the first can be a repeat of the second, else None: both have
    NEAR_COPY_MIN_WORDS+ content words, the same polarity, the other carries every value of the first, and they share
    REPEAT_CANDIDATE_JACCARD of their words (or REPEAT_CANDIDATE_CONTAINED of the first's). Keys are
    (_copy_key words, values, negated)."""
    (words, values, neg), (o_words, o_values, o_neg) = key, other
    if min(len(words), len(o_words)) < NEAR_COPY_MIN_WORDS or neg != o_neg or not values <= o_values:
        return None
    shared = len(words & o_words)
    jaccard = shared / len(words | o_words)
    return jaccard if jaccard >= REPEAT_CANDIDATE_JACCARD or shared / len(words) >= REPEAT_CANDIDATE_CONTAINED else None


# bounds, each written several ways: "no more than 3" is "at most 3" and never "more than 3" (longest forms first)
BOUNDS = (("<=", r"(?:no|not)\s+more\s+than|at\s+most|up\s+to"), (">=", r"(?:no|not)\s+(?:less|fewer)\s+than|at\s+least"),
          ("by", r"(?:no|not)\s+later\s+than|on\s+or\s+before"), ("from", r"(?:no|not)\s+earlier\s+than|on\s+or\s+after"),
          (">", r"(?:more|greater)\s+than"), ("<", r"(?:less|fewer)\s+than"), ("after", r"later\s+than"), ("before", r"earlier\s+than"))
BOUND_RES = [(mark, re.compile(r"(?i)\b(?:" + forms + r")\b")) for mark, forms in BOUNDS]


def _bounds(sentence: str) -> Tuple[str, frozenset]:
    """The sentence without its bound phrases, and the bounds it states as marks (<=, >=, >, <, by, from, ...)."""
    marks = set()
    for mark, pattern in BOUND_RES:
        if pattern.search(sentence):
            marks.add("bound:" + mark)
            sentence = pattern.sub(" ", sentence)
    return sentence, frozenset(marks)


def polarity(sentence: str) -> bool:
    """True when a sentence denies something ("cannot cancel", "never approves"). A bound is not a denial: "no more
    than three" says what "at most three" says (the bound itself is compared as a value, see _repeat_key)."""
    return negated(_bounds(sentence)[0])


def _repeat_key(sentence: str) -> Tuple[frozenset, frozenset, bool]:
    """(content words, values and bounds, polarity): a bound must be carried like a number, so "later than 5 days"
    never pairs with "not later than 5 days"."""
    rest, marks = _bounds(sentence)
    words, values = _copy_key(rest)
    return words | marks, values | marks, negated(rest)


def _whole_forms(line: str) -> set:
    """The normalized forms a structural line can be quoted by: the line, the line without its list mark or bold
    label, and each of that text's sentences ("1. The system checks ..." is quoted as "The system checks ...")."""
    forms = {normalize(line)}
    rest = re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", line)
    rest = re.sub(r"^\s*\*\*[^*\n]+\*\*\s*[-\u2013\u2014:]?\s*", "", rest)
    forms.add(normalize(rest))
    forms.update(normalize(piece) for piece in split_outside_quotes(rest))
    return {f for f in forms if f}


# A repeat the judge listed or confirmed is removed only when the sentence that stays carries what it says: the
# judge pairs sentences on topic, and a pair on one topic can still differ in a detail ("each role sees a different
# home page" was removed because a kept sentence listed the roles; 428 of 1,303 confirmed removals in five Dec 11-13
# runs held 3+ content words the kept sentence lacked).
REPEAT_KEEP_MAX_MISSING = 0.34   # most of the removed sentence's content words must be in the kept one
REPEAT_KEEP_RARE_DF = 2          # a word said in at most this many sentences of the document is a rare detail
REPEAT_KEEP_RARE_MISSING = 2     # this many rare words missing from the kept sentence keep the repeat
REPEAT_GENERIC_WORDS = frozenset(
    "system user users staff member members page pages screen screens show shows shown record records keep keeps "
    "data information also only each every there their them they then when once after before used using".split())


GUARD_STOP = RETAIN_STOP | frozenset(
    "can must may will should not no nor has have had was were been being which who whom whose what where while than "
    "then so such also only own one two both either neither more most other others same some".split())


def _guard_stem(word: str) -> str:
    word = word.lower().strip("'-")
    for suffix in ("ing", "ies", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return word


def _guard_words(sentence: str) -> set:
    """Content-word stems of a sentence (stop words and words under three letters left out)."""
    return {_guard_stem(w) for w in re.findall(r"[A-Za-z][A-Za-z'-]*", sentence)
            if len(w) > 2 and w.lower() not in GUARD_STOP}


def repeat_word_counts(text: str) -> Dict[str, int]:
    """In how many prose sentences of the document each content-word stem appears (the rarity of a detail)."""
    counts: Dict[str, int] = {}
    for sentence, _ in _prose_sentences(text, keepers=True):
        for stem in _guard_words(sentence):
            counts[stem] = counts.get(stem, 0) + 1
    return counts


def repeat_covered(sentence: str, kept: str, counts: Optional[Dict[str, int]] = None) -> bool:
    """Whether `kept` carries what `sentence` says, so removing `sentence` loses nothing: every quoted text and every
    name (a capitalised word after the first) of `sentence` is in `kept`, fewer than two of its rare words are missing
    from it, and at most REPEAT_KEEP_MAX_MISSING of its content words are. A word counts as present when its first five
    letters start a word of `kept` (record / recorded / recording)."""
    have = _guard_words(kept)
    prefixes = {w[:5] for w in have if len(w) >= 5}

    def present(stem: str) -> bool:
        return stem in have or (len(stem) >= 5 and stem[:5] in prefixes)

    low_kept = kept.lower()
    for quote in re.findall(r"[\"“]([^\"”]{3,})[\"”]", sentence):
        if quote.lower().strip(" .") not in low_kept:
            return False
    tokens = re.findall(r"[A-Za-z][A-Za-z'-]*", sentence)
    for token in tokens[1:]:
        if token[0].isupper() and token.lower() not in GUARD_STOP and not present(_guard_stem(token)):
            return False
    words = _guard_words(sentence)
    if not words:
        return True
    missing = {w for w in words if not present(w)}
    # one rare word alone is often a synonym ("hold" for "keep"); two or more are a detail the kept sentence lacks
    if counts is not None and sum(counts.get(w, 0) <= REPEAT_KEEP_RARE_DF and w not in REPEAT_GENERIC_WORDS
                                  for w in missing) >= REPEAT_KEEP_RARE_MISSING:
        return False
    return len(missing) / len(words) <= REPEAT_KEEP_MAX_MISSING


def drop_listed_repeats(text: str, repeats: List[dict], log: Optional[List[dict]] = None) -> Tuple[str, int]:
    """Remove each sentence the quality judge listed as saying again what another sentence says (`earlier`), when
    that sentence is still in the text: before it, or after it when it is not listed for removal itself (a later
    sentence that says more keeps the fact). The structure drop_near_copies keeps stays too: titles, numbered steps,
    fields, tables, fences, the glossary and a bold-led paragraph's first sentence. A listed pair counts only when it
    passes the checks a candidate pair passes (_repeat_score: values, polarity, word overlap, enough words), and
    `earlier` must be a whole sentence or line of the text: an `earlier` of "a" matched anywhere (PR #98 review)."""
    wanted: Dict[str, List[str]] = {}
    kept_text: Dict[Tuple[str, str], str] = {}   # (sentence, earlier), normalized -> the earlier sentence as written
    counts = repeat_word_counts(text) if repeats else {}
    for item in repeats or []:
        if isinstance(item, dict) and _txt(item.get("sentence")) and _txt(item.get("earlier")):
            sentence, earlier = _txt(item["sentence"]), _txt(item["earlier"])
            if _repeat_score(_repeat_key(sentence), _repeat_key(earlier)) is None:
                continue
            if not repeat_covered(sentence, earlier, counts):
                if log is not None:   # kept: the sentence that would stay does not say all of it
                    log.append({"step": "repeat kept (not covered)", "sentence": sentence, "kept": earlier, "removed": False})
                continue
            wanted.setdefault(normalize(sentence), []).append(normalize(earlier))
            kept_text[(normalize(sentence), normalize(earlier))] = earlier
    if not wanted:
        return text, 0
    lines = text.split("\n")
    out_of_fence = {i for i, _ in outside_fences(lines)}

    def fixed(i: int, line: str, heading) -> bool:
        body = line.strip()
        return bool(heading or i not in out_of_fence or not body or body.startswith(("|", "![", "<", "---"))
                    or FIELD_LINE_RE.match(line) or re.fullmatch(r"\*\*[^*]+\*\*[.:]?", body) or re.match(r"^\d+\.\s", body))

    # the whole text, normalized piece by piece, so "is it said after this sentence" needs no copy of the rest
    pieces: List[str] = []
    forms_at: List[Tuple[int, str]] = []
    for i, line in enumerate(lines):
        heading = re.match(r"^(#{1,6})\s+(.*)", line)
        if fixed(i, line, heading):
            forms_at += [(len(pieces), form) for form in _whole_forms(line)]
            pieces.append(normalize(line))
            continue
        match = BULLET_LABEL_RE.match(line) or BULLET_RE.match(line)
        prefix, rest = (match.group(1), match.group(2)) if match else ("", line)
        pieces.append(normalize(prefix))
        pieces.extend(normalize(sentence) for sentence in split_outside_quotes(rest))
        forms_at += [(len(pieces) - 1, form) for form in _whole_forms(line)]   # the whole line, said at its end
    where: Dict[str, List[int]] = {}   # each whole piece (and a structural line's quoted forms) and its positions
    for index, piece in enumerate(pieces):
        where.setdefault(piece, []).append(index)
    for index, form in forms_at:
        where.setdefault(form, []).append(index)

    said: set = set()   # the whole pieces before the current sentence, without the sentences dropped
    removed = 0
    in_glossary = False
    position = -1
    keep: List[Optional[str]] = []
    for i, line in enumerate(lines):
        heading = re.match(r"^(#{1,6})\s+(.*)", line)
        if heading and len(heading.group(1)) <= 2:
            in_glossary = bool(GLOSSARY_HEADING_RE.search(heading.group(2)))
        if fixed(i, line, heading) or in_glossary:
            if not fixed(i, line, heading):   # a glossary line was cut into pieces like prose
                match = BULLET_LABEL_RE.match(line) or BULLET_RE.match(line)
                position += 1 + len(split_outside_quotes(match.group(2) if match else line))
            else:
                position += 1
            keep.append(line)
            said.update(_whole_forms(line))
            continue
        match = BULLET_LABEL_RE.match(line) or BULLET_RE.match(line)
        prefix, rest = (match.group(1), match.group(2)) if match else ("", line)
        position += 1   # the bullet's mark
        sentences = split_outside_quotes(rest)
        lead = line.strip().startswith("**") and not BULLET_LABEL_RE.match(line)
        kept = []
        for index, sentence in enumerate(sentences):
            position += 1
            key = normalize(sentence)
            earlier = wanted.get(key)
            stays = [e for e in earlier or [] if e and (e in said or (e not in wanted and any(at > position for at in where.get(e, ()))))]
            if stays and not (lead and index == 0):
                removed += 1
                if log is not None:
                    log.append({"step": "repeat", "sentence": sentence.strip(), "kept": kept_text.get((key, stays[0]), stays[0])})
                continue
            kept.append(sentence)
            said.add(key)
        if kept:
            said.update(_whole_forms(prefix + " ".join(kept)))   # a quote of the whole line (or of it without its label)
        if len(kept) == len(sentences):
            keep.append(line)
        elif kept:
            keep.append(prefix + " ".join(kept))
    return "\n".join(line for line in keep if line is not None), removed


REPEAT_CANDIDATE_JACCARD = 0.4      # 97% of the evaluation's repeated pairs (cosine 0.90+) share this much or more
REPEAT_CANDIDATE_CONTAINED = 0.6
REPEAT_CANDIDATE_LIMIT = 400


def _prose_sentences(text: str, keepers: bool = False) -> Iterator[Tuple[str, bool]]:
    """(sentence, removable) for the prose of a document in order. Not removable: a bold-led paragraph's first
    sentence, and with `keepers` a numbered step's or a field's sentences (they stay, but another sentence may repeat
    them); never yielded: titles, tables, fences, images and the glossary (a definition restates its term)."""
    lines = text.split("\n")
    out_of_fence = {i for i, _ in outside_fences(lines)}
    in_glossary = False
    for i, line in enumerate(lines):
        heading = re.match(r"^(#{1,6})\s+(.*)", line)
        if heading:
            if len(heading.group(1)) <= 2:
                in_glossary = bool(GLOSSARY_HEADING_RE.search(heading.group(2)))
            continue
        body = line.strip()
        if (i not in out_of_fence or in_glossary or not body or body.startswith(("|", "![", "<", "---"))
                or re.fullmatch(r"\*\*[^*]+\*\*[.:]?", body)):
            continue
        step = re.match(r"^\d+\.\s+(.*)", body)
        if step or FIELD_LINE_RE.match(line):
            if keepers:
                rest = step.group(1) if step else re.sub(r"^\s*(?:[-*]\s+)?\*\*[^*]+:\*\*\s*", "", line)
                for sentence in split_outside_quotes(rest):
                    yield sentence.strip(), False
            continue
        match = BULLET_LABEL_RE.match(line) or BULLET_RE.match(line)
        rest = match.group(2) if match else line
        lead = body.startswith("**") and not BULLET_LABEL_RE.match(line)
        for index, sentence in enumerate(split_outside_quotes(rest)):
            yield sentence.strip(), not (lead and index == 0)


def repeat_candidates(text: str, limit: int = REPEAT_CANDIDATE_LIMIT) -> List[dict]:
    """Pairs for the quality judge to confirm: each removable sentence with the sentence closest to it that says at
    least as much. The other sentence carries every value of the removable one (numbers, codes, quoted texts) and
    they share REPEAT_CANDIDATE_JACCARD of their content words (or REPEAT_CANDIDATE_CONTAINED of the removable one's
    words), and both have the same polarity ("can" never pairs with "cannot"). The other may be a numbered step or a field, and may come later when it says more (more values, or a
    step). The `limit` closest pairs are kept, listed in document order: a long document never runs out of room
    before its later sections (C# 500, Dec 10: the first 300 in order ended inside the data section)."""
    rows: List[Tuple[str, bool, frozenset, frozenset, bool]] = []
    for sentence, removable in _prose_sentences(text, keepers=True):
        words, values, neg = _repeat_key(sentence)
        if len(words) >= NEAR_COPY_MIN_WORDS:
            rows.append((sentence, removable, words, values, neg))
    postings: Dict[str, List[int]] = {}
    for index, (_, _, words, _, _) in enumerate(rows):
        for word in words:
            postings.setdefault(word, []).append(index)
    common = max(40, len(rows) // 5)   # a word in a fifth of the sentences tells no pair apart
    found: List[Tuple[float, int, str]] = []
    for index, (sentence, removable, words, values, neg) in enumerate(rows):
        if not removable:
            continue
        shared_counts: Dict[int, int] = {}
        for word in words:
            hits = postings.get(word, [])
            if len(hits) > common:
                continue
            for other in hits:
                if other != index:
                    shared_counts[other] = shared_counts.get(other, 0) + 1
        best, score = None, 0.0
        for other, _ in sorted(shared_counts.items(), key=lambda kv: -kv[1])[:60]:
            o_sentence, o_removable, o_words, o_values, o_neg = rows[other]
            if normalize(o_sentence) == normalize(sentence):
                continue
            if other > index and o_removable and values == o_values:
                continue   # two equal sentences: the later one is the repeat (it is listed from its own side)
            jaccard = _repeat_score((words, values, neg), (o_words, o_values, o_neg))
            if jaccard is not None and jaccard > score:
                best, score = o_sentence, jaccard
        if best is not None:
            found.append((score, index, sentence, best))
    kept = sorted(sorted(found, key=lambda f: -f[0])[:limit], key=lambda f: f[1])
    return [{"id": f"R{k + 1:03d}", "sentence": sentence, "earlier": other}
            for k, (_, _, sentence, other) in enumerate(kept)]


def drop_confirmed_repeats(text: str, candidates: List[dict], ids: List[str],
                           log: Optional[List[dict]] = None) -> Tuple[str, int]:
    """Drop the candidates the quality judge confirmed (by id) as repeats of their earlier sentence."""
    wanted = set(str(i) for i in ids or [])
    return drop_listed_repeats(text, [c for c in candidates or [] if isinstance(c, dict) and c.get("id") in wanted], log)


def complete_audience(text: str) -> str:
    """Add to the **Intended Audience:** field each member of the standard audience it lacks (the golden FSDs list
    them all; the kept draft opening often left out end users or compliance officers)."""
    members = [m.strip() for m in STANDARD_AUDIENCE.split(",")]
    lines = text.split("\n")
    for i, line in enumerate(lines):
        match = re.match(r"^(\s*\*\*Intended Audience:\*\*)[ \t]*(.*)$", line)
        if not match:
            continue
        if match.group(2).strip():   # inline: "a, b and c."
            value = match.group(2).rstrip().rstrip(".")
            missing = [m for m in members if m.lower() not in value.lower()]
            if missing:
                lines[i] = f"{match.group(1)} {value}, " + ", ".join(m[0].lower() + m[1:] for m in missing) + "."
        else:   # a bullet list under the label
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            k = j
            listed = []
            while k < len(lines) and re.match(r"^\s*[-*]\s+", lines[k]):
                listed.append(lines[k].lower())
                k += 1
            if k > j:
                missing = [m for m in members if not any(m.lower() in item for item in listed)]
                lines[k:k] = [f"- {m[0].upper() + m[1:]}" for m in missing]
        break
    return "\n".join(lines)


def clean_for_publish(text: str, listed: List[dict], pairs: List[dict], confirmed: List[str],
                      services: bool = False, log: Optional[List[dict]] = None) -> Tuple[str, int]:
    """The published text without duplicate sections, exact copies and the repeats the judge listed or confirmed;
    returns (text, sentences removed). A microservices FSD is cleaned one service at a time: every service has the
    same section titles and standard sentences, and cleaning the joined text kept one service's sections and dropped
    the rest (78% of the text, C# and Java microservices, Dec 11)."""
    def clean(doc: str) -> Tuple[str, int]:
        doc, count = drop_near_copies(drop_duplicate_sections(complete_audience(doc)), log)
        doc, judged = drop_listed_repeats(doc, listed, log)
        doc, confirmed_count = drop_confirmed_repeats(doc, pairs, confirmed, log)
        return doc, count + judged + confirmed_count
    if not services:
        return clean(text)
    cleaned = [clean(chunk) for _, chunk in service_chunks(text)]
    return "\n".join(c for c, _ in cleaned), sum(n for _, n in cleaned)


PUBLISH_REMOVED_WARN = 0.10   # publish removing more than this share of the words is reported as a warning


def publish_removal_summary(log: List[dict], words_before: int, words_after: int) -> dict:
    """Counts of what publish removed (exact copies and repeats) and kept (repeats the kept sentence does not cover),
    the share of words removed, and a warning when that share is above PUBLISH_REMOVED_WARN."""
    removed = [e for e in log if e.get("removed", True)]
    share = round((words_before - words_after) / words_before, 3) if words_before else 0.0
    warning = (f"publish removed {round(100 * share)}% of the words ({words_before} -> {words_after}): check "
               "publish_removed.json, every removed sentence is listed with the sentence that stays"
               if share > PUBLISH_REMOVED_WARN else "")
    return {"words_before": words_before, "words_after": words_after, "removed_share": share,
            "removed_sentences": len(removed), "exact_copies": sum(e.get("step") == "exact copy" for e in removed),
            "repeats": sum(e.get("step") == "repeat" for e in removed),
            "repeats_kept_not_covered": sum(not e.get("removed", True) for e in log), "warning": warning,
            "examples": removed[:15]}


def publish_document(root: Path, state: dict, output: Path, status: str, version: Optional[int]) -> Path:
    """Write the draft (version None) or a scored version to output, plus the metrics sidecar."""
    draft_path = root / "input" / "Draft_fsd.md"
    source = draft_path if version is None else version_file(root, version)
    data = source.read_bytes()
    draft_bytes = draft_path.read_bytes()
    retention = None
    if version and not state.get("template_draft"):   # a refined version of a real CLI draft
        retention = retention_report(draft_bytes.decode("utf-8", errors="replace"),
                                     data.decode("utf-8", errors="replace"))["ratio"]
    notes: Dict[str, object] = {}
    if version == 0:
        # the CLI draft won: it is already the CLI's rendering; carry its Latest_fsd.json and diagram images
        # (kept in input/ at init) beside it, so its image links still resolve
        sidecar = root / "input" / "Draft_fsd.json"
        if sidecar.is_file():
            write_atomic(output.parent / (output.stem + ".json"), sidecar.read_bytes())
        images = root / "input" / "mermaid_diagram_images"
        if images.is_dir() and (output.parent / "mermaid_diagram_images").resolve() != images.resolve():
            shutil.copytree(images, output.parent / "mermaid_diagram_images", dirs_exist_ok=True)
    elif version is not None:
        # a refined version is published in the CLI's form: rendered with its template, with Latest_fsd.json beside it
        text = data.decode("utf-8", errors="replace")
        system = str(state.get("system_title") or state.get("project_id") or "")
        if "--" in system:   # a service sub-run: the service's name from its H1
            h1 = re.search(r"(?m)^#\s+[^\n]*—\s*(.+)$", text)
            system = h1.group(1).strip() if h1 else system.split("--", 1)[1]
        listed: List[dict] = []
        for name in ("quality.json", "quality_repeats.json"):   # the paraphrases the quality judge found
            found = _json_obj(eval_dir(root, version) / name).get("repeats")
            if isinstance(found, list):
                listed += [r for r in found if isinstance(r, dict)]
        # the candidate pairs the judge confirmed by id
        pairs = _json_obj(eval_dir(root, version) / "repeat_candidates.json").get("pairs") or []
        confirmed = _json_obj(eval_dir(root, version) / "quality_repeats.json").get("repeat_ids") or []
        if not (isinstance(pairs, list) and isinstance(confirmed, list)):
            pairs, confirmed = [], []
        removal_log: List[dict] = []
        words_before = word_count(text)
        text, near_copies = clean_for_publish(text, listed, pairs, confirmed, services=state.get("mode") == "services",
                                              log=removal_log)
        removal = publish_removal_summary(removal_log, words_before, word_count(text))
        write_json(eval_dir(root, version) / "publish_removed.json", {"version": version, **removal, "entries": removal_log})
        if state.get("mode") == "services":
            text, notes = publish_services_document(root, state, output, text)
        else:
            text, notes = write_template_outputs(output, text, system)
        notes["near_copies_removed"] = near_copies
        notes.update({f"publish_{k}": v for k, v in removal.items() if k != "examples"})
        if removal["warning"]:
            print(f"warning: {removal['warning']}", file=sys.stderr)
        data = text.encode("utf-8")
    write_atomic(output, data)
    if version:
        notes["docx"] = write_docx(output)
    metrics = {
        "refine_status": status,
        "refine_agent": AGENT_NAME,
        "refined_version": version,
        "overall_score": overall_of(state, version) if version is not None else None,
        "draft_score": overall_of(state, 0) if "0" in (state.get("versions") or {}) else None,
        "threshold": state["threshold"],
        **notes,
        # which files QA should compare: the draft given at init and the Latest_fsd.md written above
        "v0_retention": retention,
        "draft_sha256": hashlib.sha256(draft_bytes).hexdigest(),
        "output_sha256": sha256_file(output),
        "project_id": state.get("project_id"),
        "source_languages": (state.get("evidence") or {}).get("languages"),
        "size_profile": (state.get("v3") or {}).get("size_profile"),
        "evidence_capped": list((state.get("evidence") or {}).get("capped") or []),
    }
    metrics.update(kpi_counts(root, version, data.decode("utf-8", errors="replace")))
    metrics.update(ledger_metrics(published_ledger(root, state, version)))
    metrics_path = output.parent / "Latest_fsd_metrics.json"
    write_json(metrics_path, metrics)
    return metrics_path


# ---------------------------------------------------------------- the CLI's FSD template
#
# The CLI (legacyleap-ai) writes an FSD as section JSON (`Latest_fsd.json`: one {content, diagram, diagram_type} per
# template slot), renders the Mermaid diagrams to images under mermaid_diagram_images/, and fills
# functional_specification_template.md.j2 with Jinja to get Latest_fsd.md. The refinement writes and scores plain
# markdown in the same headings; at publish time it is cut back into those slots, saved as Latest_fsd.json in the CLI's
# shape, and rendered with the same template (copied beside this script), so a refined FSD has the CLI's structure and
# files. Diagrams become images only when a renderer is available (`mmdc` on PATH, or MERMAID_URL set, the CLI's own
# setting); otherwise they stay inline Mermaid in their section. Nothing is ever dropped: a render that loses text
# publishes the markdown unchanged and says so in the metrics.

FSD_TEMPLATE_FILE = Path(__file__).resolve().parent / "functional_specification_template.md.j2"
COMPANY_NAME = "LegacyLeap AI"
# (H2 group, slot key, accepted H3 titles, image alt text or None when the template has no diagram for the slot)
TEMPLATE_SLOTS = (
    ("business_overview", "what_this_system_does", ("what this system does", "what this service does", "what this application does"), "System Overview Diagram"),
    ("business_overview", "who_uses_it", ("who uses it",), "User Roles Diagram"),
    ("business_overview", "business_value", ("business value",), None),
    ("functional_capabilities", "core_business_functions", ("core business functions",), "Core Business Functions Diagram"),
    ("functional_capabilities", "feature_specifications", ("feature specifications",), "Feature Dependencies Diagram"),
    ("user_journeys", "primary_user_journeys", ("primary user journeys", "user journeys"), "User Journey Flowchart"),
    ("user_journeys", "user_actions_and_outcomes", ("user actions and outcomes",), None),
    ("business_rules_and_processes", "business_logic", ("business logic",), None),
    ("business_rules_and_processes", "validation_rules", ("validation rules",), None),
    ("business_rules_and_processes", "decision_points", ("decision points",), "Decision Points Diagram"),
    ("data_and_information", "business_data_types", ("business data types",), None),
    ("data_and_information", "information_flow", ("information flow",), "Information Flow Diagram"),
    ("business_interfaces", "user_interactions", ("user interactions",), None),
    ("business_interfaces", "external_business_connections", ("external business connections",), "External Systems Integration Diagram"),
)
TEMPLATE_GROUPS = {
    "business overview": "business_overview", "functional capabilities": "functional_capabilities",
    "user journeys": "user_journeys", "user workflows": "user_journeys",
    "business rules and processes": "business_rules_and_processes", "data and information": "data_and_information",
    "business interfaces": "business_interfaces", "glossary": "glossary",
}
MERMAID_TYPE_WORDS = {"flowchart": "flowchart", "graph": "flowchart", "sequencediagram": "sequence", "statediagram": "state",
                      "statediagram-v2": "state", "erdiagram": "er", "classdiagram": "class", "journey": "journey",
                      "gantt": "gantt", "pie": "pie", "mindmap": "mindmap"}


def _title_key(line: str) -> str:
    title = re.sub(r"^#+\s*", "", line).strip().strip("*").strip()
    title = re.sub(r"^(?:\d+(?:\.\d+)*[.)]?|[ivx]+[.)]|[a-z][.)])\s+", "", title, flags=re.I).replace("&", "and")
    return re.sub(r"\s+", " ", title).strip().lower()


def _known(name: str, options) -> Optional[str]:
    """The option a heading names: exact, or the heading starts with it ("Glossary of Terms", "Core Business
    Functions — Booking")."""
    for option in sorted(options, key=len, reverse=True):
        if name == option or name.startswith(option + " ") or re.match(re.escape(option) + r"\s*[—–:(-]", name):
            return option
    return None


def _trim_block(lines: List[str]) -> str:
    """Section text without the blank lines and `---` rules at its ends (the template prints its own rules)."""
    while lines and (not lines[0].strip() or re.fullmatch(r"\s*[-*_]{3,}\s*", lines[0])):
        lines = lines[1:]
    while lines and (not lines[-1].strip() or re.fullmatch(r"\s*[-*_]{3,}\s*", lines[-1])):
        lines = lines[:-1]
    return "\n".join(lines)


def split_fsd(text: str) -> dict:
    """Cut a refined FSD (markdown in the template's headings) into the template's slots.
    Returns {title, overview_heading, summary, slots: {(group, key): text}, glossary, extra: [(title, text)]}.
    Text under an H2 before its first H3 goes to that group's first slot; an unknown H3 stays as an H4 inside the slot
    before it; an H2 the template has no slot for goes to `extra` with its H3s kept."""
    by_title = {}
    for group, key, titles, _ in TEMPLATE_SLOTS:
        for t in titles:
            by_title[(group, t)] = key
    out = {"title": "", "overview_heading": "", "summary": [], "slots": {}, "glossary": [], "extra": []}
    target: List[str] = out["summary"]
    group: Optional[str] = None
    in_fence = False
    for line in text.split("\n"):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            target.append(line)
            continue
        level = 0
        if not in_fence:
            m = re.match(r"^(#{1,3})\s+\S", line)
            level = len(m.group(1)) if m else 0
        if level == 1 and not out["title"] and group is None and not any(x.strip() for x in out["summary"]):
            out["title"] = re.sub(r"^#\s+", "", line).strip()
            continue
        if level == 2 or (level == 1 and out["title"]):
            name = _title_key(line)
            group = TEMPLATE_GROUPS.get(_known(name, TEMPLATE_GROUPS) or "")
            if group == "glossary":
                target = out["glossary"]
            elif group:
                target = out["slots"].setdefault(("_intro", group), [])
            else:
                body: List[str] = []
                out["extra"].append((re.sub(r"^#+\s*", "", line).strip(), body))
                target = body
                group = "_extra"
            continue
        if level == 3 and group not in (None, "_extra", "glossary"):
            options = [t for (g, t) in by_title if g == group]
            key = by_title.get((group, _known(_title_key(line), options) or ""))
            if key:
                if group == "business_overview" and key == "what_this_system_does":
                    out["overview_heading"] = re.sub(r"^#+\s*", "", line).strip()
                body = out["slots"].setdefault((group, key), [])
                pending = out["slots"].pop(("_intro", group), None)
                if pending and any(x.strip() for x in pending):
                    body.extend(pending + [""])
                target = body
                continue
            target.append("#" + line)   # an H3 the template does not know stays inside the slot before it, as an H4
            continue
        if level == 3 and group == "_extra":
            target.append(line)
            continue
        target.append(line)
    # an H2 whose H3s are all unknown (or that has none): its text has no slot of its own, keep it as an extra section
    for (g, key), body in list(out["slots"].items()):
        if g == "_intro":
            del out["slots"][(g, key)]
            if any(x.strip() for x in body):
                title = next((n for n, v in TEMPLATE_GROUPS.items() if v == key), key).title()
                out["extra"].append((title, body))
    out["summary"] = _trim_block(out["summary"])
    out["glossary"] = _trim_block(out["glossary"])
    out["slots"] = {k: _trim_block(v) for k, v in out["slots"].items()}
    out["extra"] = [(t, _trim_block(b)) for t, b in out["extra"]]
    return out


def mermaid_kind(code: str) -> str:
    first = next((l.strip() for l in code.split("\n") if l.strip() and not l.strip().startswith("%%")), "")
    word = first.split()[0].lower() if first else ""
    return MERMAID_TYPE_WORDS.get(word, word or "flowchart")


def render_mermaid_image(code: str, png: Path) -> bool:
    """Render one diagram to a PNG with the local Mermaid CLI, or the MERMAID_URL service when it is set (the
    CLI's setting); never by default to an outside service. False when neither is available or rendering fails."""
    png.parent.mkdir(parents=True, exist_ok=True)
    mmd = png.with_suffix(".mmd")
    mmd.write_text(code, encoding="utf-8")
    mmdc = shutil.which("mmdc")
    if mmdc:
        try:
            subprocess.run([mmdc, "-i", str(mmd), "-o", str(png), "-b", "white", "-q"], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
            return png.is_file() and png.stat().st_size > 0
        except (OSError, subprocess.SubprocessError):
            return False
    url = os.environ.get("MERMAID_URL", "").strip().rstrip("/")
    if url:
        import base64
        import urllib.request
        try:
            encoded = base64.urlsafe_b64encode(code.encode("utf-8")).decode("ascii")
            with urllib.request.urlopen(f"{url}/img/{encoded}?type=png&bgColor=white", timeout=60) as response:
                data = response.read()
            if data[:8] == b"\x89PNG\r\n\x1a\n":
                png.write_bytes(data)
                return True
        except Exception:
            return False
    return False


def place_diagrams(body: str, alt: Optional[str], images: Optional[Path], counter: List[int], prefix: str) -> Tuple[str, str, str]:
    """Turn the section's Mermaid blocks into images when they can be rendered. The first one fills the slot's diagram
    (the template prints it after the text, as the CLI does); the others become images in place. A block that cannot
    be rendered stays inline. Returns (content, diagram path, diagram type)."""
    lines = body.split("\n")
    out: List[str] = []
    diagram, kind = "", ""
    i = 0
    while i < len(lines):
        if images is not None and MERMAID_OPEN_RE.match(lines[i]):
            j = i + 1
            while j < len(lines) and not FENCE_RE.match(lines[j]):
                j += 1
            code = "\n".join(lines[i + 1:j]).strip()
            counter[0] += 1
            name = f"refined_{prefix}diagram_{counter[0]}.png"   # never a CLI image name (diagram_<n>_diagram.png)
            if code and render_mermaid_image(code, images / name):
                rel = f"./{images.name}/{name}"
                if alt and not diagram:
                    diagram, kind = rel, mermaid_kind(code)
                else:
                    out.append(f"![{alt or 'Diagram'}]({rel}){{width=100%}}")
                i = j + 1
                continue
            out.extend(lines[i:j + 1])
            i = j + 1
            continue
        out.append(lines[i])
        i += 1
    return _trim_block(out), diagram, kind


def fsd_document(parts: dict, images: Optional[Path], prefix: str = "") -> dict:
    """The CLI's Latest_fsd.json shape for one FSD."""
    doc: Dict[str, object] = {"document_summary": {"content": parts["summary"]}}
    for group, _, _, _ in TEMPLATE_SLOTS:
        doc.setdefault(group, {})   # every group present, as in the CLI's JSON: the template reads group.slot
    counter = [0]
    for group, key, _, alt in TEMPLATE_SLOTS:
        body = parts["slots"].get((group, key))
        if body is None:
            continue
        content, diagram, kind = place_diagrams(body, alt, images, counter, prefix)
        slot: Dict[str, str] = {"content": content}
        if diagram:
            slot.update(diagram=diagram, diagram_type=kind)
        doc.setdefault(group, {})[key] = slot
    if parts["glossary"]:
        doc["glossary"] = {"content": place_diagrams(parts["glossary"], None, images, counter, prefix)[0]}
    if parts["extra"]:
        doc["additional_sections"] = [{"title": t, "content": place_diagrams(b, None, images, counter, prefix)[0]}
                                      for t, b in parts["extra"]]
    return doc


def _prose_words(text: str) -> "collections.Counter":
    """The words a reader sees, for the no-loss check: headings, rules, fences and image lines are template business."""
    import collections
    words: "collections.Counter" = collections.Counter()
    in_mermaid = False
    for line in text.split("\n"):
        s = line.strip()
        if MERMAID_OPEN_RE.match(line):
            in_mermaid = True
            continue
        if in_mermaid:   # a diagram's labels go with the diagram, inline or as its image
            in_mermaid = not FENCE_RE.match(line)
            continue
        if not s or s.startswith("#") or s.startswith("```") or s.startswith("![") or re.fullmatch(r"[-*_]{3,}", s):
            continue
        words.update(w.lower() for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9'’.-]*", s))
    return words


KNOWN_HEADINGS = set(TEMPLATE_GROUPS) | {t for _, _, titles, _ in TEMPLATE_SLOTS for t in titles}


def squeeze_blank_lines(text: str) -> str:
    """At most one blank line between blocks, outside code fences only (a diagram keeps its own spacing)."""
    out: List[str] = []
    in_fence = False
    for line in text.split("\n"):
        if FENCE_RE.match(line):
            in_fence = not in_fence
        if not in_fence and not line.strip() and out and not out[-1].strip():
            continue
        out.append(line)
    return "\n".join(out).strip() + "\n"


def headings_in_order(source: str, rendered: str) -> bool:
    """Every `##`/`###` heading of the source appears in the rendered text in the same order (an unknown `###` is
    rendered as `####`): the template may add empty sections, never move one."""
    def heads(text: str, levels: str) -> List[str]:
        out, in_fence = [], False
        for line in text.split("\n"):
            if FENCE_RE.match(line):
                in_fence = not in_fence
            m = None if in_fence else re.match(r"^(#{%s})\s+(.*\S)" % levels, line)
            if m:
                title = _title_key(m.group(2))
                out.append(_known(title, KNOWN_HEADINGS) or title)
        return out
    want, have = heads(source, "2,3"), heads(rendered, "2,4")
    i = 0
    for title in want:
        while i < len(have) and have[i] != title:
            i += 1
        if i == len(have):
            return False
        i += 1
    return True


def render_fsd_with_template(text: str, images: Optional[Path], system_name: str, prefix: str = "") -> Tuple[str, dict, str]:
    """(markdown, json, note): the FSD rendered with the CLI's template, its Latest_fsd.json, and why the markdown
    was published unchanged when it was (empty note when the template rendered it)."""
    parts = split_fsd(text)
    doc = fsd_document(parts, images, prefix)
    data = {"functional_specification_document": doc, "system_name": system_name,
            "generation_date": datetime.now().strftime("%Y-%m-%d"), "company_name": COMPANY_NAME,
            "title": parts["title"]}
    try:
        import jinja2
    except ImportError:
        return text, data, "template not applied: python jinja2 is not installed"
    if not FSD_TEMPLATE_FILE.is_file():
        return text, data, f"template not applied: {FSD_TEMPLATE_FILE.name} is missing"
    try:
        env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(FSD_TEMPLATE_FILE.parent)), autoescape=False)
        rendered = env.get_template(FSD_TEMPLATE_FILE.name).render(overview_heading=parts["overview_heading"], **data)
    except Exception as exc:  # a template error must never cost the refined document
        return text, data, f"template not applied: {type(exc).__name__}: {str(exc)[:200]}"
    rendered = squeeze_blank_lines(rendered)
    if sum(1 for line in text.split("\n") if FENCE_RE.match(line)) % 2:
        return text, data, "template not applied: the document has an unclosed code fence"
    if not headings_in_order(text, rendered):
        return text, data, "template not applied: a section would move out of its place"
    lost = _prose_words(text) - _prose_words(rendered)
    if sum(lost.values()) > 0:
        sample = ", ".join(sorted(lost)[:8])
        return text, data, f"template not applied: rendering would drop {sum(lost.values())} word(s) ({sample})"
    return tidy_rendered(rendered), data, ""


HTML_COMMENT_LINE_RE = re.compile(r"^\s*<!--.*?-->\s*$")


def tidy_rendered(text: str) -> str:
    """The template's own markers out of a refined rendering: HTML comment lines outside code fences (the template's
    "<!-- Legacy Mode: ... -->"), and a closing footer printed twice (the version carries the draft's footer and the
    template prints its own) kept once, at the end (AT-Notepad review G7)."""
    lines, out, fence = text.split("\n"), [], False
    for line in lines:
        if FENCE_RE.match(line):
            fence = not fence
        if not fence and HTML_COMMENT_LINE_RE.match(line):
            continue
        out.append(line)
    tail = [i for i, line in enumerate(out) if line.strip() and not re.fullmatch(r"\s*(?:---+|\*\*\*+|___+)\s*", line)]
    last = out[tail[-1]].strip() if tail else ""
    if not fence and re.fullmatch(r"([*_]).{20,}\1", last):   # an italic closing line, never a fence or a table row
        repeats = [i for i in tail[:-1] if out[i].strip() == last and i >= len(out) - 40]
        for i in reversed(repeats):
            j = i
            while j > 0 and not out[j - 1].strip():
                j -= 1
            if j > 0 and re.fullmatch(r"\s*(?:---+|\*\*\*+|___+)\s*", out[j - 1]):
                j -= 1
            del out[j:i + 1]
    return squeeze_blank_lines("\n".join(out))


def clear_refined_images(images: Path) -> None:
    """Remove the images an earlier publish of this refinement left (only its own `refined_*` files: the folder may
    also hold the CLI's diagrams when the output is the draft's own folder)."""
    if images.is_dir():
        for old in list(images.glob("refined_*.png")) + list(images.glob("refined_*.mmd")):
            old.unlink(missing_ok=True)


def write_template_outputs(output: Path, text: str, system_name: str) -> Tuple[str, dict]:
    """Render one FSD for publishing at `output`: returns the markdown to publish and the metrics notes; writes
    Latest_fsd.json (and the diagram images, and Latest_fsd.docx when pandoc is installed) beside it."""
    images = output.parent / "mermaid_diagram_images"
    clear_refined_images(images)
    renderer = shutil.which("mmdc") or os.environ.get("MERMAID_URL", "").strip()
    rendered, data, note = render_fsd_with_template(text, images if renderer else None, system_name)
    write_json(output.parent / (output.stem + ".json"), data)
    notes = {"template": FSD_TEMPLATE_FILE.name if not note else None, "template_note": note or None,
             "diagram_images": len(list(images.glob("refined_*.png"))) if images.is_dir() else 0}
    return rendered, notes


def write_docx(output: Path) -> Optional[str]:
    """Latest_fsd.docx beside the markdown, as the CLI does, when pandoc is installed."""
    pandoc = shutil.which("pandoc")
    if not pandoc:
        return None
    docx = output.with_suffix(".docx")
    try:
        subprocess.run([pandoc, str(output), "-f", "markdown", "-o", str(docx), f"--resource-path={output.parent}"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300, cwd=str(output.parent))
        return docx.name
    except (OSError, subprocess.SubprocessError):
        return None


def service_chunks(text: str) -> List[Tuple[str, str]]:
    """A joined microservices FSD cut into (H1 line, that service's FSD) pieces; the lead-in before the first service
    is returned with an empty H1."""
    chunks: List[Tuple[str, List[str]]] = [("", [])]
    in_fence = False
    for line in text.split("\n"):
        if FENCE_RE.match(line):
            in_fence = not in_fence
        if not in_fence and line.startswith("# Business Functional Specification — "):
            chunks.append((line, [line]))
            continue
        chunks[-1][1].append(line)
    return [(h, "\n".join(b)) for h, b in chunks]


def publish_services_document(root: Path, state: dict, output: Path, text: str) -> Tuple[str, dict]:
    """The joined microservices FSD: every service's FSD rendered with the template under its own H1 (the golden's
    layout), and one Latest_fsd.json holding each service's document."""
    images = output.parent / "mermaid_diagram_images"
    clear_refined_images(images)
    renderer = shutil.which("mmdc") or os.environ.get("MERMAID_URL", "").strip()
    pieces, services, problems = [], [], []
    for k, (h1, chunk) in enumerate(service_chunks(text)):
        if not h1:
            pieces.append(_trim_block(chunk.split("\n")))
            continue
        name = h1.split("—", 1)[1].strip()
        slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
        rendered, data, note = render_fsd_with_template(chunk, images if renderer else None, name, prefix=f"{slug}_")
        if note:
            problems.append(f"{name}: {note}")
        pieces.append(rendered.strip())
        services.append({"service": name, **data})
    write_json(output.parent / (output.stem + ".json"),
               {"system_name": state.get("system_title", ""), "generation_date": datetime.now().strftime("%Y-%m-%d"),
                "company_name": COMPANY_NAME, "services": services})
    notes = {"template": FSD_TEMPLATE_FILE.name if not problems else None,
             "template_note": "; ".join(problems) or None,
             "diagram_images": len(list(images.glob("refined_*.png"))) if images.is_dir() else 0}
    return "\n\n---\n\n".join(p for p in pieces if p) + "\n", notes


# ---------------------------------------------------------------- commands


# ---------------------------------------------------------------- source and MCM
#
# Like the Java refinement, the agents read the legacy code from disk and the scan's
# MCM when the flow copied them in. MCP stays the fallback for whatever is missing.

SOURCE_LINK = "source"
INVENTORY_FILE = "inventory.json"   # roles, background jobs and menus read from the code (fsd_inventory.py)
SOURCE_SKIP_DIRS = {
    ".git", ".svn", ".idea", ".vscode", "vendor", "node_modules", "bower_components", "tests", "test",
    "__tests__", "storage", "cache", "tmp", "target", "build", "dist", "out", "bin", "obj", "packages", ".gradle",
    ".venv", "venv", "__pycache__", "site-packages", "coverage",
}
# Test projects are not the application. Besides the plain names above, .NET and Java solutions keep tests in sibling
# projects (HotelReservation.Tests, MyApp.UnitTests, HotelReservationTests), which an exact-name match misses. But a
# test word in a name is also a domain word (LabTests, OnlineTest, BloodTest.cs, a JPA `specs` package), so only the
# unmistakable forms count by name alone; the rest need a sibling application folder or a test-framework marker.
TEST_DIR_NAMES = {"test", "tests", "__tests__"}
TEST_DIR_SEGMENTS = {"tests", "unittest", "unittests", "integrationtest", "integrationtests"}  # Hotel.Tests, my-app-tests
TEST_DIR_KIND_RE = re.compile(r"(?i)^(?:unit|integration|e2e|end-?to-?end|acceptance|functional|smoke|load|perf"
                              r"|performance|api|ui|system|regression|contract)[._-]?tests?$")  # e2e-test, api_test
TEST_DIR_SINGULAR_RE = re.compile(r"(?i)^(.+?)[._-]test$")      # Hotel.Test, lab-test: needs a sibling or a marker
TEST_DIR_CAMEL_RE = re.compile(r"^(.*[a-z0-9])Tests?$")         # HotelReservationTests, LabTests: the same
RSPEC_FILE_RE = re.compile(r"(?i)_spec\.rb$|\.spec\.\w+$")
# FooTests.cs, FooTest.java, Foo_Tests.vb, FooSpec.kt: Test/Spec after a lowercase letter, a digit or a separator,
# so Latest.cs, Contest.java and Attest.vb are never candidates. A candidate is a test only inside a test folder or
# with a test-framework marker in its first bytes (LabTest.java may be an entity).
TEST_FILE_CAMEL_RE = re.compile(r"(?:[a-z0-9](?:Tests?|Specs?)|[._-](?i:tests?|specs?))"
                                r"\.(?:cs|vb|fs|java|kt|scala|groovy|php|swift)$")
TEST_FILE_SCRIPT_RE = re.compile(r"(?i)^test_[^/]*\.py$|_test\.py$|_test\.go$|\.(?:test|spec|cy)\.(?:[cm]?js|jsx|ts|tsx)$")
TEST_FILE_MARKER_RE = re.compile(
    r"\[\s*(?:Fact|Theory|Test|TestMethod|TestClass|TestFixture|TestCase)\b[^\]\n]*\]"
    r"|<\s*(?:Fact|Theory|Test|TestMethod|TestClass|TestFixture)\b[^>\n]*>"
    r"|@(?:Test|ParameterizedTest|RunWith|ExtendWith)\b|\bimport\s+(?:static\s+)?org\.(?:junit|testng)\b"
    r"|\b(?:using|Imports)\s+(?:Xunit|NUnit|Microsoft\.VisualStudio\.TestTools)\b"
    r"|\bextends\s+(?:\\?PHPUnit\\Framework\\)?\w*TestCase\b|\bextends\s+Specification\b|\bimport\s+spock\."
    r"|\bio\.kotest\.|\borg\.scalatest\b|\bimport\s+XCTest\b"
    r"|(?:^|\n)\s*(?:import|from)\s+(?:pytest|unittest)\b"
    r"|\bfrom\s+['\"](?:@jest/globals|vitest|@playwright/test|cypress)['\"]|\bcy\.visit\(")
TEST_PROJECT_MARKER_RE = re.compile(r"(?i)\b(?:xunit|nunit|mstest)|Microsoft\.NET\.Test\.Sdk|<IsTestProject>\s*true")
TEST_PROJECT_SUFFIXES = (".csproj", ".vbproj", ".fsproj")
TEST_MARKER_BYTES = 8 * 1024
TEST_MARKER_FILES = 200      # code files a folder's marker scan reads at most
# Files that show a screen, form, page or console menu: what the collector reads before deciding there are no screens.
UI_MARKER_SUFFIXES = (
    (".designer.cs", "winforms_designer"), (".designer.vb", "winforms_designer"), (".dfm", "dfm"),
    (".aspx", "aspx"), (".cshtml", "cshtml"), (".vbhtml", "vbhtml"), (".razor", "razor"), (".jsp", "jsp"),
    (".xaml", "xaml"), (".html", "html"), (".php", "php"),
)
CONSOLE_UI_SUFFIXES = (".cs", ".vb", ".fs")
CONSOLE_UI_RE = re.compile(r"Console\.Read(?:Line|Key)\b")
UI_MARKER_MAX_BYTES = 400_000
MARKUP_CHECKED_SUFFIXES = (".html", ".php")
PAGE_MARKUP_RE = re.compile(r"(?i)<(?:form|input|select|textarea|button|table)\b")
TEST_DIRS_LISTED = 10


def _test_dir_by_name(name: str) -> Optional[bool]:
    """What a folder's name alone says: True for test/tests/__tests__ and a dotted/underscored/dashed name ending in a
    plural test word (HotelReservation.Tests, my-app-tests, App_UnitTests); None when the name only suggests tests
    (HotelReservationTests, LabTests, Hotel.Test, lab-test, spec) and the folder must show it; False otherwise
    (Latest, Contest, Attestation, Protests, specs, web_specs)."""
    if (name.lower() in TEST_DIR_NAMES or re.split(r"[._-]", name)[-1].lower() in TEST_DIR_SEGMENTS
            or TEST_DIR_KIND_RE.match(name)):
        return True
    if name == "spec" or TEST_DIR_SINGULAR_RE.match(name) or TEST_DIR_CAMEL_RE.match(name):
        return None
    return False


def _head(path: Path) -> str:
    """The first TEST_MARKER_BYTES of a file as text ('' when unreadable)."""
    try:
        with open(path, "rb") as fh:
            return fh.read(TEST_MARKER_BYTES).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _walk_for_markers(folder: Path) -> Iterator[Path]:
    """The files of a folder, skipping build output and any subfolder whose name suggests tests (a test project inside
    an application folder must not make the application a test)."""
    hard_skip = SOURCE_SKIP_DIRS - TEST_DIR_NAMES
    for current, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d.lower() not in hard_skip and not d.startswith(".")
                         and _test_dir_by_name(d) is False)
        for name in sorted(files):
            yield Path(current) / name


def _holds_test_markers(folder: Path) -> bool:
    """A test project: a .csproj/.vbproj/.fsproj at its top referencing xunit, NUnit or MSTest, or a code file whose
    first bytes carry a test-framework marker ([Fact], [Test], [TestMethod], @Test, a JUnit import, ...)."""
    try:
        tops = sorted(p for p in folder.iterdir() if p.suffix.lower() in TEST_PROJECT_SUFFIXES and p.is_file())
    except OSError:
        return False
    if any(TEST_PROJECT_MARKER_RE.search(_head(p)) for p in tops):
        return True
    read = 0
    for path in _walk_for_markers(folder):
        if TEST_FILE_SCRIPT_RE.search(path.name):   # test_x.py, x_test.go, x.spec.ts, x.cy.js: tests by convention
            return True
        if path.suffix.lower() not in LANGUAGE_BY_EXTENSION:
            continue
        if TEST_FILE_MARKER_RE.search(_head(path)):
            return True
        read += 1
        if read >= TEST_MARKER_FILES:
            break
    return False


def is_test_dir(path: Path) -> bool:
    """A folder of tests. By name alone: test, tests, __tests__, HotelReservation.Tests, my-app-tests, App.UnitTests.
    A CamelCase *Test/*Tests folder or a singular Hotel.Test/lab-test is one only beside a folder named by its stem
    (HotelReservationTests next to HotelReservation) or when it holds a test-framework marker, so LabTests/ and
    OnlineTest/ applications stay applications. `spec` is one only when it holds RSpec or *.spec.* files; `specs`
    and *-spec folders (JPA Specification packages) never are."""
    verdict = _test_dir_by_name(path.name)
    if verdict is not None:
        return verdict
    if path.name == "spec":
        return any(RSPEC_FILE_RE.search(p.name) for p in _walk_for_markers(path))
    match = TEST_DIR_SINGULAR_RE.match(path.name) or TEST_DIR_CAMEL_RE.match(path.name)
    stem = match.group(1).lower() if match else ""
    try:
        sibling = bool(stem) and any(p.name.lower() == stem and p.is_dir() for p in path.parent.iterdir())
    except OSError:
        sibling = False
    return sibling or _holds_test_markers(path)


def is_test_file(path: Path, root: Optional[Path] = None) -> bool:
    """A test source file. Always: test_foo.py, foo_test.py, foo_test.go, foo.test.ts, foo.spec.js (and .tsx/.jsx).
    A FooTests.cs, FooTest.java, Foo_Tests.vb or FooSpec.kt only with a test-framework marker in its first 8 KB, or
    inside a test folder: its folders below `root` are checked (all of them by name alone when no root is given, and
    its own folder fully). LabTest.java, BloodTest.cs and TestimonialController.cs are application code."""
    name = path.name
    if TEST_FILE_SCRIPT_RE.search(name):
        return True
    if not TEST_FILE_CAMEL_RE.search(name):
        return False
    if TEST_FILE_MARKER_RE.search(_head(path)):
        return True
    if root is None:
        return is_test_dir(path.parent) or any(_test_dir_by_name(p.name) is True for p in list(path.parents)[1:])
    for parent in path.parents:
        if parent == root or len(parent.parts) <= len(root.parts):
            return False
        if is_test_dir(parent):
            return True
    return False


def under_test_dir(base: Path, rel_dirs: Tuple[str, ...], memo: Dict[Path, bool]) -> bool:
    """Whether any of the folders `rel_dirs` (relative to base, outermost first) is a test folder; memo caches verdicts
    across the files of one walk."""
    here = base
    for part in rel_dirs:
        here = here / part
        if here not in memo:
            memo[here] = is_test_dir(here)
        if memo[here]:
            return True
    return False


def ui_marker(path: Path) -> Optional[str]:
    """The kind of UI a file shows (dfm, winforms_designer, aspx, ..., console), or None. A .php or .html file counts
    only when it holds form or page markup: a PHP REST API or a service's static index page has no screens."""
    lower = path.name.lower()
    for suffix, kind in UI_MARKER_SUFFIXES:
        if lower.endswith(suffix):
            if suffix in MARKUP_CHECKED_SUFFIXES:
                try:
                    if path.stat().st_size >= UI_MARKER_MAX_BYTES or not PAGE_MARKUP_RE.search(
                            path.read_text(encoding="utf-8", errors="replace")):
                        return None
                except OSError:
                    return None
            return kind
    if lower.endswith(CONSOLE_UI_SUFFIXES):
        try:
            if path.stat().st_size < UI_MARKER_MAX_BYTES and CONSOLE_UI_RE.search(
                    path.read_text(encoding="utf-8", errors="replace")):
                return "console"
        except OSError:
            return None
    return None
SAMPLE_FILES = 25
MCM_MAX_BYTES = 512 * 1024 * 1024
MCM_DIGEST_PARTS = 400
MCM_DIGEST_CALLS = 120
INTENT_CHARS = 280

# Extension -> language. Unknown extensions are counted but not attributed.
LANGUAGE_BY_EXTENSION = {
    ".php": "PHP", ".phtml": "PHP", ".inc": "PHP",
    ".java": "Java", ".jsp": "Java", ".jspx": "Java", ".kt": "Kotlin", ".kts": "Kotlin", ".scala": "Scala",
    ".groovy": "Groovy", ".py": "Python", ".rb": "Ruby", ".erb": "Ruby", ".go": "Go", ".rs": "Rust",
    ".cs": "C#", ".cshtml": "C#", ".razor": "C#", ".aspx": "C#", ".ascx": "C#", ".asmx": "C#", ".vb": "VB.NET",
    ".vbhtml": "VB.NET", ".fs": "F#",
    ".c": "C", ".h": "C", ".cc": "C++", ".cpp": "C++", ".hpp": "C++", ".m": "Objective-C", ".swift": "Swift",
    ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
    ".vue": "JavaScript", ".dart": "Dart", ".pl": "Perl", ".pm": "Perl",
    ".cbl": "COBOL", ".cob": "COBOL", ".cpy": "COBOL", ".jcl": "JCL", ".pli": "PL/I", ".rpg": "RPG", ".rpgle": "RPG",
    ".pas": "Delphi", ".dpr": "Delphi", ".dfm": "Delphi", ".frm": "Visual Basic", ".bas": "Visual Basic",
    ".cls": "Visual Basic", ".abap": "ABAP", ".sql": "SQL", ".prc": "SQL", ".pkb": "PL/SQL", ".pks": "PL/SQL",
}
# Files that name a build system or framework, whatever the language.
MANIFESTS = (
    "composer.json", "artisan", "wp-config.php", "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle",
    "web.xml", "struts.xml", "package.json", "angular.json", "next.config.js", "requirements.txt", "pyproject.toml",
    "setup.py", "manage.py", "Pipfile", "Gemfile", "config.ru", "go.mod", "Cargo.toml", "global.asax", "Web.config",
    "web.config", "packages.config", "App.config", "Makefile", "CMakeLists.txt",
)
MANIFEST_SUFFIXES = (".csproj", ".vbproj", ".sln", ".dproj", ".cbproj", ".vbp")
DEPENDENCY_LIMIT = 60


def manifest_dependencies(path: Path) -> List[str]:
    """Best-effort dependency names from a build manifest; never raises."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")[:400_000]
    except OSError:
        return []
    name = path.name.lower()
    found: List[str] = []
    try:
        if name == "composer.json":
            data = json.loads(text)
            found = list((data.get("require") or {}).keys())
        elif name == "package.json":
            data = json.loads(text)
            found = list((data.get("dependencies") or {}).keys()) + list((data.get("devDependencies") or {}).keys())[:10]
        elif name == "pom.xml":
            found = re.findall(r"<artifactId>\s*([^<\s]+)\s*</artifactId>", text)
        elif name.startswith("build.gradle"):
            found = re.findall(r"""['"]([\w.-]+:[\w.-]+)(?::[^'"]*)?['"]""", text)
        elif name == "requirements.txt":
            found = [re.split(r"[<>=~!\[; ]", line.strip(), 1)[0] for line in text.splitlines() if line.strip() and not line.startswith(("#", "-"))]
        elif name == "pyproject.toml":
            found = re.findall(r"""^\s*["']?([A-Za-z0-9_.-]+)\s*[<>=~"']""", text, re.M)
        elif name == "go.mod":
            found = re.findall(r"^\s*(?:require\s+)?([\w.-]+/[\w./-]+)\s+v", text, re.M)
        elif name == "gemfile":
            found = re.findall(r"""^\s*gem\s+['"]([^'"]+)""", text, re.M)
        elif name.endswith((".csproj", ".vbproj")) or name == "packages.config":
            found = re.findall(r"""(?:PackageReference|package)\s+(?:Include|id)\s*=\s*["']([^"']+)""", text, re.I)
    except (ValueError, AttributeError, TypeError):
        return []
    return [item for item in dict.fromkeys(str(x) for x in found if x)][:DEPENDENCY_LIMIT]


CODE_LINES_MAX_BYTES = 1024 * 1024


def source_profile(src: Path) -> dict:
    """What the tree holds, without reading code: languages, layout, manifests and dependencies."""
    by_extension: Dict[str, int] = {}
    by_language: Dict[str, int] = {}
    code_files: Dict[str, List[str]] = {}
    top_dirs: Dict[str, int] = {}
    manifests: List[str] = []
    ui_markers: Dict[str, int] = {}
    test_dirs: List[str] = []
    test_files = 0
    total = 0
    code_lines = 0             # newlines in code files up to CODE_LINES_MAX_BYTES each: the size profile's measure
    in_tests: set = set()      # walked folders that are test folders or inside one
    skipped: List[Path] = []   # files left out as tests

    def count(path: Path) -> None:
        nonlocal total, code_lines
        total += 1
        kind = ui_marker(path)
        if kind:
            ui_markers[kind] = ui_markers.get(kind, 0) + 1
        rel = path.relative_to(src).as_posix()
        name = path.name
        suffix = path.suffix.lower() or name.lower()
        by_extension[suffix] = by_extension.get(suffix, 0) + 1
        if name in MANIFESTS or name.lower().endswith(MANIFEST_SUFFIXES):
            manifests.append(rel)
        language = LANGUAGE_BY_EXTENSION.get(suffix)
        if language:
            by_language[language] = by_language.get(language, 0) + 1
            code_files.setdefault(language, []).append(rel)
            try:   # cheap: bytes, no decoding; generated or minified files over the limit are not the application's size
                if path.stat().st_size <= CODE_LINES_MAX_BYTES:
                    code_lines += path.read_bytes().count(b"\n")
            except OSError:
                pass
            top = rel.split("/", 1)[0] if "/" in rel else "."
            top_dirs[top] = top_dirs.get(top, 0) + 1

    hard_skip = SOURCE_SKIP_DIRS - TEST_DIR_NAMES
    for current, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d.lower() not in hard_skip and not d.startswith("."))
        in_test = current in in_tests
        for d in dirs:
            child = os.path.join(current, d)
            if in_test:
                in_tests.add(child)
            elif is_test_dir(Path(child)):
                in_tests.add(child)
                test_dirs.append(Path(child).relative_to(src).as_posix())
        for name in files:
            path = Path(current) / name
            # test projects and test files are not the application: counted, never sampled (its folders were
            # classified on the way down, so only the file itself is checked)
            if in_test or is_test_file(path, root=Path(current)):
                if LANGUAGE_BY_EXTENSION.get(path.suffix.lower()):
                    test_files += 1
                skipped.append(path)
                continue
            count(path)
    test_skip: Dict[str, str] = {}
    if not by_language and test_files:
        # the classifier must never empty the source: with nothing else left, the "tests" are the code
        for path in skipped:
            count(path)
        test_skip = {"test_skip": "disabled: no other code"}
    ranked = sorted(by_language.items(), key=lambda item: -item[1])
    primary = [language for language, _ in ranked if language not in ("SQL", "JavaScript") or len(ranked) == 1][:1] or [
        language for language, _ in ranked[:1]
    ]
    samples: List[str] = []
    for language, _ in ranked[:3]:
        files = sorted(code_files[language], key=lambda rel: (rel.count("/"), rel))
        samples.extend(files[: max(5, SAMPLE_FILES // max(1, min(3, len(ranked))))])
    manifests.sort(key=lambda rel: (rel.count("/"), rel))
    dependencies: Dict[str, List[str]] = {}
    for rel in manifests[:12]:
        deps = manifest_dependencies(src / rel)
        if deps:
            dependencies[rel] = deps
    return {
        "root": str(src),
        "files": total,
        "code_files": sum(by_language.values()),
        "code_lines": code_lines,
        "by_language": dict(ranked),
        "primary_language": primary[0] if primary else "",
        "by_extension": dict(sorted(by_extension.items(), key=lambda item: -item[1])[:20]),
        "code_by_top_dir": dict(sorted(top_dirs.items(), key=lambda item: -item[1])[:15]),
        "sample_files": samples[:SAMPLE_FILES],
        "manifests": manifests[:30],
        "dependencies": dependencies,
        "skipped_dirs": sorted(SOURCE_SKIP_DIRS),
        "test_files": test_files,
        "test_dirs": test_dirs[:TEST_DIRS_LISTED],
        **test_skip,
        "ui_markers": dict(sorted(ui_markers.items(), key=lambda item: -item[1])),
    }


def mcm_digest(path: Path) -> dict:
    """A compact view of the scan's MCM, as the Java pipeline's project digest gives its evaluators."""
    size = path.stat().st_size
    if size > MCM_MAX_BYTES:
        return {"source": str(path), "skipped": f"MCM is {size // (1024 * 1024)} MB; use MCP for the graph"}
    try:
        mcm = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"source": str(path), "skipped": f"MCM is not readable JSON: {exc}"}
    nodes = mcm.get("nodes") if isinstance(mcm, dict) else None
    nodes = nodes if isinstance(nodes, dict) else {}
    parts = [p for p in nodes.get("parts", []) if isinstance(p, dict)]
    kinds: Dict[str, int] = {}
    languages: Dict[str, int] = {}
    for part in parts:
        identity = part.get("identity") or {}
        kinds[str(part.get("kind"))] = kinds.get(str(part.get("kind")), 0) + 1
        language = str(identity.get("language") or "")
        languages[language] = languages.get(language, 0) + 1

    def rank(part: dict) -> Tuple[int, str]:
        kind = str(part.get("kind") or "")
        return ({"Module": 0, "Class": 1, "Interface": 1, "Function": 2}.get(kind, 3), str((part.get("identity") or {}).get("name")))

    listed = []
    for part in sorted(parts, key=rank)[:MCM_DIGEST_PARTS]:
        identity = part.get("identity") or {}
        cognitive = part.get("cognitive") or {}
        listed.append(
            {
                "name": identity.get("name"),
                "kind": part.get("kind"),
                "ref": f"{identity.get('file_path')}:{identity.get('line_start')}",
                "intent": str(cognitive.get("intent") or "")[:INTENT_CHARS],
            }
        )
    calls = []
    for call in [c for c in nodes.get("boundary_calls", []) if isinstance(c, dict)][:MCM_DIGEST_CALLS]:
        calls.append(
            {
                "name": call.get("display_name"),
                "type": call.get("call_type"),
                "direction": call.get("call_direction"),
                "key": call.get("portable_key"),
            }
        )
    assemblies = [
        {"name": (a.get("identity") or {}).get("name") or a.get("id"), "kind": a.get("kind")}
        for a in nodes.get("assemblies", []) if isinstance(a, dict)
    ][:50]
    return {
        "source": str(path),
        "project": (mcm.get("metadata") or {}).get("name") if isinstance(mcm, dict) else None,
        "counts": {"parts": len(parts), "by_kind": kinds, "by_language": languages,
                   "boundary_calls": len(nodes.get("boundary_calls", []) or [])},
        "assemblies": assemblies,
        "parts": listed,
        "boundary_calls": calls,
    }


_INVENTORY_MODULE = None


def inventory_module():
    """fsd_inventory.py beside this script (installed with it): the deterministic role, job and menu inventories."""
    global _INVENTORY_MODULE
    if _INVENTORY_MODULE is None:
        spec = importlib.util.spec_from_file_location("fsd_inventory", Path(__file__).resolve().parent / "fsd_inventory.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _INVENTORY_MODULE = module
    return _INVENTORY_MODULE


def attach_inputs(root: Path, source: str, mcm: str) -> Dict[str, str]:
    """Link the source tree into the work root, read its inventories and digest the MCM; missing inputs are not errors."""
    found = {"source": "", "source_profile": "", "mcm_digest": "", "inventory": "", "input_notes": []}
    if source:
        src = Path(source).expanduser()
        if src.is_dir():
            link = root / SOURCE_LINK
            link.symlink_to(src.resolve(), target_is_directory=True)
            profile = root / "source_profile.json"
            write_json(profile, source_profile(src.resolve()))
            found.update(source=str(link), source_profile=str(profile))
            try:   # roles, background jobs and menus read from the code (F1): never a reason to stop the run
                write_json(root / INVENTORY_FILE, inventory_module().build_inventory(src.resolve()))
                found["inventory"] = str(root / INVENTORY_FILE)
            except Exception as exc:  # noqa: BLE001 - an unreadable tree only loses the inventories
                found["input_notes"].append(f"inventory not built: {type(exc).__name__}: {exc}")
        else:
            found["input_notes"].append(f"source {source} is not a directory; agents use MCP for code")
    if mcm:
        path = Path(mcm).expanduser()
        if path.is_file():
            digest = root / "mcm_digest.json"
            write_json(digest, mcm_digest(path))
            found["mcm_digest"] = str(digest)
        else:
            found["input_notes"].append(f"MCM {mcm} not found; agents use MCP for the graph")
    return found


def inputs_of(state: dict) -> Dict[str, str]:
    inputs = state.get("inputs") or {}
    return {key: inputs.get(key, "") for key in ("source", "source_profile", "mcm_digest", "inventory")}


def cmd_init(args) -> int:
    project_id = args.project_id.strip()
    if not project_id or project_id in (".", "..") or re.search(r"[/\\\s]", project_id):
        raise Failure(f"invalid project_id {args.project_id!r}; use a single directory name")
    root = Path(args.work_root).absolute()
    if root.name != project_id or root.parent.name != "fsd-refine":
        raise Failure(f"work root must end with fsd-refine/{project_id}, got {root}")
    if fnmatch.fnmatchcase(root.as_posix() + "/", "*/comprehend/functional_doc/*") or "/fsd-output/" in root.as_posix():
        raise Failure(f"work root {root} would be picked up as FSD output; keep it under .legacyleap/fsd-refine")
    if not 0 < args.threshold <= 10:
        raise Failure("threshold must be greater than 0 and at most 10")
    if not 0 <= args.max_iterations <= MAX_ITERATIONS_LIMIT:
        raise Failure(f"max-iterations must be between 0 and {MAX_ITERATIONS_LIMIT}")
    output = publish_target(root, args.output)
    source = Path(args.input)
    if not source.is_file():
        raise Failure(f"draft not found at {source}")
    raw = source.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Failure(f"draft is not UTF-8: {exc}")
    if not text.strip():
        raise Failure(f"draft at {source} is empty")

    if root.exists():
        shutil.rmtree(root)
    for sub in ("input", "versions", "snapshots", "evaluations"):
        (root / sub).mkdir(parents=True)
    inputs = attach_inputs(root, args.source, args.mcm)
    draft = root / "input" / "Draft_fsd.md"
    draft.write_bytes(raw)
    # the CLI's own files beside its draft (section JSON, diagram images): kept, since publishing may write over them
    source_dir = source.parent
    if (source_dir / (source.stem + ".json")).is_file():
        shutil.copyfile(source_dir / (source.stem + ".json"), root / "input" / "Draft_fsd.json")
    if (source_dir / "mermaid_diagram_images").is_dir():
        shutil.copytree(source_dir / "mermaid_diagram_images", root / "input" / "mermaid_diagram_images",
                        symlinks=False, ignore_dangling_symlinks=True, dirs_exist_ok=True)
    # unfilled template placeholders (DESCRIBE_HERE, ADD_HERE, lorem ipsum, `{{` left unrendered) in the draft and in the
    # system config the CLI generated it from: their lines are not carried into the run (F3)
    placeholders, warnings = placeholder_report(root, text)
    if placeholders["draft"]:
        text = inventory_module().strip_placeholders(text)[0]
    wrapped, wrapped_lines = soft_wrap(text)
    v0 = version_file(root, 0)
    v0.write_text(wrapped, encoding="utf-8")
    shutil.copyfile(v0, snapshot_file(root, 0))
    state = {
        "schema_version": SCHEMA_VERSION,
        "agent": AGENT_NAME,
        "project_id": project_id,
        "application_id": args.application_id,
        "input": str(source.absolute()),
        "input_sha256": hashlib.sha256(raw).hexdigest(),
        "output": str(output),
        "threshold": args.threshold,
        "max_iterations": args.max_iterations,
        "created_at": now(),
        "evidence": {"status": "pending"},
        "inputs": inputs,
        "versions": {"0": {"origin": "draft", "status": "created", "sha256": sha256_file(v0), "created_at": now()}},
    }
    if warnings:
        state["placeholders"] = placeholders
        state["warnings"] = warnings
    if getattr(args, "template_draft", False):
        state["template_draft"] = True
        state["published"] = None
        save(root, state)
        emit({"work_root": str(root), "draft": str(draft), "version": 0, "document": str(v0),
              "wrapped_lines": wrapped_lines, "output": str(output), "published": None, "template_draft": True,
              "threshold": args.threshold, "max_iterations": args.max_iterations, **inputs, "warnings": warnings})
        return 0
    metrics_path = publish_document(root, state, output, PROVISIONAL_STATUS, None)
    state["published"] = {
        "status": PROVISIONAL_STATUS,
        "output": str(output),
        "metrics": str(metrics_path),
        "version": None,
        "published_at": now(),
    }
    save(root, state)
    emit(
        {
            "work_root": str(root),
            "draft": str(draft),
            "version": 0,
            "document": str(v0),
            "wrapped_lines": wrapped_lines,
            "output": str(output),
            "published": PROVISIONAL_STATUS,
            "threshold": args.threshold,
            "max_iterations": args.max_iterations,
            **inputs,
            "warnings": warnings,
        }
    )
    return 0


def placeholder_report(root: Path, draft: str) -> Tuple[dict, List[str]]:
    """Unfilled template placeholders in the CLI draft and in the workspace's `.legacyleap/system_config.json`: the
    draft lines that hold one (left out of version 0), the config fields that hold one (a copy without them is kept as
    `input/system_config.json`), and one warning per source."""
    inventory = inventory_module()
    lines = inventory.placeholder_lines(draft)
    report = {"draft": [{"line": n, "token": t} for n, t in lines[:50]], "system_config": []}
    warnings = []
    if lines:
        warnings.append(f"the draft holds {len(lines)} line(s) with unfilled template placeholders "
                        f"({', '.join(sorted({t for _, t in lines})[:5])}); those lines were left out")
    config = next((p / ".legacyleap" / "system_config.json" for p in root.parents
                   if (p / ".legacyleap" / "system_config.json").is_file()), None)
    if config is not None:
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            data = None
        fields = inventory.placeholder_fields(data) if data is not None else []
        if fields:
            report["system_config"] = fields[:50]
            write_json(root / "input" / "system_config.json", inventory.drop_placeholder_values(data))
            warnings.append(f"{config} holds {len(fields)} field(s) with unfilled template placeholders "
                            f"({', '.join(fields[:6])}{' ...' if len(fields) > 6 else ''}); they are not used")
    return report, warnings


def application_code_flag(evidence: dict):
    """`has_application_code`; `is_php` is still read so php-fsd-refine evidence keeps working."""
    if isinstance(evidence.get("has_application_code"), bool):
        return evidence["has_application_code"]
    if isinstance(evidence.get("is_php"), bool):
        return evidence["is_php"]
    return None


def evidence_problems(evidence, project_id: str, ui_files: int = 0) -> List[str]:
    if not isinstance(evidence, dict):
        return ["evidence must be a JSON object"]
    problems = []
    if evidence.get("schema_version") != SCHEMA_VERSION:
        problems.append(f"schema_version must be {SCHEMA_VERSION}")
    if str(evidence.get("project_id", "")) != project_id:
        problems.append(f"project_id must be {project_id!r}")
    flag = application_code_flag(evidence)
    if flag is None:
        problems.append("has_application_code must be true or false")
    if not isinstance(evidence.get("language_evidence"), dict):
        problems.append("language_evidence must be an object")
    if flag is True:
        languages = (evidence.get("language_evidence") or {}).get("languages") if isinstance(evidence.get("language_evidence"), dict) else None
        if "has_application_code" in evidence and (not isinstance(languages, list) or not languages):
            problems.append("language_evidence.languages must list the application's languages")
        for key in EVIDENCE_LISTS:
            value = evidence.get(key)
            if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
                problems.append(f"{key} must be a list of objects")
        for key in ("journeys", "business_functions", "screens", "messages"):
            value = evidence.get(key, [])
            if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
                problems.append(f"{key} must be a list of objects")
        gaps = evidence.get("gaps", [])
        if not isinstance(gaps, list) or not all(isinstance(item, str) for item in gaps):
            problems.append("gaps must be a list of strings")
        if not problems and not any(evidence[key] for key in STRUCTURE_LISTS):
            problems.append("no modules, entry points or entities: the evidence has nothing for this project")
        elif not problems and (not all(any(evidence.get(key) for key in group) for group in EVIDENCE_REQUIRED_GROUPS)
                               or (ui_files and not all(evidence.get(key) for key in UI_REQUIRED_LISTS))):
            # a collection that stopped after the structure (a medium code base filled the collector's context): the
            # refine would have nothing to add, so it is collected again, keeping what the file already holds
            # code with view files (source_profile.ui_markers) needs its screens (C# monolith, Dec 10), and its
            # journeys and messages: a Haiku collector wrote screens and roles, then stopped with both empty, and the
            # FSD lost 11-15 points of recall on rules and journeys (C# monolith, Dec 11)
            empty = [key for key in ("business_functions", "user_roles", "screens", "entities", "business_rules",
                                     "messages", "journeys") if not evidence.get(key)]
            problems.append(f"the evidence is unfinished: {', '.join(empty)} are empty. Keep every entry evidence.json "
                            "already holds (do not start the file again) and add these lists, a batch at a time")
    return problems


def drop_trailing_commas(text: str) -> str:
    """`text` without the commas that stand right before a closing bracket or brace, outside strings."""
    out: List[str] = []
    in_string = escaped = False
    pending = -1   # index in `out` of a comma that may turn out to be trailing
    for ch in text:
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch in "]}" and pending >= 0:
            out[pending] = ""
        if not ch.isspace():
            pending = -1
        if ch == '"':
            in_string, escaped = True, False
        elif ch == ",":
            pending = len(out)
        out.append(ch)
    return "".join(out)


def close_truncated_json(text: str) -> Optional[str]:
    """`text` cut after its last complete item, with the brackets still open closed: the JSON of a write that
    stopped part way. None when the text is not cut short or no cut parses."""
    cuts: List[Tuple[int, str]] = []   # (where to cut, the closers the brackets open there need)
    stack: List[str] = []
    in_string = escaped = False
    for i, ch in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            stack.append("}" if ch == "{" else "]")
        elif ch in "}]":
            if not stack or stack.pop() != ch or not stack:
                return None   # unbalanced, or the value is whole: not a truncation
            cuts.append((i + 1, "".join(reversed(stack))))
        elif ch == "," and stack:
            cuts.append((i, "".join(reversed(stack))))
    if not stack:
        return None
    for end, closers in reversed(cuts[-200:]):
        candidate = drop_trailing_commas(text[:end].rstrip() + closers)
        try:
            json.loads(candidate)
        except json.JSONDecodeError:
            continue
        return candidate
    return None


def repaired_json(text: str, truncated: bool = True) -> Tuple[object, str]:
    """A deterministic repair of a collector's JSON text: (the value, what was fixed), or (None, "") when no repair
    makes it valid. Fixes a code fence around the JSON, text before or after it, a missing or extra comma, and a
    tail cut short (closed after the last complete item)."""
    fixes = []
    fence = re.search(r"```[A-Za-z]*[ \t]*\n(.*?)(?:\n[ \t]*```|\Z)", text, re.S)
    if fence and not text.lstrip().startswith("{"):
        text = fence.group(1)
        fixes.append("code fence removed")
    start = text.find("{")
    if start > 0 and text[:start].strip():
        fixes.append("text before the JSON removed")
    text = text[max(start, 0):]
    candidates = [(text, "")]
    # text after the object (a write tool's closing tag such as </content>): the object alone, when it is whole
    try:
        whole, end = json.JSONDecoder().raw_decode(text)
        if "{" not in text[end:]:
            candidates.append((json.dumps(whole), "text after the JSON removed"))
    except json.JSONDecodeError:
        pass
    # a missing comma between two fields: a line ending a value, then a line starting the next `"key":`
    commas = re.sub(r'([\]}"0-9el])[ \t]*\n(\s*"[A-Za-z_]+"\s*:)', r"\1,\n\2", text)
    candidates += [(drop_trailing_commas(text), "commas fixed"), (drop_trailing_commas(commas), "commas fixed")]
    for source in (text, commas) if truncated else ():
        closed = close_truncated_json(source)
        if closed is not None:
            candidates.append((closed, "truncated tail closed after the last complete item"))
    for candidate, fix in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        done = fixes + ([fix] if fix else [])
        return (value, ", ".join(done)) if done else (None, "")
    return None, ""


def repair_evidence_file(path: Path, check: Optional[Callable[[dict], bool]] = None, truncated: bool = True) -> str:
    """The collector builds its file with many small edits (no reply can carry the whole file), and a write can
    leave a bad comma, a code fence, text around the object, or stop part way. Repair the file when that makes it a
    JSON object; return what was fixed ("" when nothing was, or the repair failed). A repair that keeps every byte of
    content (a fence, text around the object, commas) is always kept, whatever else the file still lacks: the
    collector then fixes only that, never the whole file again. A tail cut short is closed only when `truncated` and
    `check` accepts the result: before the last collection the collector writes the rest instead, since closing it
    can keep 1 item of 80 (review of PR #102)."""
    try:
        text = path.read_text(encoding="utf-8")
        json.loads(text)
        return ""
    except (OSError, UnicodeDecodeError):
        return ""
    except json.JSONDecodeError:
        pass
    value, fixed = repaired_json(text, truncated)
    closed_tail = "truncated tail closed" in fixed
    if not fixed or not isinstance(value, dict) or (closed_tail and check is not None and not check(value)):
        return ""
    write_json(path, value)
    return fixed


def main_evidence_usable(data: dict, split: bool) -> bool:
    """A repaired evidence.json counts when evidence_problems finds nothing but lists still to collect (in a split
    collection the other collectors' lists are filled in by the merge)."""
    if split:
        data = {**{key: [] for part, keys in EVIDENCE_PARTS.items() if part != "evidence.json" for key in keys}, **data}
    problems = evidence_problems(data, str(data.get("project_id", "")))
    return all(p.startswith("the evidence is unfinished") for p in problems)


def part_evidence_usable(part: str) -> Callable[[dict], bool]:
    """A repaired evidence_ui.json or evidence_data.json counts when its lists are lists of objects and one holds some."""
    keys = EVIDENCE_PARTS[part]
    return lambda data: (any(data.get(key) for key in keys)
                         and all(isinstance(data.get(key, []), list) and all(isinstance(item, dict) for item in data.get(key, []))
                                 for key in keys))


def scan_model_counts(state: dict) -> Optional[Dict[str, int]]:
    """The scan model's part counts by kind, from mcm_digest.json, or None without a readable digest."""
    path = inputs_of(state).get("mcm_digest")
    try:
        digest = read_json(Path(path)) if path else None
    except Failure:
        return None
    by_kind = ((digest or {}).get("counts") or {}).get("by_kind") if isinstance(digest, dict) else None
    if not isinstance(by_kind, dict) or not by_kind:
        return None
    return {str(k): int(v) for k, v in by_kind.items() if isinstance(v, int)}


def evidence_notes(state: dict) -> List[str]:
    """Report lines on the evidence's completeness: the categories that reached the collector's limit, and a
    comparison with the scan model's part counts. The digest has no entry-point or entity counts, so the
    comparison is a warning for a reader, never a reason to collect again."""
    evidence = state.get("evidence") or {}
    lines = []
    capped = evidence.get("capped") or []
    if capped:
        lines.append("Evidence limits reached: " + ", ".join(f"{k} ({EVIDENCE_CAPS.get(k, '?')})" for k in capped)
                     + "; items past the limit were not collected.")
    if evidence.get("repaired"):
        lines.append("Evidence files repaired by the script: " + "; ".join(evidence["repaired"]) + ".")
    scan_model, counts = evidence.get("scan_model"), evidence.get("counts") or {}
    if scan_model:
        kinds = ", ".join(f"{k} {n}" for k, n in sorted(scan_model.items(), key=lambda kv: (-kv[1], kv[0])))
        lines.append(f"WARNING: the scan model has {kinds} parts; the evidence has {counts.get('modules', 0)} modules "
                     f"and {counts.get('entry_points', 0)} entry points. Check that no part of the application was missed.")
    return lines


def ui_file_count(state: dict) -> int:
    """The view files the source profile counted (ui_markers), 0 without a profile."""
    try:
        path = inputs_of(state).get("source_profile")
        markers = (read_json(Path(path)) or {}).get("ui_markers") if path and Path(path).is_file() else {}
    except (Failure, OSError):
        return 0
    return sum(v for v in (markers or {}).values() if isinstance(v, int) and not isinstance(v, bool)) if isinstance(markers, dict) else 0


def evidence_size(evidence) -> int:
    """How much a collection holds: the items of all its lists (-1 for a file that is not an evidence object)."""
    if not isinstance(evidence, dict):
        return -1
    return sum(len(value) for value in evidence.values() if isinstance(value, list))


def cmd_check_evidence(args) -> int:
    root, state = load(args.work_root)
    path = root / "evidence.json"
    # every repair is kept in the state and the report: a repaired file is never taken in silently
    notes = list((state.get("evidence") or {}).get("repaired") or [])
    last_try = int(((state.get("v3") or {}).get("attempts") or {}).get("evidence") or 0) >= V3_EVIDENCE_ATTEMPTS
    fixed = repair_evidence_file(path, lambda data: main_evidence_usable(data, split_collection(state)), last_try)
    if fixed:
        notes.append(f"evidence.json: {fixed}")
    broken: Dict[str, str] = {}
    if split_collection(state):
        part_notes, broken = merge_evidence_parts(root, last_try)
        notes += part_notes
    try:   # the script knows the project id: a collector that wrote another one (the application id) is corrected
        held = read_json(path) if path.is_file() else None
        if isinstance(held, dict) and held.get("project_id") != state["project_id"]:
            held["project_id"] = state["project_id"]
            write_json(path, held)
    except Failure:
        pass
    try:
        evidence = read_json(path)
        problems = evidence_problems(evidence, state["project_id"], ui_files=ui_file_count(state))
    except Failure as exc:
        evidence = None
        problems = [str(exc).replace(f"{path} is not valid JSON: ", "evidence.json is not valid JSON (", 1)
                    + (") and no repair made it valid: write it again" if path.is_file() else "")]
    # the richest collection so far is kept: a later collection that started the file again from a skeleton (or
    # broke it) must not throw away an earlier, nearly complete one (VB.NET monolith, Dec 9)
    best = root / "evidence_best.json"
    try:
        kept = read_json(best) if best.is_file() else None
    except Failure:
        kept = None
    if evidence_size(evidence) > evidence_size(kept):
        write_json(best, evidence)
    elif problems and kept is not None and evidence_size(kept) > evidence_size(evidence):
        kept_problems = evidence_problems(kept, state["project_id"], ui_files=ui_file_count(state))
        if not kept_problems or all(p.startswith("the evidence is unfinished") for p in kept_problems):
            write_json(path, kept)   # checked now, and the next collection (if any) continues from it
            evidence, problems = kept, kept_problems
    if broken and last_try:
        # the last collection: the other parts' lists beat no evidence at all; the report says which part is missing
        notes += [f"{part} left out: not valid JSON ({error})" for part, error in broken.items()]
    elif broken:
        problems += [f"{part} is not valid JSON ({error}) and no repair made it valid: write it again"
                     for part, error in broken.items()]
    if problems and last_try and all(p.startswith("the evidence is unfinished") for p in problems):
        # the last collection still stopped short: what it holds beats handing the draft back unchanged
        problems = []
    repaired = {"repaired": list(dict.fromkeys(notes))} if notes else {}
    if problems:
        state["evidence"] = {"status": "invalid", "problems": problems, "checked_at": now(), **repaired}
        save(root, state)
        emit({"evidence": "invalid", "problems": problems, **repaired})
        return 1
    if not application_code_flag(evidence):
        state["evidence"] = {"status": "no_application_code", "checked_at": now(), **repaired}
        save(root, state)
        emit({"evidence": "no_application_code", "language_evidence": evidence["language_evidence"]})
        return 3
    counts = {key: len(evidence[key]) for key in EVIDENCE_LISTS}
    counts["journeys"] = len(evidence.get("journeys", []))
    languages = (evidence.get("language_evidence") or {}).get("languages") or []
    capped = [key for key, cap in EVIDENCE_CAPS.items() if isinstance(evidence.get(key), list) and len(evidence[key]) >= cap]
    state["evidence"] = {"status": "ok", "languages": languages, "counts": counts, "capped": capped, "checked_at": now(),
                         **repaired}
    scan_model = scan_model_counts(state)
    if scan_model:
        state["evidence"]["scan_model"] = scan_model
    save(root, state)
    emit({"evidence": "ok", "languages": languages, "counts": counts, **repaired})
    return 0


def cmd_begin_eval(args) -> int:
    root, state = load(args.work_root)
    if state["evidence"].get("status") not in ("ok", "php"):
        raise Failure("evidence has not been accepted; run check-evidence first")
    n = args.version
    entry = entry_for(state, n)
    if entry["status"] not in ("created", "edited", "evaluating", "scored", "evaluation_failed"):
        raise Failure(f"v_{n} is {entry['status']}; it cannot be evaluated")
    restore_tampered(root, state)
    document = version_file(root, n)
    directory = eval_dir(root, n)
    directory.mkdir(parents=True, exist_ok=True)
    for stale in directory.glob("correctness_*.json"):
        stale.unlink(missing_ok=True)
    for name in ("correctness.json", "quality.json", "scores.json"):
        (directory / name).unlink(missing_ok=True)
    token = secrets.token_hex(8)
    for key in ("overall", "scores", "claims", "reason", "ledger"):
        entry.pop(key, None)
    entry.update(status="evaluating", eval={"token": token, "document_sha256": sha256_file(document), "issued_at": now()})
    (directory / "traceability.json").unlink(missing_ok=True)
    if n > 0 and ledger_available(root):
        # the version's V0 ledger, before the judges start: the quality judge reads it, the decision uses its counts
        try:
            entry["ledger"] = v0_ledger(root, n)["counts"]
        except (Failure, KeyError, TypeError, ValueError, AttributeError, OSError):
            pass   # a ledger is a measure: without one the evaluation runs as before
    save(root, state)
    emit(
        {
            "version": n,
            "token": token,
            "document": str(document),
            "draft": str(version_file(root, 0)),
            "evidence": str(root / "evidence.json"),
            "correctness_output": str(directory / "correctness.json"),
            "quality_output": str(directory / "quality.json"),
            **inputs_of(state),
        }
    )
    return 0


def correctness_shards(text: str, words_per_shard: Optional[int] = None, max_shards: Optional[int] = None) -> List[List[str]]:
    """The `##` sections of a version, split into contiguous groups of about equal length, one per claim checker:
    each checker verifies claims from its own sections only, so the checking runs in parallel (one checker per
    ~words_per_shard words, at most max_shards; by default CORRECTNESS_WORDS_PER_SHARD and CORRECTNESS_MAX_SHARDS)."""
    words_per_shard = max(1, int(words_per_shard or CORRECTNESS_WORDS_PER_SHARD))
    max_shards = max(1, int(max_shards or CORRECTNESS_MAX_SHARDS))
    sections: List[Tuple[str, int]] = []
    in_fence = False
    for line in text.split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and re.match(r"^##\s+\S", line):
            sections.append((line.lstrip("#").strip(), 0))
        elif sections:
            sections[-1] = (sections[-1][0], sections[-1][1] + len(line.split()))
    total = sum(w for _, w in sections)
    count = min(max_shards, len(sections), max(1, -(-total // words_per_shard)))
    if count < 2:
        return []
    groups, current, acc = [], [], 0
    for title, words in sections:
        current.append(title)
        acc += words
        if acc >= total * (len(groups) + 1) / count and len(groups) < count - 1:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups if len(groups) > 1 else []


# Sentences a claim checker verifies every time instead of leaving them to its sample: the refined FSD's new
# contradictions are mostly wrong "does not" claims ("there is no screen to edit ..."), wrong permissions and wrong
# numbers. Case sensitivity is here because such claims often rest on a technology default, not on the code.
NEGATIVE_CLAIM_RE = re.compile(r"(?i)\b(?:does not|do not|cannot|can't|is not supported|not supported|out of scope"
                               r"|no (?:screens?|user interface|payments?|sign[- ]?out|way to)|has no|holds no|never"
                               r"|case[- ]?(?:in)?sensitive)\b")
PERMISSION_VERB_RE = re.compile(r"(?i)\b(?:can|may|is allowed to|is able to|has access|manages?|approves?|edits?|deletes?)\b")
MUST_CHECK_PER_SHARD = 20    # per checker of a split document: 150 steps hold 20 of these plus a smaller sample
MUST_CHECK_SINGLE = 15       # one checker for the whole document: 15 of these plus its sample of up to 40 - 15/2
SINGLE_CHECKER_MAX_CLAIMS = 40   # a whole-document checker's sample: twice a shard's `claims`, at most this


def _split_sentences(line: str) -> List[str]:
    """`line` cut into sentences, never inside a double-quoted message ("Book borrowed. Due back in 14 days.")."""
    out, start = [], 0
    for match in SENTENCE_SPLIT_RE.finditer(line):
        if line.count('"', start, match.start()) % 2 == 0:
            out.append(line[start:match.start()])
            start = match.end()
    out.append(line[start:])
    return [s.strip() for s in out if s.strip()]


def must_check_claims(doc: str, roles: List[str], backing: Optional[List[str]] = None) -> List[Tuple[str, str]]:
    """The (`##` section, sentence) pairs a claim checker must verify, outside code fences (the opening counts as
    Executive Overview): negative claims first, then sentences where a role in `roles` may or may not do something,
    then sentences with a number and a unit or %. A permission sentence that one of `backing` (a role fact's or access rule's name and body) already
    states is left to the sample."""
    role_res = [re.compile(r"(?i)\b" + re.escape(core) + r"s?\b")
                for core in {re.sub(r"\s*\(.*", "", str(r)).strip() for r in roles} if len(core) > 2]
    found: Dict[str, List[Tuple[str, str]]] = {"negative": [], "permission": [], "number": []}
    seen, section, in_fence = set(), OPENING_SECTION, False   # the opening's claims are checked too
    for line in doc.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if re.match(r"^##\s+\S", line):
            section = line.lstrip("#").strip()
            continue
        if not section or not stripped or stripped.startswith(("#", "|", "![")):
            continue   # headings, tables and images
        text = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", stripped).replace("**", "")
        for sentence in _split_sentences(text):
            if sentence in seen:
                continue
            if NEGATIVE_CLAIM_RE.search(sentence):
                kind = "negative"
            elif (PERMISSION_VERB_RE.search(sentence) and any(r.search(sentence) for r in role_res)
                  and not any(same_statement(sentence, b) for b in backing or ())):
                kind = "permission"
            elif business_numbers(sentence):
                kind = "number"
            else:
                continue
            seen.add(sentence)
            found[kind].append((section, sentence))
    return found["negative"] + found["permission"] + found["number"]


def must_check_for(root: Path, text: str, groups: List[List[str]]) -> List[List[str]]:
    """Each checker's must-check sentences: one list per group of `groups` (its owner's sections only, at most
    MUST_CHECK_PER_SHARD), or a single list of at most MUST_CHECK_SINGLE when the document is not split."""
    try:
        facts = read_json(root / "facts.json").get("facts", [])
    except Exception:
        # the draft's baseline launched beside the reconcilers runs before the plan writes facts.json: the roles and
        # access rules come from the evidence then, so v0's must-check list is the same with or without that phase
        try:
            facts = build_facts(read_json(root / "evidence.json"))
        except Exception:
            facts = []
    roles = [f["name"] for f in facts if f.get("type") == "role"]
    backing = [f"{f.get('name', '')}: {f.get('body', '')}" for f in facts
               if f.get("type") == "role" or (f.get("type") == "rule" and f.get("kind") == "access")]
    claims = must_check_claims(text, roles, backing)
    if not groups:
        return [[s for _, s in claims][:MUST_CHECK_SINGLE]]
    owner = {title: k for k, group in enumerate(groups) for title in group}
    lists: List[List[str]] = [[] for _ in groups]
    for section, sentence in claims:
        k = owner.get(section)
        if k is not None and len(lists[k]) < MUST_CHECK_PER_SHARD:
            lists[k].append(sentence)
    return lists


def merge_correctness_shards(directory: Path, n: int, token: str, shards: int) -> None:
    """Join the claim checkers' files into correctness.json once at least half of them wrote a valid one; otherwise
    leave it absent, so the score step asks for a single whole-document relaunch."""
    if shards < 2 or (directory / "correctness.json").is_file():
        return
    claims, valid = [], 0
    for k in range(1, shards + 1):
        try:
            data = read_json(directory / f"correctness_{k}.json")
        except Failure:
            continue
        if common_problems(data, "correctness", n, token) or not isinstance(data.get("claims"), list):
            continue
        valid += 1
        for claim in data["claims"]:
            if isinstance(claim, dict):
                claims.append(dict(claim, id=f"S{k}-{claim.get('id', len(claims) + 1)}"))
    if valid * 2 >= shards and claims:
        write_json(directory / "correctness.json", {"schema_version": 1, "evaluator": "correctness", "version": n,
                                                     "token": token, "claims": claims, "shards": valid})


def cmd_score(args) -> int:
    root, state = load(args.work_root)
    n = args.version
    entry = entry_for(state, n)
    issued = entry.get("eval")
    if entry["status"] not in ("evaluating", "scored") or not issued:
        raise Failure(f"v_{n} has no open evaluation; run begin-eval first")
    if sha256_file(version_file(root, n)) != issued["document_sha256"]:
        raise Failure(f"v_{n} changed after begin-eval; run begin-eval again")
    directory = eval_dir(root, n)
    merge_correctness_shards(directory, n, issued["token"], int(issued.get("shards") or 0))
    outputs, retry = {}, {}
    for evaluator, filename, check in (
        ("universal-fsd-correctness-evaluator", "correctness.json", correctness_problems),
        ("universal-fsd-quality-evaluator", "quality.json", quality_problems),
    ):
        try:
            data = read_json(directory / filename)
            problems = check(data, n, issued["token"])
        except Failure as exc:
            data, problems = None, [str(exc)]
        if problems:
            retry[evaluator] = problems
        else:
            outputs[filename] = data
    quality_from = None
    if set(retry) == {"universal-fsd-quality-evaluator"} and (state.get("v3") or {}).get("attempts", {}).get(f"eval{n}", 0) >= 1:
        # the quality judge failed again after its retry (a stopped reply): score the version on its own correctness
        # with its base version's quality scores (no better than its base), rather than lose the version
        base = entry.get("base")
        base_scores = eval_dir(root, base) / "scores.json" if base is not None else None
        if base_scores is not None and base_scores.is_file():
            kept = _json_obj(base_scores).get("scores") or {}
            if isinstance(kept, dict) and all(key in kept for key in QUALITY_DIMENSIONS):
                outputs["quality.json"] = {"schema_version": 1, "evaluator": "quality", "version": n,
                                           "token": issued["token"], "quality_from_version": base,
                                           "scores": {key: kept[key] for key in QUALITY_DIMENSIONS}}
                # on disk too: publish and the report read quality.json, and the judge's own file is not an object
                write_json(directory / "quality.json", outputs["quality.json"])
                quality_from = base
                retry = {}
    if retry:
        emit({"version": n, "retry": retry})
        return 2

    claims = claim_counts(outputs["correctness.json"]["claims"])
    scores = {"correctness": correctness_score(claims)}
    scores.update({key: round(float(outputs["quality.json"]["scores"][key]), 2) for key in QUALITY_DIMENSIONS})
    overall = round(sum(WEIGHTS[key] * scores[key] for key in WEIGHTS), 2)
    write_json(
        directory / "scores.json",
        {"version": n, "overall": overall, "scores": scores, "weights": WEIGHTS, "claims": claims, "computed_at": now(),
         **({"quality_from_version": quality_from} if quality_from is not None else {})},
    )
    entry.update(status="scored", overall=overall, scores=scores, claims=claims, scored_at=now())
    save(root, state)
    best = best_version(state)
    emit(
        {
            "version": n,
            "overall": overall,
            "scores": scores,
            "claims": claims,
            "best_version": best,
            "best_overall": overall_of(state, best),
            "threshold": state["threshold"],
        }
    )
    return 0


def cmd_eval_failed(args) -> int:
    root, state = load(args.work_root)
    entry = entry_for(state, args.version)
    entry.update(status="evaluation_failed", reason=args.reason, failed_at=now())
    save(root, state)
    emit({"version": args.version, "status": "evaluation_failed"})
    return 0


def remaining_issues(root: Path, version: int) -> List[str]:
    lines = ["", "## Open issues in the published version", ""]
    claims = _json_obj(eval_dir(root, version) / "correctness.json").get("claims")
    quality = _json_obj(eval_dir(root, version) / "quality.json")
    if not isinstance(claims, list) or not quality:
        return lines + ["Evaluation files are unavailable."]
    verdicts = [str(claim.get("verdict", "")).upper() for claim in claims if isinstance(claim, dict)]
    lines.append(
        f"- Claims: {verdicts.count('CONTRADICTED')} contradicted, "
        f"{verdicts.count('UNSUPPORTED')} unsupported, {verdicts.count('PARTIAL')} partial of {len(verdicts)} checked"
    )
    rank = {"high": 0, "medium": 1, "low": 2}
    gaps = [gap for gap in quality.get("gaps", []) if isinstance(gap, dict)]
    gaps.sort(key=lambda gap: rank.get(str(gap.get("priority", "")).lower(), 3))
    for gap in gaps[:8]:
        lines.append(
            f"- [{gap.get('priority', '-')}] {gap.get('dimension', '-')} / {gap.get('section', '-')}: {gap.get('issue', '')}"
        )
    return lines


def render_report(root: Path, state: dict, result: dict) -> str:
    def cell(value) -> str:
        return "-" if value is None else str(value)

    origin = f"from v_{result['version']}" if result["version"] is not None else "(CLI draft unchanged)"
    application = f" (application {state['application_id']})" if state.get("application_id") else ""
    lines = [
        "# FSD refinement report",
        "",
        f"- Project: {state['project_id']}{application}",
        f"- Status: {result['status']}",
        f"- Published: {result['output']} {origin}",
        f"- Overall: {cell(result['overall'])} / 10 (threshold {state['threshold']})",
        *[f"- {line}" for line in evidence_notes(state)],
        "",
        "| Version | Base | Status | Overall | " + " | ".join(key.capitalize() for key in WEIGHTS) + " |",
        "|" + "---|" * (4 + len(WEIGHTS)),
    ]
    for item in result["versions"]:
        scores = item.get("scores") or {}
        base = "-" if item.get("base") is None else f"v_{item['base']}"
        cells = [f"v_{item['version']}", base, item["status"], cell(item.get("overall"))]
        cells += [cell(scores.get(key)) for key in WEIGHTS]
        lines.append("| " + " | ".join(cells) + " |")
    ledger = read_json(root / "traceability.json") if (root / "traceability.json").is_file() else None
    if ledger and ledger.get("counts"):
        counts = ledger["counts"]
        lines += ["", "## Draft items (V0 ledger)", "",
                  f"- Draft items: {counts.get('items', 0)}; supported by the code: "
                  f"{counts.get('supported', 0) + counts.get('matched', 0)}",
                  f"- Kept {counts.get('kept', 0)}, missing {counts.get('missing', 0)}, removed {counts.get('removed', 0)}, "
                  f"contradicted but kept {counts.get('contradicted_kept', 0)}, unchecked {counts.get('unchecked', 0)}"]
        gaps = ledger_metrics(ledger)["v0_gaps"]
        if gaps:
            lines += ["", "Supported draft items missing from the published version:", ""]
            lines += [f"- {gap}" for gap in gaps]
    if result["version"] is not None:
        lines += publish_removal_lines(root, result["version"])
        lines += remaining_issues(root, result["version"])
    return "\n".join(lines) + "\n"


def publish_removal_lines(root: Path, version: int) -> List[str]:
    """The report's account of what publish removed from the published version (publish_removed.json)."""
    data = _json_obj(eval_dir(root, version) / "publish_removed.json")
    if not data.get("words_before"):
        return []
    lines = ["", "## Removed at publish", "",
             f"- Words {data['words_before']} -> {data['words_after']} ({round(100 * data.get('removed_share', 0))}% removed): "
             f"{data.get('exact_copies', 0)} exact copies, {data.get('repeats', 0)} repeats; "
             f"{data.get('repeats_kept_not_covered', 0)} repeats kept because the sentence that stays does not say all of it"]
    if data.get("warning"):
        lines.append(f"- Warning: {data['warning']}")
    removed = [e for e in data.get("entries") or [] if e.get("removed", True)]
    if removed:
        lines += ["", "First sentences removed, each with the sentence that stays:", ""]
        lines += [f"- \"{_txt(e.get('sentence'))[:160]}\" -> kept: \"{_txt(e.get('kept'))[:160]}\"" for e in removed[:10]]
    return lines


def cmd_publish(args) -> int:
    root, state = load(args.work_root)
    output = publish_target(root, args.output)
    if str(output) != state["output"]:
        raise Failure(f"output must be {state['output']}, where init published the draft")

    status = args.status
    version = None
    if not status.startswith("passthrough_"):
        version = args.version if args.version is not None else best_version(state)
        if version is None and status != "loop_error":
            raise Failure("no scored version to publish; publish a passthrough status instead")
    if version is None and state.get("template_draft"):
        raise Failure("no scored version to publish, and the draft is only the pipeline template (no CLI draft was given)")
    if version is not None:
        if entry_for(state, version)["status"] != "scored":
            raise Failure(f"v_{version} is {state['versions'][str(version)]['status']}; only scored versions are published")
        restore_tampered(root, state)
    metrics_path = publish_document(root, state, output, status, version)

    result = {
        "status": status,
        "output": str(output),
        "metrics": str(metrics_path),
        "version": version,
        "overall": overall_of(state, version) if version is not None else None,
        "threshold": state["threshold"],
        "work_root": str(root),
        "versions": version_summary(state),
        "published_at": now(),
    }
    state["published"] = result
    save(root, state)
    write_json(root / "result.json", result)
    write_atomic(root / "report.md", render_report(root, state, result).encode("utf-8"))
    emit(result)
    return 0


def cmd_status(args) -> int:
    _, state = load(args.work_root)
    best = best_version(state)
    emit(
        {
            "project_id": state["project_id"],
            "threshold": state["threshold"],
            "max_iterations": state["max_iterations"],
            "evidence": state["evidence"].get("status"),
            "best_version": best,
            "versions": version_summary(state),
            "published": state.get("published"),
        }
    )
    return 0


def cmd_retention(args) -> int:
    root, state = load(args.work_root)
    version = args.version
    if version is None:
        version = (state.get("published") or {}).get("version")
    if version is None:
        version = best_version(state)
    if version is None:
        raise Failure("no version to compare: none is published or scored yet; pass --version")
    draft, document = version_file(root, 0), version_file(root, version)
    for path in (draft, document):
        if not path.is_file():
            raise Failure(f"missing {path}")
    report = retention_report(draft.read_text(encoding="utf-8", errors="replace"),
                              document.read_text(encoding="utf-8", errors="replace"))
    emit({"draft": str(draft), "version": version, "document": str(document), **report})
    return 0




def parse_raw_arguments(raw: str) -> Dict[str, str]:
    """Read `key=value` tokens; one bare word is the input (the draft, or a folder holding it); exactly three
    words are project_id input output."""
    try:
        words = shlex.split(raw)
    except ValueError:
        words = raw.split()
    found: Dict[str, str] = {}
    positional: List[str] = []
    for word in words:
        key, sep, value = word.partition("=")
        if sep and re.fullmatch(r"[a-z_]+", key):
            found[key] = value
        else:
            positional.append(word)
    if not found and len(positional) == 3:
        found = dict(zip(("project_id", "input", "output"), positional))
    elif len(positional) == 1 and "input" not in found:
        found["input"] = positional[0]
    return found


OUTPUT_FOLDER = "Latest_FSD_Document"   # the CLI's v_<n>/ layout: Latest_fsd.md, Latest_fsd.json, mermaid_diagram_images/


def refine_output_for(root: Path, draft: Optional[Path], doc_dir: str, filename: str) -> Path:
    """Where a refined document goes when no output is given: `v<n+1>_refine/Latest_FSD_Document/` beside the draft's
    `v_<n>/` (or beside a refined `v<n>_refine/` it continues), else `v1_refine/Latest_FSD_Document/` under
    comprehend/<doc_dir>: the same layout as the CLI's `v_<n>/Latest_FSD_Document/`."""
    base = root / "comprehend" / doc_dir
    if draft is not None:
        for parent in [draft.parent] + list(draft.parent.parents):
            m = re.fullmatch(r"v_?(\d+)(?:_refine)?", parent.name)
            if m and parent.parent.name == doc_dir:
                return parent.parent / f"v{int(m.group(1)) + 1}_refine" / OUTPUT_FOLDER / filename
    return base / "v1_refine" / OUTPUT_FOLDER / filename


def draft_in(path: Path, filename: str) -> Optional[Path]:
    """A draft given as a folder (the CLI's `v_<n>` or its `Latest_*_Document`): the newest such file in it."""
    if path.is_file():
        return path
    if path.is_dir():
        found = sorted(path.rglob(filename), key=lambda f: f.stat().st_mtime)
        return found[-1] if found else None
    return None


TEMPLATE_DRAFT_REL = ".legacyleap/fsd-refine/_template/Draft_fsd.md"
PIPELINE_FSD_TEMPLATE = """# Business Functional Specification

**System/Application Name:** {name}
**Document Purpose:** Business Functional Specification
**Analysis Date:** {date}
**Source of Analysis:** Reverse engineering from application source code, component documentation, and assembly specifications
**Scope Exclusions:** This document excludes technical implementation details including programming languages, frameworks, database schemas, system architecture, performance metrics, infrastructure requirements, and deployment specifications
**Intended Audience:** Business managers, product owners, business analysts, compliance officers, end users, stakeholders, operations staff

---

**Executive Overview**

To be written from the application's code.

---

## Business Overview

### What This System Does

![System Overview Diagram](./mermaid_diagram_images/diagram_2_diagram.png){{width=100%}}

### Who Uses It

![User Roles Diagram](./mermaid_diagram_images/diagram_3_diagram.png){{width=100%}}

### Business Value

## Functional Capabilities

### Core Business Functions

![Core Business Functions Diagram](./mermaid_diagram_images/diagram_5_diagram.png){{width=100%}}

### Feature Specifications

![Feature Dependencies Diagram](./mermaid_diagram_images/diagram_6_diagram.png){{width=100%}}

## User Journeys

### Primary User Journeys

### User Actions and Outcomes

## Business Rules and Processes

### Business Logic

### Validation Rules

### Decision Points

![Decision Points Diagram](./mermaid_diagram_images/diagram_11_diagram.png){{width=100%}}

## Data and Information

### Business Data Types

### Information Flow

![Information Flow Diagram](./mermaid_diagram_images/diagram_13_diagram.png){{width=100%}}

## Business Interfaces

### User Interactions

### External Business Connections

![External Systems Integration Diagram](./mermaid_diagram_images/diagram_15_diagram.png){{width=100%}}

## Glossary
"""


def write_template_draft(root: Path) -> Path:
    """The pipeline's FSD skeleton, used as the draft when the workspace has no CLI draft (never published)."""
    path = root / TEMPLATE_DRAFT_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[_-]+", " ", root.name).strip().title() or "Application"
    path.write_text(PIPELINE_FSD_TEMPLATE.format(name=name, date=datetime.now().strftime("%B %d, %Y")), encoding="utf-8")
    return path


def discover_local_draft(root: Path) -> Optional[Path]:
    """Newest CLI draft: the pod-style input file, else the highest published FSD version."""
    pod_style = root / ".legacyleap" / "fsd-input" / "Draft_fsd.md"
    if pod_style.is_file():
        return pod_style
    base = root / "comprehend" / "functional_doc"
    versions = []
    for folder in base.glob("v_*"):
        number = folder.name[2:]
        if not number.isdigit():
            continue
        found = [folder / "Latest_fsd.md"] + sorted(folder.glob("*/Latest_fsd.md"))
        found = [path for path in found if path.is_file()]
        if found:
            versions.append((int(number), found[0]))
    if versions:
        return max(versions)[1]
    plain = base / "Latest_fsd.md"
    return plain if plain.is_file() else None


def discover_local_project_id(root: Path) -> str:
    """The one project folder FSD generation left behind, else the workspace name."""
    scratch = root / ".legacyleap" / "fsd-output"
    names = sorted(p.name for p in scratch.iterdir() if p.is_dir() and not p.name.startswith("app_")) if scratch.is_dir() else []
    name = names[0] if len(names) == 1 else root.name
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.") or "project"


def local_metadata(root: Path) -> dict:
    try:
        data = json.loads((root / ".legacyleap" / "metadata.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def discover_local_source(root: Path) -> str:
    """The legacy source tree, found the way the Java fsd-refine orchestrator finds it."""
    candidates = [local_metadata(root).get("legacy_code", ""), "legacy_code"]
    for candidate in candidates:
        if candidate and (root / candidate).is_dir():
            return str((root / candidate).resolve())
    return ""


def merged_service_mcm(reports: Path, out_path: Path) -> str:
    """A microservices scan writes one model per service (scan_assessment_reports/services/**/meta_cognitive_model.json).
    Join them into one file (parts, assemblies, boundary calls, relationships) so a refine sees the whole system.
    The newest file per service folder wins: re-scans can leave older copies in other folders."""
    newest: dict = {}
    for f in sorted(reports.glob("services/**/meta_cognitive_model.json")):
        try:
            if f.parent.name not in newest or f.stat().st_mtime > newest[f.parent.name].stat().st_mtime:
                newest[f.parent.name] = f
        except OSError:
            continue
    if not newest:
        return ""
    merged: dict = {"nodes": {"parts": [], "assemblies": [], "boundary_calls": []}, "relationships": [],
                    "metadata": {"merged_services": sorted(newest)}, "knowledge_base": [], "views": []}
    seen = set()
    loaded = []
    for service, f in sorted(newest.items()):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        loaded.append(service)
        nodes = data.get("nodes") if isinstance(data.get("nodes"), dict) else {}
        for key in ("parts", "assemblies", "boundary_calls"):
            for item in nodes.get(key) or []:
                if isinstance(item, dict) and (key, item.get("id")) not in seen:
                    seen.add((key, item.get("id")))
                    merged["nodes"][key].append(item)
        merged["relationships"].extend(r for r in data.get("relationships") or [] if isinstance(r, dict))
        meta = data.get("metadata")
        if isinstance(meta, dict) and "project_name" not in merged["metadata"]:
            merged["metadata"].update({k: v for k, v in meta.items() if k != "merged_services"})
    if not loaded:   # no service model survived: an empty join would hide the source extraction
        return ""
    merged["metadata"]["merged_services"] = sorted(loaded)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(merged), encoding="utf-8")
    return str(out_path.resolve())


def discover_local_mcm(root: Path) -> str:
    standard = root / "scan_assessment_reports"
    if (standard / "meta_cognitive_model.json").is_file():
        return str((standard / "meta_cognitive_model.json").resolve())
    # microservices scans write one model per service: join them (outside any work root, which init clears).
    # This comes before metadata.json, which a microservices scan leaves pointing at one service's folder.
    merged = merged_service_mcm(standard, root / ".legacyleap" / "fsd-refine" / "_merged_mcm" / "meta_cognitive_model.json")
    if merged:
        return merged
    # no service model survived the join: never reload one through metadata.json's path, which a microservices scan
    # leaves pointing at one service's folder (PR #102 review); the evidence comes from the source instead
    reports = local_metadata(root).get("scan_assessment_reports") or "scan_assessment_reports"
    path = root / reports / "meta_cognitive_model.json"
    one_service = ("/" + path.resolve().as_posix().split("/scan_assessment_reports/", 1)[-1]).startswith("/services/")
    return str(path.resolve()) if path.is_file() and not one_service else ""


def cmd_resolve_input(args) -> int:
    """Turn whatever the caller typed into init arguments, filling gaps from the workspace."""
    root = Path(args.root).resolve()
    values = parse_raw_arguments(args.raw or "")
    sources: Dict[str, str] = {key: "arguments" for key in values}
    if values.get("input"):
        given = Path(values["input"]).expanduser()
        given = given if given.is_absolute() else root / given
        found = draft_in(given, "Latest_fsd.md") if given.is_dir() else given
        values["input"] = str(found or given)
    if not values.get("input"):
        draft = discover_local_draft(root)
        if draft is not None:
            values["input"] = str(draft)
            sources["input"] = "found in workspace"
    if not values.get("output"):
        draft = Path(values["input"]) if values.get("input") else None
        values["output"] = str(refine_output_for(root, draft, "functional_doc", "Latest_fsd.md"))
        sources["output"] = "beside the draft (v<n+1>_refine)"
    if not values.get("project_id"):
        values["project_id"] = discover_local_project_id(root)
        sources["project_id"] = "workspace"
    if not values.get("application_id"):
        # the MCP tools need the scan's indexed application id, which is not the project id
        meta = local_metadata(root)
        found = next((str(meta[k]) for k in ("application_id", "app_id") if meta.get(k)), "")
        if found:
            values["application_id"] = found
            sources["application_id"] = ".legacyleap/metadata.json"
    if not values.get("input") and discover_local_source(root):
        values["input"] = str(write_template_draft(root))
        values["template_draft"] = "yes"
        sources["input"] = "pipeline template (no CLI draft in the workspace; the FSD is written from the code)"
    if not values.get("input") or not Path(values["input"]).is_file():
        raise Failure(
            "no FSD draft to refine. Looked for .legacyleap/fsd-input/Draft_fsd.md and "
            "comprehend/functional_doc/v_<n>/[*/]Latest_fsd.md under "
            f"{root}. Run the fsd command first, or pass input=<path to the draft>.",
            2,
        )
    for key, finder in (("source", discover_local_source), ("mcm", discover_local_mcm)):
        if not values.get(key):
            found = finder(root)
            if found:
                values[key] = found
                sources[key] = "found in workspace"
    keep = ("project_id", "application_id", "input", "output", "threshold", "max_iterations", "source", "mcm", "template_draft")
    emit({**{key: values[key] for key in keep if values.get(key)}, "sources": sources})
    return 0


# ---------------------------------------------------------------- parallel writers
#
# One writer is output-bound: time ~ output tokens / stream rate. Above V3_WRITER_WORDS planned words the
# parts are split into contiguous groups, one writer per group, all in parallel; the round then takes as
# long as the largest group, so the groups are cut to minimise it.


def linear_partition(weights: List[float], k: int) -> List[int]:
    """Cut points that split `weights` into k contiguous groups minimising the largest group sum.

    Dynamic programme over (units, parts); O(k * n^2), and n is the number of parts (tens).
    A writing round's wall time is the largest group's work, so this minimises the round's time.
    """
    n = len(weights)
    k = max(1, min(k, n))
    prefix = [0.0]
    for w in weights:
        prefix.append(prefix[-1] + w)
    INF = float("inf")
    best = [[INF] * (n + 1) for _ in range(k + 1)]
    cut = [[0] * (n + 1) for _ in range(k + 1)]
    best[0][0] = 0.0
    for j in range(1, k + 1):
        for i in range(1, n + 1):
            for m in range(j - 1, i):
                cost = max(best[j - 1][m], prefix[i] - prefix[m])
                if cost < best[j][i]:
                    best[j][i], cut[j][i] = cost, m
    cuts, i = [], n
    for j in range(k, 0, -1):
        cuts.append(i)
        i = cut[j][i]
    return sorted(cuts)  # end index (exclusive) of each group


def cmd_repeats(args) -> int:
    text = Path(args.file).read_text(encoding="utf-8")
    plan = repeat_plan(text)
    emit({"statements": len(statements(text)), "groups": len(plan),
          "repeats": sum(len(item["shrink"]) for item in plan), "plan": repeats_for_brief(plan, args.limit)})
    return 0


# ================================================================ v3: fact base -> plan -> write -> gate -> judge -> fix
#
# Why (measured on hotel_reservation_php, 12 Nov 2026). Patching a CLI draft that scores ~2.5 touches nearly every
# block: the editor spent 53 sequential calls, 85K output tokens and 12.8 minutes copying old text into edit
# calls, and corrections written "everywhere" multiplied repetition (18 -> 105 repeated statements). v3 follows
# grounded long-form generation (research -> outline -> write, as in STORM) and industry reverse-engineering
# pipelines (a structured intermediate representation with code references, then synthesis):
#   * the evidence pack is the fact base (language-neutral: functions, roles, journeys, rules, records, screens,
#     messages, connections, limitations), with stable ids;
#   * a script plans one home section per fact, the names to use, and what each dead diagram should show;
#   * one writer writes the document from the plan, part by part (whole parts, never patches of the draft);
#     several writers in parallel only when the document is larger than one writer handles well;
#   * a deterministic gate checks skeleton, diagrams, code-speak, messages, pointers and repetition;
#   * the unchanged judges score it; a fixer patches only what they found (search/replace for a few changes,
#     a part rewrite for many); their corrections are kept as errata so later rounds keep them;
#   * `step` drives everything: the orchestrator only launches the tasks it prints.

V3_DEFAULT_MAX_ITERATIONS = 1  # one written version; the fix round (max_iterations=2) cost ~25 min / ~$7 on hotel_java_mono
                               # for no F1 gain (v1 0.775, v2 0.767; java lang-lab v1 0.841, v3 0.824)
V3_WRITER_WORDS = 6000   # one writer per this many planned words, in parallel (a monolith FSD: ~15K words, 3 writers)
CORRECTNESS_WORDS_PER_SHARD = 3500  # one claim checker per this many words, checking in parallel
CORRECTNESS_MAX_SHARDS = 3
V3_SERVICE_MAX_WORDS = 4500  # per service in microservices mode (unbounded, the services ran ~7,500 words each)
V3_EVIDENCE_ATTEMPTS = 3  # collections; the last one is lean (written first from the scan model, enriched after)
# Parallel writers: each checks and repairs only the errors routed to its parts (errors_for_parts), so no two
# writers add the same missing message or diagram.
V3_MAX_WRITERS = 3
# Writer and judge budgets (Tasks 12, 13): options of `start` (`max_writers=2`), stored in state["v3"]["config"]; an option
# not given takes its default from the project's size (code lines), stored in state["v3"]["size_profile"]. `small` is the
# constants above, so a run started before these options (no config, no size profile) keeps today's values. `claims` is
# per claim checker of a split document (a checker has 150 steps); `gaps` caps the quality judge's list.
V3_OPTION_NAMES = ("writer_words", "max_writers", "shard_words", "max_shards", "claims", "gaps")
V3_MAX_WRITERS_LIMIT = 8
# max_words_ratio (no option): the plan's document target is at most the draft's words times this (plan_word_cap).
# 2.0 everywhere: at 1.3 the VB.NET 500 refine lost 6.6 recall points against the uncapped plan (Dec 9).
# v0_items_per_shard and v0_max_shards (no options): the draft items one reconciler checks, and the most reconcilers
# (v0_shards). Reconcilers run on a cheap model, so more small ones beat a few big ones: a big shard on a medium
# codebase reads enough code to fill the context, and after the context is compacted the agent stops unfinished.
# The constants are the small profile's, the defaults of a run without a size profile.
V0_ITEMS_PER_SHARD = 45
V0_MAX_SHARDS = 6
V0_RETRY_MIN_CHUNK = 10   # the retry relaunches a shard's missing ids in chunks of half a shard, at least this many
V3_SIZE_ONLY = ("v0_items_per_shard", "v0_max_shards")
V3_SIZE_DEFAULTS = {
    "tiny": {"writer_words": 9000, "max_writers": 1, "shard_words": 3500, "max_shards": 2, "claims": 20, "gaps": 25,
             "max_words_ratio": 2.0, "v0_items_per_shard": 60, "v0_max_shards": 8},
    "small": {"writer_words": V3_WRITER_WORDS, "max_writers": V3_MAX_WRITERS, "shard_words": CORRECTNESS_WORDS_PER_SHARD,
              "max_shards": CORRECTNESS_MAX_SHARDS, "claims": 15, "gaps": 25, "max_words_ratio": 2.0,
              "v0_items_per_shard": V0_ITEMS_PER_SHARD, "v0_max_shards": V0_MAX_SHARDS},
    "medium": {"writer_words": 4000, "max_writers": 5, "shard_words": 3000, "max_shards": 4, "claims": 20, "gaps": 40,
               "max_words_ratio": 2.0, "v0_items_per_shard": 25, "v0_max_shards": 12},
    "large": {"writer_words": 4000, "max_writers": 8, "shard_words": 3000, "max_shards": 5, "claims": 25, "gaps": 50,
              "max_words_ratio": 2.0, "v0_items_per_shard": 20, "v0_max_shards": 16},
}
V3_MAX_WORDS_MIN = 3000   # the cap never goes below this: a short draft is no measure of what the code holds
V3_SIZE_LINES = (("tiny", 1000), ("small", 3000), ("medium", 20000))   # under this many code lines; above them all: large


def size_profile(profile: dict) -> str:
    """tiny, small, medium or large, from the source profile's code lines; a profile without them (old state) is small."""
    lines = (profile or {}).get("code_lines")
    if not isinstance(lines, int) or isinstance(lines, bool):
        return "small"
    return next((name for name, limit in V3_SIZE_LINES if lines < limit), "large")


def run_size_profile(state: dict) -> str:
    """The size profile of a run's source, read from its source_profile.json (small when there is none)."""
    path = inputs_of(state).get("source_profile")
    try:
        return size_profile(read_json(Path(path))) if path and Path(path).is_file() else "small"
    except (OSError, ValueError):
        return "small"


def parse_v3_options(raw: Dict[str, str]) -> Dict[str, int]:
    """The budget options given to `start`; raises Failure naming the first invalid one."""
    config: Dict[str, int] = {}
    for name in V3_OPTION_NAMES:
        if name not in raw:
            continue
        value = str(raw[name]).strip()
        limit = V3_MAX_WRITERS_LIMIT if name == "max_writers" else None
        if not re.fullmatch(r"\d+", value) or int(value) < 1 or (limit and int(value) > limit):
            raise Failure(f"{name} must be a whole number of at least 1" + (f" and at most {limit}" if limit else ""))
        config[name] = int(value)
    return config


def v3_config(state: dict) -> dict:
    """The run's writer, judge and reconciler budgets: explicit options first, then the size profile's defaults (small
    when absent); the reconcilers' shard size and count (V3_SIZE_ONLY) always come from the size profile."""
    v3 = state.get("v3") or {}
    defaults = V3_SIZE_DEFAULTS.get(str(v3.get("size_profile") or "small"), V3_SIZE_DEFAULTS["small"])
    given = v3.get("config") or {}
    config = {name: int(given[name]) if name in given else defaults[name] for name in V3_OPTION_NAMES}
    config.update((name, defaults[name]) for name in V3_SIZE_ONLY)
    return config


def plan_word_cap(state: dict, draft_words: int) -> int:
    """The most words the plan targets: the draft's words times the size profile's max_words_ratio, at least
    V3_MAX_WORDS_MIN. 0 (no cap) without a real draft (a template run, or a draft with no sections to plan into)."""
    if state.get("template_draft") or not draft_words:
        return 0
    size = str((state.get("v3") or {}).get("size_profile") or "small")
    ratio = V3_SIZE_DEFAULTS.get(size, V3_SIZE_DEFAULTS["small"])["max_words_ratio"]
    return max(int(ratio * draft_words), V3_MAX_WORDS_MIN)


def writer_words(state: dict) -> int:
    """Planned words one writer handles well: above it the document gets more writers, and a `##` section above it
    is cut into one part per `###` subsection (build_plan). An option or the size profile sets it (v3_config)."""
    return v3_config(state)["writer_words"]


def writer_groups(plan: dict, state: dict) -> List[List[int]]:
    """The part indexes of each parallel writer: contiguous runs of parts cut to minimise the largest run's words."""
    parts = plan["parts"]
    writers = max(1, min(v3_config(state)["max_writers"], len(parts) - 1, -(-plan["target_words"] // max(1, writer_words(state)))))
    if writers == 1:
        return [[p["index"] for p in parts]]
    groups, begin = [], 0
    for end in linear_partition([p["target_words"] for p in parts], writers):
        groups.append([parts[i]["index"] for i in range(begin, end)])
        begin = end
    return groups


V3_MAX_NODES = 9
V3_MIN_WORDS_RATIO = 0.55
V3_REPEAT_WARN = 6
V3_REPEAT_ERROR = 12
V3_SCRIPT = "python3 .legacyleap/scripts/leap-os/universal-fsd-refine/universal-fsd-refine-utils.py"
EVIDENCE_AGENT = "universal-fsd-evidence-collector"
CORRECTNESS_AGENT = "universal-fsd-correctness-evaluator"
QUALITY_AGENT = "universal-fsd-quality-evaluator"
WRITER_AGENT = "universal-fsd-writer"
V0_RECONCILER_AGENT = "universal-fsd-v0-reconciler"

SECTION_GUIDE = {  # the pipeline / golden FSD format: prose and bullets with bold inline labels, never tables
    "business overview": "One or two sentences that introduce the subsections; nothing else.",
    "what this system does": "4-5 paragraphs: the business purpose and setting (who operates it and for what kind of organisation, taken from the role facts); the business functions it covers (one sentence each, by name); the core business records the functions work on, in one sentence naming them all with their count (Business Data Types describes each one; do not describe them here); what it handles and, each in its own sentence, what it does not handle (stated here once; the opening only names it); then the known limitations when they are placed here, each as its own sentence about what people cannot do or what could go wrong.",
    "what this service does": "3-4 paragraphs: what this service is for in the whole system; what it owns and decides, each in its own sentence; which other services it calls or is called by and for what (by their names), each in its own sentence; how people reach it (through the application's screens and the gateway); then what it does not handle, each in its own sentence.",
    "who uses it": "One paragraph per role, starting with the role in bold (`**Administrator**`): its responsibility, then one sentence per action the role may take and one sentence per action it is refused (with what it gets instead), each from the role facts and access rules, then what it sees after signing in: its home page (the counts or lists on it) and the menu entries it may open, and the page it is shown when it opens something it may not use (for example an access-denied page). Say when a party (for example a customer or visitor) never signs in. Give a role's on-screen label (for example ADMIN) once here; everywhere else use the role name. No message texts.",
    "business value": "3 to 6 themes, each a paragraph starting with the theme in bold (`**Operational Efficiency**`, `**Data Accuracy**`, `**Accountability**`, `**Risk Reduction**` ...): 2-4 sentences, each naming the capability that delivers the value. No invented figures, rules, limits or messages.",
    "functional capabilities": "One or two sentences that introduce the subsections.",
    "core business functions": "One paragraph per business function, starting with its name in bold: its purpose, who uses it, what it produces or changes and which journeys carry it, one sentence each. No field limits and no message texts.",
    "feature specifications": "One paragraph per user action, starting with its name in bold: who may use it (from the role facts and access rules), then one sentence per piece of information entered (business name and what is required of it, briefly), the checks applied in plain words, the result on success, and what is stored or changed. Exact limits and messages belong to Validation Rules and Business Logic; name them here in a few words.",
    "user journeys": "One or two sentences that introduce the subsections.",
    "primary user journeys": "One block per journey, starting with its name in bold: the actor and the trigger (one sentence each), numbered steps (one action or check per step, one sentence of at least 12 words, with its concrete limits), then 'Decisions:' as bullets, one sentence each (`- **<condition>** - When <condition>, the system <outcome> and shows \"<exact message>\".`), then the outcome in one sentence. Each planned diagram goes right after its journey's steps.",
    "user actions and outcomes": "Bullets, one per action: `- **<Action>** - <who may do it>; <the screen it starts from and the screen it ends on>.` Feature Specifications states what each action checks and stores: do not repeat its sentences here. Take who may do it from the role facts and access rules; when they name nobody, leave it out. Name refusals by their rule, without message texts.",
    "business rules and processes": "One or two sentences that introduce the subsections.",
    "business logic": "Bullets, one rule and one sentence each: `- **<Rule name>** - <actor or subject>, <condition>, <the concrete values>, <outcome>.` When a message is shown, give it its own bullet right after: `- **Message for <situation>** - The system shows \"<exact message>\" when <situation>.` Give every allowed value of a choice (each payment method, each status), state a charge as its rate applied to its base (for example 10% of the subtotal), and for a rule against overlapping use of the same item state both what is refused and what is still allowed (a later period that does not overlap).",
    "validation rules": "Bullets, one checked input and one sentence each: `- **<Information> (<constraints>)** - <the information> must <what is required, with the exact limits>.` Then the message in its own bullet: `- **Message for <situation>** - The system shows \"<exact message>\" when <situation>.` Then, per form, one bullet naming the fields it requires before it can be saved.",
    "message text": "Bullets, one per message and situation: the exact message in double quotes, then when it is shown.",
    "decision points": "Only the 3-6 decisions that route the whole process (for example: signed in or not, which role, may this action go ahead), each a short paragraph starting with the decision in bold: the question, then one sentence per path. Never list individual input checks or messages again. Then the planned diagram.",
    "data and information": "One or two sentences that introduce the subsections.",
    "business data types": "One paragraph per business record, starting with its name in bold: its purpose, the information it holds (business names, one sentence listing every field it keeps, its identifier and any protected password included, then one sentence per field that has allowed values or a rule, giving every allowed value), its statuses with the starting status of a new record and what changes each one, and the reference values the product ships with (for example categories, price plans, payment methods, sample users).",
    "information flow": "One numbered flow per business process the facts or the draft describe (for example placing an order, closing an account, billing, recording a payment), each starting with the process name in bold and 3-7 stages: what information people enter, where it is kept, and what is shown back to whom, one sentence per stage. Name checks only in general ('the details are checked'); no limits, messages or storage technology. Then the planned diagram, matching the numbered stages.",
    "business interfaces": "One or two sentences that introduce the subsections.",
    "user interactions": "One paragraph per screen, starting with the screen name (from Names) in bold. Cover every screen in the facts, including the sign-in page, each role's home page (the counts and links on it), the access-denied and error pages, and printable outputs (a bill, an invoice, a receipt). For each: who sees it and where it is reached from (which page or menu leads there), what it shows (for a list or search screen: the search inputs, the result columns and the filters), the information it asks for (every field, saying which are required), what can be done there (on a detail view, every action), what the person sees after a save (the page they return to and the confirmation shown), how errors are shown (for example a message on the form after it reloads), and in one sentence the limits the form itself applies. Say when an area is set apart for administrators. Leave out what every page shares or what only decorates it: the top bar, clocks, the menu itself, page layout and positions (left, right), page headings, taglines and help text. Give this behaviour only when the facts give it, in business words: no code names, request methods or addresses.",
    "external business connections": "One paragraph per connection, starting with its name in bold: what it is, what flows in or out, and when. When the system connects to nothing outside itself, say so in one or two sentences (its own records are kept by the system itself).",
    "known limitations": "Bullets: each limitation as what people cannot do, or what could go wrong for the business, in plain words (no attack or technique names); one limitation per bullet.",
    "glossary": "Bullets grouped under bold category labels (roles and parties, records, statuses, prices and charges, payments, other business terms): `- **<Term>** - <one or two sentences of business definition with its concrete values>. Related terms: <terms>.` Define every term listed under Terms: each role with its on-screen label, each record, each status value as its own term under the label the screens show (for example PARTIALLY_PAID, then its plain name; what it means and what moves a record into it and out of it), each rate plan, charge and payment state, and the reference values the product ships with. Screens, buttons and message texts are not terms.",
}
GENERIC_GUIDE = "Describe this topic for business readers, using only the facts placed here."

DIAGRAM_SPECS = {  # what a diagram in this kind of section should show (any application)
    "what this system does": "the people on the left, the business functions in the middle, the records kept on the right; no technology",
    "who uses it": "each role joined to the things it may do (and, dashed, what it is refused); roles only",
    "core business functions": "each business function joined to what it produces or changes (records, confirmations, lists); no roles, so it differs from the roles diagram",
    "feature specifications": "the order in which one person's actions really happen (for example sign in before any other action); no invented dependencies",
    "decision points": "one branch per action from a common start; on each branch only the decisions that action really passes, in order; decisions of different actions never chained together",
    "information flow": "one node per numbered step, in the same order, naming the information and the records",
    "external business connections": "the system and each connection with what flows each way",
    "business data types": "the records and how they relate (who creates which record)",
    "primary user journeys": "the steps and decisions of the journey it follows, in order, with the same names",
}

HOME_BY_TYPE = {
    "function": "core business functions", "role": "who uses it", "journey": "primary user journeys",
    "action": "feature specifications", "entity": "business data types", "screen": "user interactions",
    "integration": "external business connections", "job": "business logic", "nav": "user interactions",
    "limitation": "what this system does",
}
RULE_HOME = {"validation": "validation rules", "scope": "what this system does"}
HOME_FALLBACKS = {
    "core business functions": ["feature specifications", "what this system does", "functional capabilities"],
    "feature specifications": ["core business functions", "user actions and outcomes", "user interactions"],
    "primary user journeys": ["user journeys", "user actions and outcomes"],
    "validation rules": ["business logic", "business rules and processes", "decision points"],
    "business logic": ["business rules and processes", "validation rules", "decision points"],
    "who uses it": ["business overview", "what this system does"],
    "business data types": ["data and information", "information flow"],
    "user interactions": ["business interfaces", "feature specifications"],
    "external business connections": ["business interfaces", "information flow", "data and information"],
    "what this system does": ["what this service does", "business overview"],
}
# SF-182: the golden glossary defines every role (with its on-screen label), record, status value and shipped value in
# 1,500-3,000 words, so the glossary gets words per term; the opening states audience, scope and exclusions; and the
# draft-word cap never squeezes a section below a share of the document (the cap cut the opening to 60 words and
# Data and Interfaces to a few hundred while journeys and rules kept thousands)
GLOSSARY_TERM_WORDS = 30
OPENING_MIN_WORDS = 250
SECTION_MIN_SHARE = 0.05
FLOOR_MAX_SHARE = 0.85   # floors take at most this share of the room; the rest goes by the planned targets
FACT_WORDS = {"narrative": 40, "journey": 360, "rule": 95, "function": 120, "role": 150, "entity": 200, "screen": 180,
              "action": 130, "integration": 80, "job": 110, "limitation": 45, "nav": 20}
INVENTORY_WORDS = {"role": 45, "job": 50, "nav": 20, "unlinked": 60}   # an inventory item the collector did not describe
GLOSSARY_ROLE_LIMIT = 15   # roles the glossary defines: more (a long role list read from the code) stay in Who Uses It

RULE_KINDS = ("validation", "access", "state", "calculation", "time", "display", "scope", "other")
RULE_KIND_PATTERNS = (  # order matters: input checks, then what is out of scope, ... (access is decided first, by role names)
    ("validation", re.compile(r"(?i)\b(?:must|is required|are required|at most|at least|characters?|format|length|pattern"
                              r"|or later|in the past|already exists|duplicate|unique|invalid)\b")),
    ("scope", re.compile(r"(?i)\b(?:holds? no|has no|does not (?:hold|store|support|offer|keep)|not supported"
                         r"|no (?:prices?|payments?|tax(?:es)?|pricing))\b")),
    ("calculation", re.compile(r"(?i)\b(?:total|sum|tax|discount|fee|interest|price|rate|amount|percent|calculat\w+)\b")),
    ("time", re.compile(r"(?i)\b(?:hours?|minutes?|seconds?|days?|expire[sd]?|lifetime|timeout|deadline)\b")),
    ("state", re.compile(r"(?i)\b(?:status|lifecycle|cancel\w*|approv\w*|reject\w*|clos\w+|availab\w+)\b")),
    ("display", re.compile(r"(?i)\b(?:shows?|shown|displays?|lists?|pages?|buttons?|newest|sorted)\b")),
)
ACCESS_RE = re.compile(r"(?i)\b(?:access required|permission|not allowed|forbidden|unauthori[sz]ed)\b")
ONLY_RE = re.compile(r"(?i)(?:\bonly\b|-only\b)")
TECHNICAL_MODULE_RE = re.compile(
    r"(?i)\b(?:escap\w*|encod\w*|controller|router|routing|dispatch\w*|data ?store|database|persistence|repositor\w*"
    r"|config\w*|settings|sessions?|cache|logging|logger|util\w*|helpers?|framework|bootstrap|middleware"
    r"|infrastructure|templat\w*|render\w*|notices?|flash)\b"
)
ANALYSIS_NOTE_RE = re.compile(r"(?i)\b(?:MCP|mcm_\w+|evidence|inspected|could not (?:read|open|inspect|determine)"
                              r"|binary file|no access|digest)\b")
SINGLE_QUOTED_RE = re.compile(r"(?:(?<=[\s(:])|^)'([^'\n]{3,200})'(?=[\s.,;:)]|$)")
DOUBLE_QUOTED_TEXT_RE = re.compile(r"[\"“]([^\"”\n]{3,200})[\"”]")
IMAGE_ALT_RE = re.compile(r"!\[([^\]]*)\]\(")
STATUS_WORD_RE = re.compile(r"\b[A-Z][A-Z_]{2,}\b")


def run_cmd(handler, **kwargs) -> Tuple[int, dict]:
    """Call one of the cmd_* handlers in process and return (exit code, its JSON output)."""
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            code = handler(argparse.Namespace(**kwargs))
    except Failure as exc:
        return exc.code, {"error": str(exc)}
    out = buffer.getvalue()
    start = out.find("{")
    if start < 0:
        return code, {"text": out.strip()}
    try:
        payload, _ = json.JSONDecoder().raw_decode(out[start:])
    except json.JSONDecodeError:
        payload = {"text": out.strip()}
    return code, payload


def _txt(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "; ".join(t for t in (_txt(v) for v in value) if t)
    if isinstance(value, dict):
        return "; ".join(f"{k}: {t}" for k, t in ((k, _txt(v)) for k, v in value.items()) if t)
    return str(value)


def rule_kind(rule: dict, roles: Optional[List[str]] = None) -> str:
    """The collector's `kind`, else: access when the rule limits an action to one of the app's own roles
    (names from the evidence, so any language and any role vocabulary works), else the first pattern that fits."""
    kind = str(rule.get("kind", "")).lower().strip()
    text = f"{rule.get('name', '')}. {rule.get('statement', '')}"
    if kind in RULE_KINDS:
        if kind in ("time", "state", "other") and RULE_KIND_PATTERNS[0][1].search(text) and quoted_messages(text):
            return "validation"  # an input check that refuses with a message belongs in Validation Rules
        return kind
    role_words = {w for name in (roles or []) for w in re.findall(r"[A-Za-z]{3,}", name) if w.lower() not in REPEAT_STOPWORDS}
    if ACCESS_RE.search(text) or (ONLY_RE.search(text) and any(re.search(rf"(?i)\b{re.escape(w)}\b", text) for w in role_words)
                                  and not re.search(r"(?i)\bonly (?:if|when|a |an |the )", text)):
        return "access"
    for kind, pattern in RULE_KIND_PATTERNS:
        if pattern.search(text):
            return kind
    return "other"


def quoted_messages(text: str) -> List[str]:
    found = [m.strip() for m in DOUBLE_QUOTED_TEXT_RE.findall(text or "")]
    found += [m.strip() for m in SINGLE_QUOTED_RE.findall(text or "")]
    return [m for m in found if len(m) >= 3]


# entry-point kinds (from the collector's list) that are pages or screens people use, not actions behind them
PAGE_ENTRY_KINDS = ("page", "form", "screen", "cli")


def is_page_entry(x: dict) -> bool:
    """A user-facing page or window: page, screen, cli, or a desktop form (WinForms, VB, Delphi). A web form's
    submit handler (POST, PUT, DELETE) is the action behind a page, not another screen."""
    kind = _txt(x.get("kind")).lower()
    if kind not in PAGE_ENTRY_KINDS:
        return False
    return not (kind == "form" and _txt(x.get("method")).upper() in ("POST", "PUT", "PATCH", "DELETE"))


# A message text that describes what the code passes through instead of quoting fixed wording
DYNAMIC_MESSAGE_RE = re.compile(r"(?i)\(\s*shown as[- ]is|\bany text\b\s*\)|^\s*(?:the\s+)?(?:message\s+)?text of the (?:exception|error)"
                                r"|^\s*(?:the\s+)?(?:exception|error)(?:'s)?\s+(?:own\s+)?message\s*\.?\s*$|^\s*<[^<>]+>\s*$")


def build_facts(evidence: dict, layouts: bool = True) -> List[dict]:
    """The fact base: every evidence item with a stable id, a type, a name and its full text. Without `layouts` (a
    service's FSD, kept at the level of its business responsibilities) screens leave out fields, columns and filters."""
    facts: List[dict] = []

    def add(prefix: str, ftype: str, name: str, body: str, ref, **extra) -> dict:
        n = sum(1 for f in facts if f["type"] == ftype) + 1
        fact = {"id": f"{prefix}{n:02d}", "type": ftype, "name": (name or f"{ftype} {n}").strip(),
                "body": body.strip(), "ref": _txt(ref), **extra}
        facts.append(fact)
        return fact

    functions = [x for x in evidence.get("business_functions") or [] if isinstance(x, dict)]
    if functions:
        for x in functions:
            body = "; ".join(t for t in (
                _txt(x.get("purpose")), ("who: " + _txt(x.get("actors"))) if x.get("actors") else "",
                ("journeys: " + _txt(x.get("journeys"))) if x.get("journeys") else "") if t)
            add("F", "function", _txt(x.get("name")), body, x.get("ref"))
    else:  # older evidence: business-facing modules only (technical components are not business functions)
        for x in evidence.get("modules") or []:
            if isinstance(x, dict) and not TECHNICAL_MODULE_RE.search(_txt(x.get("name"))):
                add("F", "function", _txt(x.get("name")), _txt(x.get("role")), x.get("ref"))
    for x in evidence.get("user_roles") or []:
        if isinstance(x, dict):
            body = "; ".join(t for t in (_txt(x.get("capabilities")),
                                         *((f"{k}: " + _txt(x.get(k))) for k in ("home", "menu", "refused") if x.get(k))) if t)
            add("U", "role", _txt(x.get("name")), body, x.get("ref"))
    for x in evidence.get("journeys") or []:
        if not isinstance(x, dict):
            continue
        steps = [s for s in (x.get("steps") or []) if _txt(s)]
        decisions = [d for d in (x.get("decisions") or []) if isinstance(d, dict)]
        lines = [f"Actor: {_txt(x.get('actor'))}", f"Trigger: {_txt(x.get('trigger'))}"]
        lines += [f"Step {i}: {_txt(s)}" for i, s in enumerate(steps, 1)]
        for d in decisions:
            message = _txt(d.get("message"))
            lines.append(f"Decision: if {_txt(d.get('condition'))} -> {_txt(d.get('outcome'))}"
                         + (f' (message: "{message}")' if message else ""))
        lines.append(f"Outcome: {_txt(x.get('outcome'))}")
        add("J", "journey", _txt(x.get("name")), "\n".join(lines), x.get("ref"),
            messages=[_txt(d.get("message")) for d in decisions if _txt(d.get("message"))])
    # with no screens collected, the user-facing pages among the entry points are the screens (H8): they become
    # screen facts named by their purpose, and are not also action facts
    screens = [x for x in evidence.get("screens") or [] if isinstance(x, dict)]
    pages = [] if screens else [x for x in evidence.get("entry_points") or []
                                if isinstance(x, dict) and is_page_entry(x)]
    seen_pages: set = set()   # GET /book and a second route to the same page are one screen
    pages = [x for x in pages if not (normalize(_txt(x.get("purpose")) or _txt(x.get("name"))) in seen_pages
                                      or seen_pages.add(normalize(_txt(x.get("purpose")) or _txt(x.get("name")))))]
    for x in evidence.get("entry_points") or []:
        if not isinstance(x, dict) or any(x is page for page in pages):
            continue
        name = _txt(x.get("purpose")) or _txt(x.get("name"))
        body = "; ".join(t for t in (("who: " + _txt(x.get("auth"))) if x.get("auth") else "",
                                     ("kind: " + _txt(x.get("kind"))) if x.get("kind") else "") if t)
        add("A", "action", name, body, x.get("ref"))
    role_names = [_txt(r.get("name")) for r in evidence.get("user_roles") or [] if isinstance(r, dict)]
    for x in evidence.get("business_rules") or []:
        if isinstance(x, dict):
            statement = _txt(x.get("statement"))
            add("R", "rule", _txt(x.get("name")), statement, x.get("ref"), kind=rule_kind(x, role_names),
                messages=quoted_messages(statement))
    for x in evidence.get("entities") or []:
        if isinstance(x, dict):
            body = "; ".join(t for t in (
                _txt(x.get("purpose")),
                ("key information (code names, write them in business words): " + _txt(x.get("key_fields"))) if x.get("key_fields") else "",
                ("identifier: " + _txt(x.get("identifier"))) if x.get("identifier") else "",
                ("lifecycle: " + _txt(x.get("lifecycle"))) if x.get("lifecycle") else "",
                ("starting status: " + _txt(x.get("initial_status"))) if x.get("initial_status") else "",
                ("reference values shipped: " + _txt(x.get("reference_values"))) if x.get("reference_values") else "") if t)
            add("E", "entity", _txt(x.get("name")), body, x.get("ref"))
    for x in screens:
        body = "; ".join(t for t in (("who: " + _txt(x.get("who"))) if x.get("who") else "",
                                     ("shows: " + _txt(x.get("shows"))) if x.get("shows") else "",
                                     ("actions: " + _txt(x.get("actions"))) if x.get("actions") else "",
                                     ("limits: " + _txt(x.get("limits"))) if x.get("limits") else "",
                                     *((f"{k}: " + _txt(x.get(k))) for k in ("fields", "columns", "filters") if layouts and x.get(k))) if t)
        add("S", "screen", _txt(x.get("name")), body, x.get("ref"))
    for x in pages:
        add("S", "screen", _txt(x.get("purpose")) or _txt(x.get("name")),
            ("who: " + _txt(x.get("auth"))) if x.get("auth") else "", x.get("ref"))
    for x in evidence.get("integrations") or []:
        if isinstance(x, dict):
            body = "; ".join(t for t in (_txt(x.get("purpose")), ("kind: " + _txt(x.get("kind"))) if x.get("kind") else "",
                                         ("direction: " + _txt(x.get("direction"))) if x.get("direction") else "") if t)
            add("I", "integration", _txt(x.get("name")), body, x.get("ref"))
    for x in evidence.get("jobs") or []:
        if isinstance(x, dict):
            body = "; ".join(t for t in (_txt(x.get("purpose")), ("trigger: " + _txt(x.get("trigger"))) if x.get("trigger") else "") if t)
            add("B", "job", _txt(x.get("name")), body, x.get("ref"))
    for x in evidence.get("gaps") or []:
        text = _txt(x if not isinstance(x, dict) else (x.get("statement") or x.get("text") or x.get("description") or x))
        if text and not ANALYSIS_NOTE_RE.search(text):
            add("L", "limitation", text.split(";")[0][:80], text, "")
    # the message catalogue: the collector's verified list, else every quoted message in the facts above
    catalogue = [x for x in evidence.get("messages") or [] if isinstance(x, dict) and _txt(x.get("text"))]
    seen = set()
    if catalogue:
        for x in catalogue:
            text = _txt(x.get("text"))
            if normalize(text) in seen:
                continue
            seen.add(normalize(text))
            if DYNAMIC_MESSAGE_RE.search(text):
                # a description of text the code passes through (an exception's own message), not words a user
                # sees: quoting it published "Message text of the exception (shown as-is, any text)" (AT-Notepad)
                when = _txt(x.get("shown_when"))
                add("R", "rule", "Error text shown as raised",
                    ("When " + when.rstrip(".") + ", the" if when else "The") + " system shows the error's own text; "
                    "the code holds no fixed wording for it", x.get("ref"), kind="other", derived=True)
                continue
            add("M", "message", text, "; ".join(t for t in (("shown when: " + _txt(x.get("shown_when"))) if x.get("shown_when") else "",
                                                            ("kind: " + _txt(x.get("kind"))) if x.get("kind") else "") if t),
                x.get("ref"), text=text)
    else:
        for fact in list(facts):
            for text in fact.get("messages", []):
                if normalize(text) not in seen:
                    seen.add(normalize(text))
                    add("M", "message", text, f"appears in {fact['id']} {fact['name']}", fact.get("ref"), text=text)
    # every refusal the user can see belongs to a named rule: a message no rule quotes is attached to the rule it
    # matches best (so that rule states it exactly); a refusal no rule covers (for example an expired sign-in on
    # several actions) becomes a rule of its own
    rules = [f for f in facts if f["type"] == "rule"]
    refusal_re = re.compile(r"(?i)\b(error|refus|reject|denied|expired|required|invalid|not found|must|only|cannot|not allowed)\b")
    for message in [f for f in facts if f["type"] == "message"]:
        holder = next((r for r in rules if normalize(message["text"]) in normalize(r["body"])), None)
        if holder is not None:
            if message["text"] not in holder.setdefault("messages", []):
                holder["messages"].append(message["text"])
            continue
        situations = "; ".join(dict.fromkeys(_txt(x.get("shown_when")) for x in catalogue
                                             if _txt(x.get("text")) == message["text"])) or message["body"]
        if not refusal_re.search(message["text"] + " " + message["body"]) or re.search(r"(?i)kind: (confirmation|empty|notice)", message["body"]):
            continue  # confirmations and empty-list texts are told by their journey, not by a rule
        probe = _bag(message["text"])
        best = max(rules, key=lambda r: len(probe & _bag(r["name"] + " " + r["body"])), default=None)
        if best is not None and probe and len(probe & _bag(best["name"] + " " + best["body"])) >= 0.4 * len(probe):
            best["body"] += f' Message shown: "{message["text"]}" ({situations}).'
            best.setdefault("messages", []).append(message["text"])
        else:
            body = f'When {situations}, the system refuses and shows "{message["text"]}".'
            rules.append(add("R", "rule", f'Refusal: {message["text"][:60]}', body, message.get("ref"),
                             kind=rule_kind({"statement": body}, role_names), messages=[message["text"]], derived=True))
    for rule in rules:  # with its messages attached, an input check is a validation rule
        if rule.get("kind") in ("time", "state", "other") and RULE_KIND_PATTERNS[0][1].search(rule["body"]) and rule.get("messages"):
            rule["kind"] = "validation"
    # a limitation that repeats a scope rule is the same fact: keep it once, as scope
    scope_bags = [_bag(f["body"]) for f in facts if f["type"] == "rule" and f.get("kind") == "scope"]
    facts[:] = [f for f in facts if not (f["type"] == "limitation" and any(
        len(_bag(f["body"]) & bag) >= 0.5 * max(1, len(_bag(f["body"]))) for bag in scope_bags))]
    return facts


SCHEDULE_FROM = (   # where a job's schedule is kept, in words (from the file that schedules it)
    (re.compile(r"(?i)(?:^|/)config/|\.(?:json|ya?ml|properties|config)\b|settings"), "a configuration file, where it can be switched off"),
    (re.compile(r"(?i)crontab|\.cron\b|cron\.d/"), "the server's crontab file"),
    (re.compile(r"(?i)kernel|console\.php|bootstrap/app|schedul"), "the application's own schedule"),
)


def _inventory_body(job: dict) -> str:
    """A job's inventory fact in words: what it does, what users see, how often and where that is set; no code names."""
    effects = job.get("effects") or {}
    seen = [text for flag, text in (("notifies", "it sends notifications, e-mails or text messages"),
                                    ("writes", "it creates or changes records"),
                                    ("external", "it exchanges data with an outside system")) if effects.get(flag)]
    schedule = job.get("schedule") or "not scheduled in code"
    if schedule == "not scheduled in code":
        how_often = ("not scheduled in the code: it runs when started by hand or by a scheduler outside the application"
                     if job.get("kind") != "queued job" else "not scheduled in the code: it runs when the application hands it work")
        where = ""
    else:
        how_often = schedule
        where = next((words for pattern, words in SCHEDULE_FROM if pattern.search(job.get("schedule_source", ""))), "the code")
    parts = [f"what it does (from the code): {job['description']}" if job.get("description") else "",
             "what users see: " + "; ".join(seen) if seen else "",
             f"how often: {how_often}", f"schedule kept in: {where}" if where else "",
             "scope: " + ("mixed: describe its business outcome only, never how the data is moved" if job.get("scope") == "mixed"
                          else "functional")]
    return "; ".join(p for p in parts if p)


def add_inventory_facts(facts: List[dict], inventory: dict, overrides: Optional[List[dict]] = None) -> dict:
    """The code's inventories in the fact base (F1): every role, every functional or mixed background job and every
    menu entry becomes a fact (type role, job, nav) marked `inventory`, homed like any other fact, so the packet of the
    writer who owns its section carries it and the gate checks it is named there. An item the collector already
    described is that fact (it gets the inventory mark, not a copy). Technical jobs and excluded roles stay out of the
    document: they are returned (with their reasons) for facts.json. `overrides` ({name, scope, reason}, from the
    evidence) re-label a job."""
    module = inventory_module()
    by_name = {}
    for o in overrides or []:
        if isinstance(o, dict) and _txt(o.get("name")):
            by_name[normalize(_txt(o.get("name")))] = o
    kept = {"technical_jobs": [], "excluded_roles": []}

    def find(ftype: str, *names: str) -> Optional[dict]:
        wanted = [_bag(n) for n in names if n and _bag(n)]
        for fact in facts:
            if fact["type"] != ftype or fact.get("inventory"):
                continue
            have = _bag(fact["name"])
            if any(have and (have == w or (len(w) >= 2 and w <= have) or (len(have) >= 2 and have <= w)) for w in wanted):
                return fact
        return None

    def add(ftype: str, prefix: str, name: str, body: str, ref: str, **extra) -> dict:
        n = sum(1 for f in facts if f["type"] == ftype) + 1
        fact = {"id": f"{prefix}{n:02d}", "type": ftype, "name": name, "body": body, "ref": ref, **extra}
        facts.append(fact)
        return fact

    for role in inventory.get("roles") or []:
        if not role.get("fsd_scope"):
            kept["excluded_roles"].append({"name": role.get("label") or role.get("name"), "reason": role.get("excluded", "")})
            continue
        label, code = _txt(role.get("label")), _txt(role.get("name"))
        shown = f'on-screen label "{label}"' if role.get("label_from_code") else "no on-screen label in the code (named here in words)"
        fact = find("role", label, " ".join(module.split_identifier(code)))
        if fact is not None:
            fact.update(inventory="role", code_name=code, label=label, from_collector=True)
            if role.get("label_from_code") and label not in fact["body"]:
                fact["body"] = (fact["body"] + "; " if fact["body"] else "") + shown
            continue
        add("role", "U", label or module.humanize(code), f"a role in the application's role list; {shown}",
            role.get("source", ""), inventory="role", code_name=code, label=label)
    for job in inventory.get("jobs") or []:
        override = by_name.get(normalize(_txt(job.get("name")))) or by_name.get(normalize(_txt(job.get("class")))) \
            or by_name.get(normalize(_txt(job.get("label"))))
        if override:
            job = dict(job)
            job["scope"], job["scope_reason"] = module.classify_job(job, override)
        if job.get("scope") not in ("functional", "mixed"):
            kept["technical_jobs"].append({"name": job.get("label"), "scope": "technical (TSD)", "reason": job.get("scope_reason", "")})
            continue
        code = _txt(job.get("class")) or _txt(job.get("name"))
        fact = find("job", job.get("label", ""))
        body = _inventory_body(job)
        if fact is not None:
            fact.update(inventory="job", code_name=code, label=job.get("label"), scope=job.get("scope"), from_collector=True)
            fact["body"] = (fact["body"] + "; " if fact["body"] else "") + body
            continue
        add("job", "B", job.get("label") or module.humanize(code), body, job.get("source", ""), inventory="job",
            code_name=code, label=job.get("label"), scope=job.get("scope"), scope_reason=job.get("scope_reason", ""))
    for entry in inventory.get("navigation") or []:
        if not entry.get("fsd_scope"):
            continue
        kind = entry.get("kind")
        where = _txt(entry.get("in")) or "menu"
        label = _txt(entry.get("menu")) or _txt(entry.get("label"))
        # desktop apps (WinForms, WPF): the path in the menu, the shortcut, the window it belongs to, and commands
        # that are shown but do nothing (the AT-Notepad golden FSD lists those; the refine left them out)
        extra = "".join(f"; {text}" for text in (
            f"shortcut {entry['shortcut']}" if entry.get("shortcut") else "",
            f"in the {entry['form_title']} window" if entry.get("form_title") else "") if text)
        if entry.get("does_nothing"):
            body = f"{where} entry shown to users that does nothing when chosen ({_txt(entry.get('does_nothing_reason'))})"
        else:
            opens = (f"an outside site ({entry.get('target')}), not a screen of this application" if kind == "external"
                     else f"the {entry['opens']} screen" if entry.get("opens")
                     else "a form or dialog on the current page" if kind == "action" and not entry.get("form")
                     else "a screen of this application" if kind != "action" else "")
            body = f"{where} entry; " + (f"it opens {opens}" if opens else "a command that acts on the current window")
        add("nav", "N", label, body + extra, entry.get("source", ""), inventory="nav",
            label=_txt(entry.get("label")), target_kind=kind, does_nothing=bool(entry.get("does_nothing")))
    unlinked = [module.humanize(u.get("name", "")) if "/" not in u.get("name", "") else
                " ".join(w for w in module.split_identifier(u["name"])) for u in inventory.get("unlinked_screens") or []]
    if unlinked:
        add("nav", "N", "Screens no menu entry opens", "no menu entry in the code's menus leads to these screens (say how "
            "people reach one only when another fact says so): " + "; ".join(unlinked[:30]), "", inventory="unlinked")
    return kept


DEFAULT_OUTLINE = "\n\n".join([
    "# Application Documentation", "## Business Overview", "### What This System Does", "### Who Uses It",
    "### Business Value", "## Functional Capabilities", "### Core Business Functions", "### Feature Specifications",
    "## User Journeys", "### Primary User Journeys", "### User Actions and Outcomes", "## Business Rules and Processes",
    "### Business Logic", "### Validation Rules", "### Decision Points", "## Data and Information",
    "### Business Data Types", "### Information Flow", "## Business Interfaces", "### User Interactions",
    "### External Business Connections", "## Glossary"]) + "\n"


def draft_skeleton(draft: str) -> dict:
    """Preamble, footer, and the `##` / `###` sections of the CLI draft with the diagrams each one had."""
    lines = draft.split("\n")
    heads = [(i, len(m.group(1)), m.group(2).strip()) for i, line in outside_fences(lines)
             for m in [re.match(r"^(#{1,3})\s+(.*\S)\s*$", line)] if m]
    first_h2 = next((i for i, level, _ in heads if level == 2), len(lines))
    # footer: a short italic or plain closing block after the last horizontal rule
    footer_start = len(lines)
    rules = [i for i, line in enumerate(lines) if re.match(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$", line)]
    if rules and rules[-1] > (heads[-1][0] if heads else 0):
        tail = [line for line in lines[rules[-1] + 1:] if line.strip()]
        if 0 < len(tail) <= 3 and all(len(line) < 400 for line in tail):
            footer_start = rules[-1]
    sections = []
    body_heads = [h for h in heads if h[0] >= first_h2 and h[1] >= 2]
    for k, (i, level, title) in enumerate(body_heads):
        end = body_heads[k + 1][0] if k + 1 < len(body_heads) else footer_start
        body = lines[i + 1:end]
        sections.append({"level": level, "title": title, "key": section_key(title), "line": i + 1,
                         "images": IMAGE_ALT_RE.findall("\n".join(body)),
                         "words": word_count("\n".join(body)), "text": "\n".join(body)})
    return {"preamble": "\n".join(lines[:first_h2]).rstrip(), "footer": "\n".join(lines[footer_start:]).strip(),
            "sections": sections, "words": word_count(draft)}


SYNONYMS = {"authentication": "sign", "authenticate": "sign", "login": "sign", "logon": "sign", "logout": "sign",
            "signin": "sign", "signout": "sign", "log": "sign", "booking": "book", "reservation": "book",
            "reserve": "book", "listing": "list", "view": "list", "cancellation": "cancel", "management": "manage",
            "account": "account", "accounts": "account", "registration": "register", "payment": "pay"}


def _stem(word: str) -> str:
    word = SYNONYMS.get(word, word)
    for suffix in ("ibility", "ability", "ations", "ation", "able", "ible", "ings", "ing", "ies", "es", "s", "ed"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return SYNONYMS.get(word[: -len(suffix)], word[: -len(suffix)])
    return word


def _bag(text: str) -> set:
    return {_stem(w) for w in re.findall(r"[a-z]{3,}", str(text).lower()) if w not in REPEAT_STOPWORDS}


# Bags drop no/not/does (REPEAT_STOPWORDS), so "the system does not record payments" and "staff record payments" have
# the same bag. Any comparison that decides two statements say the same thing must also compare their polarity.
NEGATION_RE = re.compile(r"(?i)\b(?:no|not|never|cannot|without|none|nobody|nothing|neither|nor)\b|n[’']t\b")


def negated(text: str) -> bool:
    """True when the statement is phrased as a negation (does not, cannot, no ..., never, without)."""
    return bool(NEGATION_RE.search(str(text)))


def best_clause(statement: str, text: str) -> str:
    """The clause of `text` (split as `clauses` does) that shares the most words with `statement`; the first on a tie,
    and `text` itself when it has no clause."""
    bag = _bag(statement)
    return max(clauses(text), key=lambda c: len(bag & _bag(c)), default=str(text))


def same_statement(a: str, b: str, share: float = 0.6) -> bool:
    """`a` is covered by `b`: the same polarity as the clause of `b` that matches it best (a long body holds a "not"
    somewhere), and at least `share` of `a`'s bag occurs in `b`'s."""
    if negated(a) != negated(best_clause(a, b)):
        return False
    bag_a, bag_b = _bag(a), _bag(b)
    return bool(bag_a) and len(bag_a & bag_b) >= share * len(bag_a)


# V0 facts carry the W prefix: no evidence fact type uses it, and "W01" can never occur inside a V0 item id ("V0001").
V0_FACT_PREFIX = "W"
V0_FACT_TYPES = {"function", "role", "journey", "action", "rule", "entity", "screen", "integration", "job", "limitation"}


# narrative that states what the code holds is a claim, not framing: a count ("nine core records") or a code name
# (BookConfirmStayAndInvoice, hotel_vbnet_mono) no search confirmed. Goals and success measures stay.
NARRATIVE_CLAIM_RE = re.compile(r"(?i:\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b)|"
                                r"\b[a-z]+_[a-z0-9_]+\b|\b[A-Z][a-z]+(?:[A-Z][a-z0-9]+)+\b")
NARRATIVE_SECTION_RE = re.compile(r"(?i)business overview|business value|what this (system|service) does|who uses it|"
                                  r"executive overview|purpose|goals?\b|value proposition|^$")


def v0_facts(verdicts: List[dict], items: List[dict], facts: List[dict]) -> Tuple[List[dict], List[dict]]:
    """The reconciler's verdicts on V0's items as `(new_facts, errata)`. A SUPPORTED item becomes a fact unless an
    evidence fact of its type, or an earlier supported item, already says the same with the same polarity: then that
    fact records the item in `v0_ids`. A CONTRADICTED item becomes a correction for the first written version. An item
    of the draft's opening counts only as a correction: its writer keeps the opening word for word."""
    by_id = {str(i.get("id")): i for i in items if isinstance(i, dict)}
    roles = [f["name"] for f in facts if f.get("type") == "role"]
    new: List[dict] = []
    errata: List[dict] = []
    for v in verdicts:
        if not isinstance(v, dict):
            continue
        vid, verdict = str(v.get("id", "")), str(v.get("verdict", "")).upper()
        item = by_id.get(vid, {})
        if verdict == "CONTRADICTED" and _txt(v.get("correction")):
            errata.append({"claim": _txt(item.get("text") or v.get("claim") or v.get("text")), "correction": _txt(v.get("correction")),
                           "section": _txt(item.get("section") or v.get("section")), "verdict": "CONTRADICTED", "from_version": 0})
            continue
        statement = _txt(v.get("statement") or item.get("text")).strip()
        section = _txt(item.get("section") or v.get("section"))
        if section == OPENING_SECTION:
            continue   # the opening is kept word for word by its writer: a fact would say it again in a body section
        if (verdict == "UNSUPPORTED" and NARRATIVE_SECTION_RE.search(section) and not re.search(r"\d", statement)
                and not NARRATIVE_CLAIM_RE.search(_txt(item.get("text")))):
            # business narrative (goals, value, who it serves) no code can prove: the golden FSDs keep it, so it
            # stays as a narrative fact in its own section (VB.NET 500, Dec 10: Business Overview fell 14 points)
            text = _txt(item.get("text")).strip()
            if text and not any(f.get("type") == "narrative" and same_statement(text, f["body"]) for f in new):
                new.append({"id": f"{V0_FACT_PREFIX}{len(new) + 1:02d}", "type": "narrative", "name": text[:80],
                            "body": text, "ref": "", "origin": "v0", "v0_id": vid, "home": section})
            continue
        if verdict != "SUPPORTED" or not statement:
            continue
        ftype = str(v.get("type") or "rule").lower().strip()
        ftype = ftype if ftype in V0_FACT_TYPES else "rule"   # a message or an unknown type is stated as a rule
        # numbers count: "Standard rooms hold at most 2 guests" is not the fact "Suites hold at most 4 guests"
        same = next((f for f in facts + new if f.get("type") == ftype and same_statement(statement, f"{f['name']} {f['body']}")
                     and _numbers_in(statement) <= _numbers_in(f"{f['name']} {f['body']}")), None)
        if same is not None:
            ids = same.setdefault("v0_ids", [same["v0_id"]] if same.get("v0_id") else [])
            if vid not in ids:
                ids.append(vid)
            continue
        name = _txt(v.get("name")).strip() or statement[:80]
        fact = {"id": f"{V0_FACT_PREFIX}{len(new) + 1:02d}", "type": ftype, "name": name, "body": statement,
                "ref": _txt(v.get("ref")), "origin": "v0", "v0_id": vid}
        if ftype == "rule":
            fact["kind"] = rule_kind({"name": name, "statement": statement, "kind": v.get("kind", "")}, roles)
        new.append(fact)
    return new, errata


def load_v0_verdicts(root: Path) -> Tuple[List[dict], List[dict]]:
    """The reconciler's verdicts and V0's items, when the reconcile phase wrote them; empty lists otherwise."""
    out = []
    for name, key in (("reconcile.json", "verdicts"), ("v0_items.json", "items")):
        try:
            data = read_json(root / name)
        except Failure:
            data = {}
        out.append([x for x in (data.get(key) or [] if isinstance(data, dict) else []) if isinstance(x, dict)])
    return out[0], out[1]


# words that refuse rather than do: a sentence with them supports a "does not" rule, it never contradicts one
REFUSAL_RE = re.compile(r"(?i)\b(?:refus|reject|den(?:y|ies|ied)|block|disabl|prevent|forbid|prohibit|hidden|hide)")
SCOPE_NOISE = {"system", "application", "app", "software", "user"}
SEARCHED_RE = re.compile(r"(?i)\(\s*searched\b[^)]*\)")


# A clause that says who does the work instead, how a caller gets there, or what is excepted hands the subject off:
# "the Identity Service does that", "it only supplies ...", "only through the API Gateway", "never ... directly",
# "other than the check-out call". It is never what a scope rule denies, and never a contradiction of one.
HANDOFF_RE = re.compile(r"(?i)\b(?:(?:does|do|handles?) (?:that|this|it)\b|(?:is|are) (?:done|handled|owned|kept|made) by"
                        r"|only (?:through|via|by way of)|(?:it|they|which) only\b|directly\b|instead\b"
                        r"|other than\b|except\b|apart from\b|unless\b)")
CLAUSE_SPLIT_RE = re.compile(r"[;\n—]|\s[–-]\s|(?<=[.!?])\s+")
QUOTED_RE = re.compile(r"\"[^\"\n]*\"|“[^”\n]*”")
PARENS_RE = re.compile(r"\([^()]*\)")
# a clause whose subject points back ("it", "they") cannot be compared on its own: what it denies is unknown
PRONOUN_SUBJECT_RE = re.compile(r"(?i)^\W*(?:it|its|they|this|these|that|those|he|she)\b")
# words between a negation and the verb or object it denies ("has no way to delete", "does not ever store")
HEAD_SKIP = {"a", "an", "the", "any", "be", "been", "being", "is", "are", "was", "were", "ever", "currently", "itself",
             "themselves", "also", "yet", "way", "ways", "to", "longer", "own", "able", "allowed", "anybody", "anyone",
             "anything", "one", "single"}


def clauses(text: str) -> List[str]:
    """`text` cut at `;`, dashes, line and sentence ends. Quoted messages ("Room not found") and parenthesised asides
    (the collector's "(searched: ...)" proof, "(Catalog Service does)") are left out."""
    text = QUOTED_RE.sub(" ", str(text))
    while PARENS_RE.search(text):
        text = PARENS_RE.sub(" ", text)
    return [c.strip() for c in CLAUSE_SPLIT_RE.split(text) if c and re.search(r"[A-Za-z]{3,}", c)]


def clause_heads(clause: str) -> set:
    """The stems of what a negated clause denies: the first word after its negation ("does not compute" -> compute,
    "has no way to delete" -> delete) and the words coordinated with it ("create, store or pay")."""
    match = NEGATION_RE.search(clause)
    if not match:
        return set()
    tokens = re.findall(r"[a-z]+|,", clause[match.end():].lower())
    k = 0
    while k < len(tokens) and (tokens[k] in HEAD_SKIP or tokens[k] == "," or NEGATION_RE.fullmatch(tokens[k])):
        k += 1
    heads = []
    while k < len(tokens) and tokens[k] != ",":
        heads.append(tokens[k])
        if k + 2 < len(tokens) and tokens[k + 1] in (",", "or", "and", "nor") and tokens[k + 2] not in (",", "or", "and"):
            k += 2
        elif k + 3 < len(tokens) and tokens[k + 1] == "," and tokens[k + 2] in ("or", "and"):
            k += 3
        else:
            break
    # without a final "e": the stemmer gives "compute" but "comput" for "computes"
    return {_stem(w).rstrip("e") for w in heads if w not in REPEAT_STOPWORDS and len(w) >= 3}


def drop_contradicted_scope(facts: List[dict], supported: List[dict], evidence_only: bool = True) -> List[dict]:
    """Remove each evidence scope rule ("the system does not ...") that a SUPPORTED V0 item, or (with
    `evidence_only`) a clause of another fact, contradicts. Only the rule's negated clauses are compared, never the
    clause saying who does the work instead (a hand-off, HANDOFF_RE) nor one whose subject is a pronoun. Such a clause,
    "<subject> <negation> <predicate>", is contradicted by an affirmative clause, itself no hand-off, that names all of
    its subject's words, does what it denies (the verb or object right after the negation) and shares at least half
    of its predicate's words (two at least, when it has two). Limitations are never dropped. Returns the
    `{"id", "reason"}` of each drop."""

    def roots(text: str) -> set:   # the bag without a final "e": "compute" and "computes" ("comput") meet
        return {w.rstrip("e") for w in _bag(SEARCHED_RE.sub(" ", text)) - SCOPE_NOISE - {"there"}}

    def affirms(text: str) -> bool:
        return not negated(text) and not REFUSAL_RE.search(text) and not HANDOFF_RE.search(text)

    others = [(f"V0 item {v['id']} (SUPPORTED)", c) for v in supported for c in clauses(_txt(v.get("statement")))]
    for f in facts if evidence_only else []:
        if f["type"] in ("limitation", "message") or (f["type"] == "rule" and f.get("kind") == "scope"):
            continue
        # a long body (a journey, a record's fields) shares words by chance: compare it clause by clause
        for clause in clauses(f"{f['name']}. {f['body']}"):
            others.append((f"{f['id']} {f['name']}", clause))
    bags = [(who, roots(other)) for who, other in others if affirms(other)]
    dropped = []
    for f in [f for f in facts if f["type"] == "rule" and f.get("kind") == "scope" and f.get("origin") != "v0"]:
        hit = None
        for clause in clauses(f["body"]):
            match = NEGATION_RE.search(clause)
            if not match or HANDOFF_RE.search(clause) or PRONOUN_SUBJECT_RE.match(clause):
                continue   # an affirmative clause ("it only supplies ..."), a routing one, or one pointing back
            subject, heads = roots(clause[:match.start()]), clause_heads(clause)
            predicate = (roots(NEGATION_RE.sub(" ", clause[match.end():])) | heads) - subject
            if not heads or len(subject | predicate) < 2:
                continue   # "nothing is sent": too little to tell what it denies
            need = max(min(2, len(predicate)), 0.5 * len(predicate))
            hit = next((who for who, other in bags
                        if subject <= other and heads & other and len(predicate & other) >= need), None)
            if hit:
                break
        if hit:
            dropped.append({"id": f["id"], "reason": f"'{f['body'][:120]}' is contradicted by {hit}"})
    gone = {d["id"] for d in dropped}
    facts[:] = [f for f in facts if f["id"] not in gone]
    return dropped
# ---------------------------------------------------------------- V0 inventory: the draft as a checked input
#
# The draft (V0) is split into numbered items: each `####`-or-deeper sub-heading (with its first paragraph), each
# bullet, each paragraph opening with a bold label, each bold label alone on its line (with what follows it, up to the
# next label or heading), and each sentence of a plain paragraph that holds a V0 unit.
# The preamble (kept whole by the writer of part 00), the footer, fenced blocks (mermaid) and image lines are
# left out. An item an evidence fact already states (same polarity, 60% of its words, and its numbers)
# is `matched`; the rest are checked against the code by reconcilers, the size profile's v0_items_per_shard items
# each (V3_SIZE_DEFAULTS).

V0_MATCH_SHARE = 0.6
V0_SUBHEADING_RE = re.compile(r"^(#{4,6})\s+(.*\S)\s*$")
V0_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*\S)\s*$")
V0_LABELLED_RE = re.compile(r"^\*\*[^*\n]{2,80}\*\*")
V0_LABEL_ONLY_RE = re.compile(r"^\*\*[^*\n]{2,80}\*\*\s*:?\s*$")
V0_MIN_MATCH_WORDS = 5   # a shorter item (a label, a fragment) matches a fact by chance: the reconciler checks it
V0_FIELD_WORDS = 20      # a labelled bullet shorter than this under a bold label is one of its fields
V0_RULE_RE = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
V0_IMAGE_LINE_RE = re.compile(r"^\s*!\[[^\]]*\]\([^)]*\)\S*\s*$")
V0_INLINE_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)(?:\{[^}]*\})?")


def _v0_blocks(text: str) -> List[Tuple[str, str]]:
    """The body of one draft section as (kind, text) blocks: heading, bullet, table, paragraph."""
    blocks: List[Tuple[str, str]] = []
    current: Optional[List[str]] = None
    kind = ""

    def close() -> None:
        nonlocal current
        if current:
            blocks.append((kind, " ".join(part.strip() for part in current)))
        current = None

    for _, line in outside_fences(text.split("\n")):
        if not line.strip() or V0_RULE_RE.match(line) or V0_IMAGE_LINE_RE.match(line):
            close()
            continue
        heading = V0_SUBHEADING_RE.match(line)
        bullet = V0_BULLET_RE.match(line)
        if heading:
            close()
            blocks.append(("heading", heading.group(2)))
        elif bullet:
            close()
            kind, current = "bullet", [bullet.group(1)]
        elif line.lstrip().startswith("|"):
            close()
            if not TABLE_SEPARATOR_RE.match(line):
                blocks.append(("table", " ; ".join(c.strip() for c in line.strip().strip("|").split("|") if c.strip())))
        elif current is not None:
            current.append(line)   # a wrapped bullet or paragraph line
        else:
            kind, current = "paragraph", [line]
    close()
    return blocks


OPENING_SECTION = "Executive Overview"   # the section a claim of the draft's opening (before its first ##) belongs to


def build_v0_items(draft: str) -> List[dict]:
    """The draft's checkable items in document order: {"id": "V0001", "section", "kind", "text", "units"}, where kind
    is subheading, labelled, bullet or sentence and units are the item's v0_units dicts."""
    items: List[dict] = []
    group = ""

    def add(section: str, kind: str, text: str, units_of: Optional[str] = None) -> None:
        text = V0_INLINE_IMAGE_RE.sub("", text).strip()
        if text:
            items.append({"id": f"V{len(items) + 1:04d}", "section": section, "kind": kind, "text": text,
                          "units": v0_units(units_of if units_of is not None else text)})

    skeleton = draft_skeleton(draft)
    # the opening's statements (not its fields, which the writer keeps word for word) when the writer keeps the
    # opening (v0_opening: 3+ fields, no placeholder): a wrong one was published unchecked (PR #98 review)
    preamble = skeleton["preamble"]
    kept = len(FIELD_LINE_RE.findall(preamble)) >= 3 and "To be written from" not in preamble
    opening = "\n".join(line for line in preamble.split("\n")
                        if not re.match(r"^#\s", line) and not FIELD_LINE_RE.match(line)) if kept else ""
    for kind, text in _v0_blocks(opening):
        if kind in ("paragraph", "bullet") and not V0_LABEL_ONLY_RE.match(text):
            for sentence in SENTENCE_SPLIT_RE.split(text):
                if len(_bag(sentence)) >= LEDGER_MIN_WORDS:   # "has no user-facing screens" has no unit, still a claim
                    add(OPENING_SECTION, "sentence", sentence)
    for section in skeleton["sections"]:
        if section["level"] == 2:
            group = section["key"]
        # the glossary is checked too: a term it alone defines (optimistic concurrency, a status meaning) was lost
        title = section["title"]
        blocks = _v0_blocks(section["text"])
        k = 0
        while k < len(blocks):
            kind, text = blocks[k]
            k += 1
            if kind == "heading":
                body = ""
                if k < len(blocks) and blocks[k][0] == "paragraph" and not V0_LABELLED_RE.match(blocks[k][1]):
                    body = blocks[k][1]
                    k += 1
                add(title, "subheading", text + ("\n" + body if body else ""), f"#### {text}\n\n{body}")
            elif kind == "paragraph" and V0_LABEL_ONLY_RE.match(text):
                # a bold label alone on its line heads what follows, up to the next label or heading: one item, never
                # a bare label (a label with nothing under it is not checkable). Labelled bullets right under it are
                # its fields ("**Required:** Yes") when the first is short; a long first one is a statement of its own
                # ("**List All Rooms**: Retrieves ..."), and the label only groups those.
                body = []
                grouping = (k < len(blocks) and blocks[k][0] == "bullet" and V0_LABELLED_RE.match(blocks[k][1])
                            and len(blocks[k][1].split()) >= V0_FIELD_WORDS)
                while not grouping and k < len(blocks) and blocks[k][0] != "heading" and not (
                        blocks[k][0] == "paragraph" and V0_LABELLED_RE.match(blocks[k][1])):
                    body.append(blocks[k][1])
                    k += 1
                if body:
                    add(title, "labelled", text + "\n" + "\n".join(body))
            elif kind == "bullet":
                add(title, "bullet", text)
            elif kind == "paragraph" and V0_LABELLED_RE.match(text):
                add(title, "labelled", text)
            else:
                for sentence in SENTENCE_SPLIT_RE.split(text):
                    if v0_units(sentence):
                        add(title, "sentence", sentence)
    return items


def _numbers_in(text: str) -> set:
    found = set(NUMBER_RE.findall(str(text)))
    found |= {str(NUMBER_WORDS.index(w)) for w in re.findall(r"[a-z]+", str(text).lower()) if w in NUMBER_WORDS}
    return found


def v0_matched(item: dict, facts: List[dict]) -> bool:
    """An evidence fact already states the item: the same polarity, V0_MATCH_SHARE of its words, and its numbers.
    An item of fewer than V0_MIN_MATCH_WORDS words is never matched."""
    if len(_bag(item["text"])) < V0_MIN_MATCH_WORDS:
        return False
    numbers = _numbers_in(item["text"])
    for fact in facts:
        said = " ".join(str(fact.get(key) or "") for key in ("name", "body", "text"))
        if same_statement(item["text"], said, V0_MATCH_SHARE) and numbers <= _numbers_in(said):
            return True
    return False


def v0_shards(items: List[dict], facts: List[dict], per_shard: int = V0_ITEMS_PER_SHARD,
              max_shards: int = V0_MAX_SHARDS) -> Tuple[List[List[str]], List[str]]:
    """(shards, matched): the ids of the items no fact states, in contiguous groups of about `per_shard` (at most
    `max_shards`; a run passes its size profile's, from v3_config) cut at section boundaries; a section larger than
    a group is cut into group-sized pieces."""
    matched = [item["id"] for item in items if v0_matched(item, facts)]
    done = set(matched)
    left = [item for item in items if item["id"] not in done]
    if not left:
        return [], matched
    k = max(1, min(max_shards, -(-len(left) // max(1, per_shard))))
    size = -(-len(left) // k)
    runs: List[List[str]] = []
    for item in left:
        if runs and runs[-1][0] == item["section"]:
            runs[-1][1].append(item["id"])
        else:
            runs.append([item["section"], [item["id"]]])
    pieces = [ids[i:i + size] for _, ids in runs for i in range(0, len(ids), size)]
    shards, begin = [], 0
    for end in linear_partition([len(p) for p in pieces], k):
        shards.append([vid for piece in pieces[begin:end] for vid in piece])
        begin = end
    return shards, matched


def is_glossary(section: dict) -> bool:
    """A glossary section by its title ("Glossary", "Glossary of Terms", "7. Glossary", "Appendix: Glossary")."""
    return bool(GLOSSARY_HEADING_RE.search(str(section.get("title") or "")))


def fact_words(fact: dict) -> int:
    """The words a fact is planned: an inventory item the collector did not describe gets a line, not a paragraph."""
    if fact.get("inventory") == "unlinked":
        return INVENTORY_WORDS["unlinked"]
    if fact.get("inventory") and fact.get("ref", "") and not re.search(r"capabilit|who:|home:|menu:", fact.get("body", "")):
        return INVENTORY_WORDS.get(fact["type"], 40)
    return FACT_WORDS.get(fact["type"], 60)


def glossary_terms(names: dict) -> List[str]:
    """What the glossary defines: every role (the collector's, when the code's role list is long), record and value
    shown to users (statuses, on-screen labels), once each."""
    seen, terms = set(), []
    for key in ("glossary roles" if "glossary roles" in names else "roles", "records", "values shown to users"):
        for term in names.get(key) or []:
            if normalize(term) not in seen:
                seen.add(normalize(term))
                terms.append(term)
    return terms


def fit_to_budget(parts: List[dict], budget: int) -> None:
    """Scale the parts' targets down to `budget`: the opening keeps OPENING_MIN_WORDS, and no other part drops below
    its draft words (`v0_words`) or below its own target or SECTION_MIN_SHARE of the budget, whichever is smaller; the
    larger parts give up the rest alike. When the floors overfill the room the share floor goes first, then the draft
    words shrink alike to FLOOR_MAX_SHARE of the room, so the rest still follows the targets."""
    opening = [p for p in parts if p.get("preamble")]
    rest = [p for p in parts if not p.get("preamble")]
    for p in opening:
        p["target_words"] = min(p["target_words"], max(OPENING_MIN_WORDS, int(round(p["target_words"] * 0.5, -1))))
    room = max(0, budget - sum(p["target_words"] for p in opening))
    share = min(SECTION_MIN_SHARE * budget, room / (2 * max(1, len(rest))))
    floor = {id(p): max(min(p["target_words"], share), p.get("v0_words") or 0) for p in rest}
    if sum(floor.values()) > room:   # the share goes first, then the draft's words shrink alike, leaving room to share
        floor = {id(p): min(p["target_words"], p.get("v0_words") or 0) for p in rest}
    if sum(floor.values()) > FLOOR_MAX_SHARE * room:
        squeeze = FLOOR_MAX_SHARE * room / sum(floor.values())
        floor = {k: v * squeeze for k, v in floor.items()}
    fixed: set = set()
    factor = 1.0
    for _ in range(len(rest) + 1):   # parts that would fall under their floor keep it; the others share what is left
        free = [p for p in rest if id(p) not in fixed]
        left = room - sum(floor[id(p)] for p in rest if id(p) in fixed)
        factor = left / max(1, sum(p["target_words"] for p in free))
        under = [p for p in free if p["target_words"] * factor < floor[id(p)]]
        if not under:
            break
        fixed |= {id(p) for p in under}
    for p in rest:
        words = floor[id(p)] if id(p) in fixed else p["target_words"] * min(1.0, factor)
        p["target_words"] = max(60, int(round(words, -1)))


def build_plan(root: Path, state: dict) -> dict:
    """Allocate every fact to one home section, plan the parts, names and diagram slots; write plan files."""
    evidence = read_json(root / "evidence.json")
    facts = build_facts(evidence, layouts=not state.get("scope"))
    inventory_path = root / INVENTORY_FILE
    left_out = {}
    if inventory_path.is_file():
        try:
            left_out = add_inventory_facts(facts, read_json(inventory_path), evidence.get("scope_overrides"))
        except Failure:
            left_out = {}
    # the reconciler's verdicts on V0 (when that phase ran): supported items join the facts and get a home like any
    # other, contradicted ones are corrections from the first written version on
    verdicts, items = load_v0_verdicts(root)
    added, errata = v0_facts(verdicts, items, facts)
    facts += added
    # another fact contradicting a scope rule is trusted only where the draft was checked against the code, and not in
    # a service sub-run, whose scope rules name the services that do the work instead
    dropped = drop_contradicted_scope(facts, [v for v in verdicts if str(v.get("verdict", "")).upper() == "SUPPORTED"
                                              and _txt(v.get("statement"))],
                                      evidence_only=(state.get("v3") or {}).get("draft_check") == "reconcile"
                                      and not state.get("scope"))
    dropped = dropped + drop_refuted_limitations(facts, draft_errata(root, state))
    draft_text = version_file(root, 0).read_text(encoding="utf-8")
    skeleton = planned_skeleton(draft_text)
    sections = skeleton["sections"]
    by_key = {}
    for s in sections:
        by_key.setdefault(s["key"], s["title"])
    # limitations normally live in What This System Does (a "Known limitations" block next to the scope); only a
    # skeleton without that section gets a new `##` section before the glossary
    if any(f["type"] == "limitation" for f in facts) and "what this system does" not in {s["key"] for s in sections} and not any(
            re.search(r"limitation|known issue", s["key"]) for s in sections):
        glossary = next((k for k, s in enumerate(sections) if s["key"] == "glossary" and s["level"] == 2), len(sections))
        sections.insert(glossary, {"level": 2, "title": "Known Limitations", "key": "known limitations", "line": 0,
                                   "images": [], "words": 0, "text": "", "new": True})
        by_key["known limitations"] = "Known Limitations"
    # the golden format ends with a glossary; a draft without one gets it (a service sub-run keeps the draft's sections)
    if not state.get("scope") and not any(is_glossary(s) for s in sections):
        sections.append({"level": 2, "title": "Glossary", "key": "glossary", "line": 0, "images": [], "words": 0,
                         "text": "", "new": True})
        by_key["glossary"] = "Glossary"
    leaf_titles = [s["title"] for s in sections if s["level"] == 3] or [s["title"] for s in sections]

    def home_of(fact: dict) -> str:
        if fact.get("home") and fact["home"] in {s["title"] for s in sections}:
            return fact["home"]
        key = RULE_HOME.get(fact.get("kind", ""), "business logic") if fact["type"] == "rule" else HOME_BY_TYPE.get(fact["type"], "")
        for candidate in [key] + HOME_FALLBACKS.get(key, []):
            if candidate in by_key:
                return by_key[candidate]
        bag = _bag(fact["name"] + " " + fact["body"])
        best = max(sections, key=lambda s: (len(bag & _bag(s["title"] + " " + s["text"])), -s["line"]), default=None)
        return best["title"] if best else leaf_titles[0]

    allocation = {f["id"]: home_of(f) for f in facts if f["type"] != "message"}
    journeys = [f for f in facts if f["type"] == "journey"]
    slots = [{"section": s["title"], "alt": alt, "journey": "", "key": s["key"]} for s in sections for alt in s["images"]]
    # one journey per diagram: best word overlap first (name counts triple), each journey and slot used once;
    # leftover slots in the journeys section take the leftover journeys in order
    noise = {"diagram", "journey", "flow", "overview", "system", "process"}
    pairs = []
    for si, slot in enumerate(slots):
        bag = _bag(slot["alt"]) - noise
        for j in journeys:
            score = 3 * len(bag & _bag(j["name"])) + len(bag & _bag(j["body"]))
            if score:
                pairs.append((score, si, j["id"]))
    used_slots, used_journeys = set(), set()
    for score, si, jid in sorted(pairs, key=lambda p: (-p[0], p[1])):
        if si not in used_slots and jid not in used_journeys and score >= 3:  # the journey's name must match
            slots[si]["journey"] = jid
            used_slots.add(si)
            used_journeys.add(jid)
    # the judges read each slot's title, so an unmatched slot shows what its title names (an overview,
    # the sign-in period, ...), never an arbitrary leftover journey
    journey_home = next((s["title"] for s in sections if s["key"] == HOME_BY_TYPE["journey"]), None)
    if journey_home:  # the judges expect a diagram for every journey, not only for the draft's slots
        for j in journeys:
            if j["id"] not in used_journeys:
                slots.append({"section": journey_home, "alt": f"{j['name']} journey", "journey": j["id"],
                              "key": HOME_BY_TYPE["journey"], "extra": True})
    for slot in slots:
        slot["spec"] = DIAGRAM_SPECS.get(slot["key"], "")
        if slot["key"] == HOME_BY_TYPE["journey"] and not slot["journey"]:
            slot["spec"] = ("what its title names, built from the journeys and rules it covers; an overview links the "
                            "journeys in the order people use them")
        slot.pop("key", None)
    owned: Dict[str, List[str]] = {}
    for fid, title in allocation.items():
        owned.setdefault(title, []).append(fid)
    kinds = {f["id"]: f["type"] for f in facts}
    by_id = {f["id"]: f for f in facts}
    has_children = {s["title"] for k, s in enumerate(sections) if s["level"] == 2 and k + 1 < len(sections) and sections[k + 1]["level"] == 3}
    acronyms = set(re.findall(r"[A-Z][A-Za-z]+", JARGON_PATTERNS[0][0].pattern)) | {"UTC", "ASCII", "ID", "URL", "UUID"}
    # the records' own statuses first (lifecycle and starting status, in their order), then other capitalised words
    lifecycle = [w for f in facts if f["type"] == "entity"
                 for segment in re.findall(r"(?:lifecycle|starting status): ([^;]*)", f["body"])
                 for w in STATUS_WORD_RE.findall(segment)]
    others = sorted({w for f in facts if f["type"] in ("entity", "role") for w in STATUS_WORD_RE.findall(f["name"] + " " + f["body"])})
    statuses = [w for w in dict.fromkeys(lifecycle + others) if not re.search(r"\d", w) and w not in acronyms][:30]
    roles = [f for f in facts if f["type"] == "role"]
    names = {"functions": [f["name"] for f in facts if f["type"] == "function"],
             "journeys": [f["name"] for f in facts if f["type"] == "journey"],
             "roles": [f["name"] for f in roles],
             # a long role list read from the code is named in Who Uses It; the glossary defines the roles the collector
             # described (and the first of the list), never dozens of one-line definitions
             "glossary roles": [f["name"] for f in roles if not f.get("inventory") or "capabilit" in f["body"]][:GLOSSARY_ROLE_LIMIT]
             if len(roles) > GLOSSARY_ROLE_LIMIT else [f["name"] for f in roles],
             "records": [f["name"] for f in facts if f["type"] == "entity"],
             "screens": [f["name"] for f in facts if f["type"] == "screen"],
             "values shown to users": statuses}
    raw = {s["title"]: (40 if s["title"] in has_children else 150) + 60 * len([x for x in slots if x["section"] == s["title"]])
           + sum(fact_words(by_id[fid]) for fid in owned.get(s["title"], []))
           + (GLOSSARY_TERM_WORDS * len(glossary_terms(names)) if is_glossary(s) and s["level"] == 2 else 0) for s in sections}
    total = sum(raw.values()) + OPENING_MIN_WORDS
    scale = max(1.0, V3_MIN_WORDS_RATIO * skeleton["words"] / max(1, total))
    budget = int(state.get("max_words") or 0)   # a service's FSD in microservices mode: business level, not screen layouts
    # every fact adds a fixed allowance, so a small project with many facts would plan several times the draft's words:
    # the draft's words (times the size profile's ratio) cap the target, the parts scaled down alike
    cap = plan_word_cap(state, word_count(draft_text) if draft_skeleton(draft_text)["sections"] else 0)
    if cap:
        budget = min(budget, cap) if budget else cap
    shrink = min(1.0, budget / (total * scale)) if budget else 1.0
    # parts: the preamble, then one part per `##` section with its `###` children. A part is the unit of writing and
    # parallel writers own contiguous runs of parts, so a `##` section planned larger than one writer's budget is cut
    # into one part per `###` subsection (its `##` heading goes with the first one); otherwise one writer got it whole
    groups: List[List[dict]] = []
    for s in sections:
        if s["level"] == 2 or not groups:
            groups.append([])
        groups[-1].append(s)
    limit = writer_words(state)
    parts = [{"index": 0, "headings": [], "sections": [], "preamble": True}]
    for group in groups:
        units: List[List[dict]] = [group]
        if len(group) > 1 and sum(raw[s["title"]] for s in group) * scale * shrink > limit:
            units = [[]]
            for s in group:
                if s["level"] == 3 and any(x["level"] == 3 for x in units[-1]):
                    units.append([])
                units[-1].append(s)
        for unit in units:
            parts.append({"index": len(parts), "headings": [("#" * s["level"]) + " " + s["title"] for s in unit],
                          "sections": [s["title"] for s in unit]})
    for part in parts:
        part["target_words"] = int(round((OPENING_MIN_WORDS if part.get("preamble") else sum(raw[t] for t in part["sections"])) * scale, -1))
        # a section is never planned shorter than the draft wrote it: fewer words than V0 lost V0's content
        part["v0_words"] = 0 if part.get("preamble") or state.get("template_draft") else sum(
            int(next((s.get("words") or 0 for s in sections if s["title"] == t), 0)) for t in part["sections"])
        part["target_words"] = max(part["target_words"], int(round(part["v0_words"], -1)))
        part["file"] = f"p_{part['index']:02d}.md"
    if budget and sum(p["target_words"] for p in parts) > budget:
        fit_to_budget(parts, budget)
    plan = {"skeleton": {k: v for k, v in skeleton.items() if k != "sections"},
            "sections": [{k: v for k, v in s.items() if k != "text"} for s in sections],
            "parts": parts, "allocation": allocation, "slots": slots, "names": names,
            "messages": [f["text"] for f in facts if f["type"] == "message"],
            "target_words": sum(p["target_words"] for p in parts), "created_at": now()}
    write_json(root / "facts.json", {"facts": facts, "errata": errata, "dropped": dropped, "inventory_left_out": left_out})
    write_json(root / "plan.json", plan)
    write_skeleton(root, plan)
    return plan


def planned_skeleton(draft_text: str) -> dict:
    """The draft's skeleton the plan is built on. A draft without `##` / `###` sections (a refusal, a stub) gives
    nothing to plan into: the standard FSD outline is used instead, keeping the draft's own title, so the gate's
    heading check still holds."""
    skeleton = draft_skeleton(draft_text)
    if not skeleton["sections"]:
        title = next((m.group(0) for m in re.finditer(r"(?m)^#[ \t]+\S.*$", draft_text)), "# Application Documentation")
        skeleton = draft_skeleton(DEFAULT_OUTLINE.replace("# Application Documentation", title.strip(), 1))
    return skeleton


def write_draft_skeleton(root: Path) -> Path:
    """skeleton.md before there is a plan (the draft's baseline evaluation launched beside the reconcilers): the same
    file build_plan writes later, since that one leaves out the sections and diagram slots the plan adds."""
    skeleton = planned_skeleton(version_file(root, 0).read_text(encoding="utf-8"))
    plan = {"skeleton": {k: v for k, v in skeleton.items() if k != "sections"}, "sections": skeleton["sections"],
            "slots": [{"section": s["title"], "alt": alt} for s in skeleton["sections"] for alt in s["images"]]}
    return write_skeleton(root, plan)


def write_skeleton(root: Path, plan: dict) -> Path:
    """What the judges need from the draft: the required headings in order and where it had diagrams."""
    out = ["Required skeleton (from the CLI draft). Every heading below must appear in the document, in this order.",
           "`[diagram]` marks a place where the draft had a diagram image; the document must have an inline mermaid",
           "diagram there.", ""]
    title = next((m.group(0).strip() for m in re.finditer(r"(?m)^#[ \t]+\S.*$", plan["skeleton"].get("preamble", ""))), "")
    if title:
        out.append(title)
    slots: Dict[str, List[str]] = {}
    for slot in plan["slots"]:
        if not slot.get("extra"):
            slots.setdefault(slot["section"], []).append(slot["alt"])
    for s in plan["sections"]:
        if s.get("new"):
            continue
        out.append(("#" * s["level"]) + " " + s["title"])
        out.extend(f"    [diagram] {alt}" for alt in slots.get(s["title"], []))
    path = root / "skeleton.md"
    write_atomic(path, ("\n".join(out) + "\n").encode("utf-8"))
    return path


def load_facts(root: Path) -> Tuple[List[dict], List[dict]]:
    data = read_json(root / "facts.json")
    return data.get("facts", []), data.get("errata", [])


def fill_missing_parts_from_draft(root: Path, n: int) -> List[str]:
    """Write each part of version n that is still missing with the draft's own text for its sections (its headings,
    then each section's body from the draft; the opening from the draft's opening). Returns the files written."""
    plan = read_json(root / "plan.json")
    folder = part_dir(root, n)
    missing = [p for p in plan["parts"] if not (folder / p["file"]).is_file()
               or not (folder / p["file"]).read_text(encoding="utf-8").strip()]
    if not missing:
        return []
    draft = draft_skeleton(version_file(root, 0).read_text(encoding="utf-8"))
    bodies = {s["title"]: s.get("text") or "" for s in draft["sections"]}
    folder.mkdir(parents=True, exist_ok=True)
    for part in missing:
        if part.get("preamble"):
            text = draft.get("preamble") or ""
        else:
            text = "\n\n".join(heading + "\n\n" + bodies.get(title, "").strip()
                                for heading, title in zip(part["headings"], part["sections"]))
        # the draft's diagrams are local image files the gate refuses: their lines stay out
        text = "\n".join(line for line in text.split("\n") if not re.match(r"^\s*!\[[^\]]*\]\([^)]*\)", line))
        text = re.sub(r"\{width=[^}]*\}", "", text)
        write_atomic(folder / part["file"], (apply_errata(text, load_facts(root)[1]).strip() + "\n").encode("utf-8"))
    return [p["file"] for p in missing]


def apply_errata(text: str, errata: List[dict]) -> str:
    """The draft's text with every statement the code check corrected replaced by its correction (once; the other
    sentences of the same statement are dropped). A part filled from the draft once carried 34 such statements into
    the published document (VB.NET 500-line, Dec 10)."""
    owner: Dict[str, int] = {}
    for index, erratum in enumerate(errata):
        if _txt(erratum.get("correction")):
            for _, sentence in _claim_sentences(_txt(erratum.get("claim")), claim=True):
                owner.setdefault(sentence, index)
    if not owner:
        return text
    used, out = set(), []
    prose = {index for index, _ in outside_fences(text.split("\n"))}
    for index, line in enumerate(text.split("\n")):
        bullet = re.match(r"^\s*(?:[-*+]|\d+\.)\s+", line)
        prefix, body = (bullet.group(0), line[bullet.end():]) if bullet else ("", line)
        label = re.match(r"^\s*\*\*[^*\n]+\*\*\s*[-\u2013\u2014:.]?\s*", body)   # a bold label stays; its text is matched
        if label and body[label.end():].strip():
            prefix, body = prefix + label.group(0), body[label.end():]
        if index not in prose or not body.strip():
            out.append(line)
            continue
        pieces = []
        for piece in SENTENCE_SPLIT_RE.split(body):
            erratum = owner.get(normalize(piece))
            if erratum is None:
                pieces.append(piece)
            elif erratum not in used:
                used.add(erratum)
                pieces.append(_txt(errata[erratum]["correction"]))
        if pieces:   # a line all of whose sentences were dropped goes
            out.append(prefix + " ".join(pieces))
    return "\n".join(out)


def part_dir(root: Path, n: int) -> Path:
    return root / "parts" / f"v_{n}"


def render_fact(fact: dict) -> List[str]:
    head = f"**{fact['id']} {fact['name']}**" + (f" [{fact['kind']}]" if fact.get("kind") else "")
    ref = f" (ref {fact['ref']})" if fact.get("ref") else ""
    body = fact["body"].replace("\n", "\n  ")
    return [f"- {head}{ref}", f"  {body}" if body else ""]


def render_facts_block(facts: List[dict], errata: List[dict], only: Optional[set] = None,
                       elsewhere: Optional[List[dict]] = None) -> List[str]:
    """The facts a writer states (`only`: their ids, default all; messages always), then the names of `elsewhere`:
    functions, roles and journeys another writer states in full, which this writer refers to by name only."""
    order = (("function", "Business functions"), ("role", "Roles"), ("journey", "Journeys"), ("action", "User actions"),
             ("rule", "Business rules"), ("entity", "Business records"), ("screen", "Screens and views"),
             ("integration", "Connections"), ("job", "Automated processes (background jobs and schedules)"),
             ("nav", "Menu entries and screens (read from the code's menus)"), ("limitation", "Limitations"),
             ("narrative", "Business narrative from the draft (goals, value, who it serves): keep it, in business words"),
             ("message", "Messages the user sees (exact text) and when they appear"))
    out = ["## Facts (the only source of truth; every statement in the document comes from here)", ""]
    for ftype, title in order:
        items = [f for f in facts if f["type"] == ftype and (only is None or f["id"] in only or ftype == "message")]
        if not items:
            continue
        out += [f"### {title}", ""]
        for fact in items:
            out += [line for line in render_fact(fact) if line != ""]
        out.append("")
    if elsewhere:
        out += ["### Stated in full by another writer (refer to these by name only; never describe them)", ""]
        for ftype, title in order[:3]:
            names = [f["name"] for f in elsewhere if f["type"] == ftype]
            if names:
                out.append(f"- {title}: " + "; ".join(names))
        out.append("")
    if errata:
        out += ["## Corrections (checked against the code; they override any fact above)", ""]
        out += [f"- {e.get('correction')}" + (f" (was: {(e.get('claim') or '')[:160]})" if e.get("claim") else "") for e in errata]
        out.append("")
    return out


def render_outline(plan: dict, facts: List[dict], part_indexes: Optional[set] = None) -> List[str]:
    by_id = {f["id"]: f for f in facts}
    owned: Dict[str, List[str]] = {}
    for fid, title in plan["allocation"].items():
        owned.setdefault(title, []).append(fid)
    slots: Dict[str, List[dict]] = {}
    for slot in plan["slots"]:
        slots.setdefault(slot["section"], []).append(slot)
    out = ["## Outline: what goes where (each fact is stated in full only in its home section)", ""]
    for part in plan["parts"]:
        if part.get("preamble"):
            continue
        mine = part_indexes is None or part["index"] in part_indexes
        for title in part["sections"]:
            section = next(s for s in plan["sections"] if s["title"] == title)
            if not mine:   # another writer's section: its heading only, so this writer knows where it is
                out.append(f"{'#' * (section['level'] + 1)} {title}  (another writer's part)")
                continue
            guide = SECTION_GUIDE["glossary"] if is_glossary(section) else SECTION_GUIDE.get(section["key"], GENERIC_GUIDE)
            out.append(f"{'#' * (section['level'] + 1)} {title}")
            out.append(f"- How: {guide}")
            if is_glossary(section) and section["level"] == 2 and glossary_terms(plan.get("names") or {}):
                out.append("- Terms: " + "; ".join(glossary_terms(plan["names"])) + " (define each one; add the "
                           "business terms the other sections use, such as rate plans, charges and payment states)")
            ids = owned.get(title, [])
            if ids:
                out.append("- Home of: " + "; ".join(f"{fid} {by_id[fid]['name']}" for fid in ids))
            out += inventory_instructions([by_id[fid] for fid in ids if by_id[fid].get("inventory")])
            for slot in slots.get(title, []):
                if slot.get("journey"):
                    topic = f"journey {slot['journey']} {by_id[slot['journey']]['name']}: its steps and decisions in order"
                else:
                    name = re.sub(r"(?i)\s*diagram\s*$", "", slot["alt"]).strip()
                    topic = f"\"{name}\"" + (f" ({slot['spec']})" if slot.get("spec") else "") + "; put a short #### heading or sentence before it that names it"
                out.append(f"- Diagram here (the draft's \"{slot['alt']}\"): show {topic}.")
            out.append("")
        if not mine:
            out.append("")
    return out


def inventory_instructions(items: List[dict]) -> List[str]:
    """What a section that is home to inventory items (read from the code: roles, background jobs, menus) must do with
    them: name every one, in words, never grouped into families (the gate checks each name)."""
    kinds = {f["inventory"] for f in items}
    out = []
    if "role" in kinds:
        out.append("- Roles from the code's role list: give every role listed under Roles its own bullet or paragraph, "
                   "by its on-screen label, with what the facts say it does. Never group roles into families "
                   "(\"recruiting staff\", \"clinical roles\"); when the facts say nothing more of a role, one sentence "
                   "naming it is enough. Never guess what a role does from its name.")
    if "job" in kinds:
        out.append("- Automated processes: after the rules, a bold label **Automated processes** and one bullet per "
                   "background job listed under Automated processes (name it in words, never its code name), grouped "
                   "by behaviour: what people see of it (notifications, records created or changed), how often it "
                   "runs, and where its schedule is kept. Say plainly when a job is not scheduled in the code. For a "
                   "job marked mixed, state only the business outcome.")
    if "nav" in kinds or "unlinked" in kinds:
        out.append("- Menus: name every menu entry listed under Menu entries, by its label, with what it opens. An "
                   "entry that opens an outside site is a link to that site: never describe its screens or forms as "
                   "part of this application. Describe a screen as reachable from the menu only when an entry leads "
                   "to it; for the screens no menu entry opens, say that no menu opens them.")
    return out


def render_names(plan: dict) -> List[str]:
    out = ["## Names (call each thing by exactly one name, everywhere)", ""]
    for key, values in plan["names"].items():
        if values and not key.startswith("glossary"):
            out.append(f"- {key.capitalize()}: " + "; ".join(values))
    out += ["- Role and function names that look like code constants or technical components may be written in "
            "business form (for example a role ADMIN as \"Administrator\"); pick one form and use it everywhere.", ""]
    return out


FIELD_LINE_RE = re.compile(r"^\s*\*\*([^*\n]{2,60}):\*\*[ \t]*(.*?)[ \t]*$", re.M)
DRAFT_OPENING_MARK = "The draft's opening:"   # heads the opening block of a writing packet


def v0_opening(plan: dict, state: dict) -> str:
    """The draft's opening when the writer keeps it (golden FSDs reuse its field values and overview sentences word
    for word, and a rewritten opening lost them); empty for a template draft, a service sub-run (its opening is the
    service template), an opening with fewer than 3 field labels, or a placeholder overview: then today's opening."""
    preamble = plan["skeleton"].get("preamble", "")
    if state.get("template_draft") or state.get("scope") or "To be written from" in preamble:
        return ""
    return preamble if len(FIELD_LINE_RE.findall(preamble)) >= 3 else ""


def v0_preamble_fields(plan: dict, state: dict) -> List[Tuple[str, str]]:
    """The (label, value) pairs of the draft's opening the writer keeps word for word (Analysis Date becomes today)."""
    return [(label.strip(), value) for label, value in FIELD_LINE_RE.findall(v0_opening(plan, state))
            if value and label.strip().lower() != "analysis date"]


STANDARD_EXCLUSIONS = ("This document excludes technical implementation details including programming languages, "
                       "frameworks, database schemas, system architecture, performance metrics, infrastructure "
                       "requirements, and deployment specifications")
STANDARD_AUDIENCE = ("Business managers, product owners, business analysts, compliance officers, end users, "
                     "stakeholders, operations staff")


def kept_opening_instructions(opening: str) -> str:
    """What the writer of part 00 does with the draft's opening it keeps: its fields word for word, the standard
    audience and exclusions added when the draft has none (SF-182: the golden opening states both), and an Executive
    Overview completed from the facts."""
    text = ("Part 00 is the opening. Keep the draft's opening below: its title line, and every field label with its "
            "value word for word and in its order, except **Analysis Date:**, which becomes today, "
            f"{datetime.now().strftime('%B %d, %Y')}. Keep the sentences of its Executive Overview; change only a "
            "sentence that contradicts the facts or the Corrections, or that names code (a class, method, table or "
            "file name), and rewrite that one in business words from the facts. Add sentences only from the facts: "
            "make the Executive Overview name who uses the system and any party that never signs in, every business "
            "function in scope, and what the system does not do, each when the facts give it.")
    missing = [(label, value) for label, value in (("Intended Audience", STANDARD_AUDIENCE),
                                                   ("Scope Exclusions", STANDARD_EXCLUSIONS))
               if not re.search(rf"(?i)\*\*{label}:\*\*", opening)]
    if missing:
        text += " After the draft's last field, add " + " and ".join(
            f"**{label}:** {value}" for label, value in missing) + ", word for word."
    return text


def write_packet(root: Path, state: dict, n: int, writer: int, writers: int, part_indexes: set) -> Path:
    plan = read_json(root / "plan.json")
    facts, errata = load_facts(root)
    folder = part_dir(root, n)
    lines = [f"# Writing packet: version {n}, writer {writer} of {writers}", "",
             f"Write these parts of the FSD, in this order, each with one `write` call to its file. The script joins "
             f"the parts and appends the closing footer itself.", "",
             "| Part | File | Must contain these headings, exactly and in this order | At most |", "|---|---|---|---|"]
    for part in plan["parts"]:
        if part["index"] not in part_indexes:
            continue
        heads = "opening (no `##` heading)" if part.get("preamble") else "<br>".join(f"`{h}`" for h in part["headings"])
        lines.append(f"| {part['index']:02d} | `{folder / part['file']}` | {heads} | {part['target_words']} words |")
    lines.append("")
    opening = v0_opening(plan, state) if 0 in part_indexes else ""
    if opening:
        fence = "`" * max([3] + [len(run) + 1 for run in re.findall(r"`+", opening)])
        lines += [kept_opening_instructions(opening), "", DRAFT_OPENING_MARK, "", fence + "markdown", opening, fence, ""]
    elif 0 in part_indexes:
        preamble = plan["skeleton"]["preamble"]
        labels = re.findall(r"^\s*(\*\*[^*\n]{2,60}:\*\*)", preamble, re.M)
        title = next((line for line in preamble.split("\n") if re.match(r"^#\s", line)), "")
        lines += ["Part 00 is the opening: " + (f"keep the title line `{title}`; " if title else "")
                  + ("keep these field labels in this order: " + ", ".join(labels) + "; " if labels else "")
                  + "give **System/Application Name:** the application's business name and a short type in brackets; keep the "
                  "standard values of **Document Purpose:**, **Source of Analysis:**, **Scope Exclusions:** and **Intended Audience:** "
                  "word for word as below unless the draft states different ones; give **Analysis Date:** as Month DD, YYYY. Then a line "
                  "`---`, then `**Executive Overview**` and one paragraph of 5-8 sentences, one fact each: what the system is for, its key "
                  "capabilities, its users, and the value it gives. No technology names.",
                  "Standard values: Document Purpose: Business Functional Specification | Source of Analysis: Reverse engineering "
                  "from application source code, component documentation, and assembly specifications | Scope Exclusions: "
                  + STANDARD_EXCLUSIONS + " | Intended Audience: " + STANDARD_AUDIENCE, ""]
    parts_arg = f" --parts {','.join(str(i) for i in sorted(part_indexes))}" if writers > 1 else ""
    lines += [f"When all parts are written, run `{V3_SCRIPT} check-draft --work-root {shlex.quote(str(root))} --version {n}"
              f"{parts_arg}` and fix every error it prints.", ""]
    lines += render_outline(plan, facts, part_indexes if writers > 1 else None)
    lines += render_names(plan)
    if writers > 1:
        # only the facts this writer states (and the journeys its diagrams draw); other writers' functions, roles
        # and journeys by name only, so no two writers describe the same thing
        mine = {title for part in plan["parts"] if part["index"] in part_indexes for title in part["sections"]}
        owned_ids = {fid for fid, title in plan["allocation"].items() if title in mine}
        owned_ids |= {slot["journey"] for slot in plan["slots"] if slot.get("journey") and slot["section"] in mine}
        elsewhere = [f for f in facts if f["type"] in ("function", "role", "journey") and f["id"] not in owned_ids]
        lines += render_facts_block(facts, errata, owned_ids, elsewhere)
    else:
        lines += render_facts_block(facts, errata)
    left_out = (read_json(root / "facts.json") or {}).get("inventory_left_out") or {}
    if left_out.get("technical_jobs") or left_out.get("excluded_roles"):
        lines += [f"Left out of this document on purpose: {len(left_out.get('technical_jobs') or [])} technical background "
                  f"job(s) (the technical specification covers them) and {len(left_out.get('excluded_roles') or [])} "
                  "role-list entries that are not people. Do not describe them.", ""]
    path = root / "packets" / f"v_{n}_w{writer}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, ("\n".join(lines) + "\n").encode("utf-8"))
    return path


def assemble(root: Path, n: int) -> Tuple[str, List[Tuple[str, int, int]]]:
    """Join the parts (and the draft's footer) into versions/v_<n>.md; returns the text and part line spans."""
    plan = read_json(root / "plan.json")
    folder = part_dir(root, n)
    chunks, spans, line = [], [], 1
    for part in plan["parts"]:
        path = folder / part["file"]
        text = path.read_text(encoding="utf-8").strip("\n") if path.is_file() else ""
        if not text:
            continue
        count = text.count("\n") + 1
        spans.append((part["file"], line, line + count - 1))
        chunks.append(text)
        line += count + 1
    footer = plan["skeleton"].get("footer", "")
    if footer and not (chunks and chunks[-1].rstrip().endswith(footer.split("\n")[-1].strip())):
        chunks.append(footer)
    text = "\n\n".join(chunks) + "\n"
    write_atomic(version_file(root, n), text.encode("utf-8"))
    return text, spans


def where(spans: List[Tuple[str, int, int]], line: int) -> str:
    for name, first, last in spans:
        if first <= line <= last:
            return f"{name} line {line - first + 1}"
    return f"line {line}"


def mermaid_nodes(body: List[str]) -> int:
    """Approximate number of distinct nodes (or participants) in a mermaid block."""
    keywords = {"flowchart", "graph", "subgraph", "end", "direction", "click", "td", "tb", "lr", "rl", "bt",
                "sequencediagram", "participant", "actor", "note", "loop", "alt", "else", "opt", "par", "and",
                "statediagram", "state", "classdiagram", "erdiagram", "journey", "section", "title"}
    if body and re.match(r"^\s*sequenceDiagram", body[0]):
        names = set()
        for line in body[1:]:
            m = re.match(r"^\s*(?:participant|actor)\s+(\S+)", line)
            if m:
                names.add(m.group(1))
            names.update(re.findall(r"^\s*([\w ]+?)\s*-{1,2}>>?", line))
        return len(names)
    ids = set()
    for line in body[1:]:
        line = re.sub(r'"[^"]*"', '""', line)
        line = re.sub(r"\|[^|]*\|", " ", line)
        line = re.sub(r"((?<![-=.])>|\(\(|\[\[|\[\(|\{\{|\[|\(|\{)[^\]\)\}]*(\]\]|\)\]|\)\)|\}\}|\]|\)|\})", " ", line)
        for token in re.split(r"-->|---|-\.->|==>|-\.-|--|&|;|\s", line):
            token = token.strip()
            if re.fullmatch(r"[A-Za-z_][\w]*", token) and token.lower() not in keywords:
                ids.add(token)
    return len(ids)


def mermaid_disconnected(body: List[str]) -> List[str]:
    """Flowchart nodes that are defined but never joined by an arrow."""
    if not body or not re.match(r"^\s*(flowchart|graph)\b", body[0]):
        return []
    defined, linked = [], set()
    for line in body[1:]:
        bare = re.sub(r'"[^"]*"', '""', line)
        bare = re.sub(r"\|[^|]*\|", " ", bare)
        bare = re.sub(r"((?<![-=.])>|\(\(|\[\[|\[\(|\{\{|\[|\(|\{)[^\]\)\}]*(\]\]|\)\]|\)\)|\}\}|\]|\)|\})", " ", bare)
        ids = [tok for tok in re.split(r"-->|---|-\.->|==>|-\.-|--|&|;|\s", bare) if re.fullmatch(r"[A-Za-z_]\w*", tok.strip() or "-")]
        ids = [i for i in ids if i.lower() not in {"subgraph", "end", "direction", "td", "lr", "tb", "rl", "bt", "click"}]
        if re.search(r"-->|---|-\.->|==>|-\.-|--", bare):
            linked.update(ids)
        else:
            defined.extend(ids)
    return [i for i in dict.fromkeys(defined) if i not in linked]


TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"“(])")
COMPOUND_WORDS = 34


def compound_sentences(lines: List[str]) -> List[Tuple[int, int]]:
    """(line, words) of prose sentences long enough to hold two facts; quoted messages are not counted."""
    out = []
    for index, line in outside_fences(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "|", "![", "```")):
            continue
        prose = DOUBLE_QUOTED_TEXT_RE.sub("Q", re.sub(r"\*\*[^*]+\*\*", "L", stripped))
        for sentence in SENTENCE_SPLIT_RE.split(prose):
            count = len(re.findall(r"[A-Za-z0-9']+", sentence))
            if count > COMPOUND_WORDS:
                out.append((index + 1, count))
    return out


BACKREF_START_RE = re.compile(r"^(?:it|this|these|that|those|such)\b", re.I)
TITLED_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\*\*[^*]+\*\*\s*[—–:-]\s*\S")


def merged_sentences(lines: List[str]) -> Tuple[List[int], List[int], List[int]]:
    """Lines whose sentences the evaluation merges: under 10 words, back-references, multi-sentence label bullets."""
    short, backref, packed = [], [], []
    for index, line in outside_fences(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "|", "![", "```")) or re.fullmatch(r"\*\*[^*]+\*\*:?", stripped):
            continue
        if re.match(r"^\*\*[^*]+:\*\*", stripped):  # opening field lines
            continue
        if re.fullmatch(r"[-*_]{3,}", stripped) or re.fullmatch(r"[A-Za-z][\w /&'-]{0,40}:", stripped):  # rules and label-only lines (`Decisions:`)
            continue
        body = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", stripped)
        body = re.sub(r"^\*\*[^*]+\*\*\s*[—–:-]\s*", "", body)
        prose = DOUBLE_QUOTED_TEXT_RE.sub(lambda m: re.sub(r"[.!?]", "", m.group(1)), body)  # a quoted message counts its words
        sentences = [x for x in SENTENCE_SPLIT_RE.split(prose) if x.strip()]
        if TITLED_BULLET_RE.match(stripped) and len(sentences) > 1:
            packed.append(index + 1)
        for k, sentence in enumerate(sentences):
            if len(re.findall(r"[A-Za-z0-9']+", sentence)) < 10:
                short.append(index + 1)
            if (k > 0 or not TITLED_BULLET_RE.match(stripped)) and BACKREF_START_RE.match(sentence.strip()):
                backref.append(index + 1)
    return short, backref, packed


LIST_RE = re.compile(r"\b(?:shows?|showing|lists?|listing|offers?|displays?|columns?|fields?|entries|menu|tiles?|buttons?|tabs?"
                     r"|asks? for|headed)\b[^.]*?(?:[^,]+,){2,}[^,]+\b(?:and|or)\b", re.I)


def list_packed_sentences(lines: List[str]) -> List[int]:
    """Lines with a sentence of 22+ words that carries a list of three or more items: the statement and its specifics
    are judged as one unit, and the reference usually states only the statement."""
    out = []
    for index, line in outside_fences(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "|", "![", "```")) or re.match(r"^\*\*[^*]+:\*\*", stripped):
            continue   # headings, tables, diagrams and the opening field lines
        body = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", stripped)
        body = re.sub(r"^\*\*[^*]+\*\*\s*[—–:-]\s*", "", body)
        prose = DOUBLE_QUOTED_TEXT_RE.sub("Q", body)
        for sentence in SENTENCE_SPLIT_RE.split(prose):
            if 22 <= len(re.findall(r"[A-Za-z0-9']+", sentence)) <= 120 and LIST_RE.search(sentence[:900]):
                out.append(index + 1)
                break
    return out



# A sentence that names a limit, a check or a message without giving it ("the fields have length limits", "an error is
# shown") is judged only partly right against a reference that states the value or the message's words.
VAGUE_RE = re.compile(
    r"(?i)\b(?:length|size|character|value|format|range) (?:limits?|rules?|checks?|constraints?|restrictions?)\b"
    r"|\bhas (?:a )?(?:maximum|minimum|limit)\b|\bwithin (?:the )?(?:allowed|permitted|set) (?:limits?|range)\b"
    r"|\b(?:an?|the) (?:error|warning|confirmation|success|failure|validation) (?:message |banner |notice |box )?(?:is |are )?(?:shown|displayed|returned)\b"
    r"|\bshows? (?:an?|the) (?:error|warning|confirmation|success) (?:message|banner|box)\b"
    r"|\b(?:certain|appropriate|relevant|various|applicable|corresponding) (?:rules?|limits?|values?|checks?|messages?|conditions?|criteria)\b"
)


def vague_sentences(lines: List[str]) -> List[int]:
    """Lines with a sentence that names a limit, check or message but gives no value (no digit, no quoted text)."""
    out = []
    for index, line in outside_fences(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "|", "![", "```")) or re.match(r"^\*\*[^*]+:\*\*", stripped):
            continue
        body = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", stripped)
        for sentence in SENTENCE_SPLIT_RE.split(body):
            if not VAGUE_RE.search(sentence):
                continue
            if re.search(r"\d", sentence) or re.search(r"[\"“”‘’]|'[^']{3,}'", sentence):
                continue   # it states a value or quotes the message
            out.append(index + 1)
            break
    return out

FACT_PRESENT_SHARE = 0.6   # a fact is described where this share of its key terms meets in one paragraph
NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
NUMBER_RE = re.compile(r"\d+(?:[.,:]\d+)*")


def _unquoted(text: str) -> str:
    """The text without its quoted messages (their words and numbers are the messages' own) and journey step labels."""
    return re.sub(r"(?im)^\s*step \d+:", " ", DOUBLE_QUOTED_TEXT_RE.sub(" ", SINGLE_QUOTED_RE.sub(" ", text)))


# Code patterns in a fact's text: their digits and words are the code's, not values a business reader sees
# (`/^[A-Za-z0-9_]{3,32}$/` is "3 to 32 characters", not the values 0, 9 and 3,32).
REGEX_LITERAL_RE = re.compile(r"(?<![\w.])/(?=[^/\s]*[\^$\\\[\]{}()+*?|])[^/\n]{1,200}/[gimsuy]*")
CODE_PATTERN_RES = (
    re.compile(r"\b[a-z][\w+.-]*://\S+", re.I),                                   # URLs
    re.compile(r"(?<![\w/])/(?:[\w{}:.<>*-]+/?)+"),                                # routes and paths: /api/bookings/{id}
    re.compile(r"\b[\w.-]*[\w-]\.(?:php\d?|js|ts|jsx|tsx|py|java|cs|vb|json|db|sqlite3?|sql|xml|ya?ml|properties|config"
               r"|ini|env|html?|jsp|aspx?|cshtml|vbhtml|md|txt|csv|log|lock|sh|bat)\b", re.I),   # file names
    re.compile(r"\b[\w.-]+:\d{2,5}\b"),                                            # host:port
    re.compile(r"\{\d*,?\d*\}"),                                                   # regex quantifiers
    re.compile(r"\[[^\]\s]{1,60}\]"),                                              # regex character classes
    re.compile(r"\b\w*_\w*\b"),                                                    # snake_case and CONSTANT_NAMES
)
# Numbers a business reader would not see: HTTP statuses, ports, bit and hash sizes
TECHNICAL_NUMBER_RE = re.compile(
    r"\b(?:HTTP(?:/[\d.]+)?|status(?:\s+code)?|returns?|returning|responds?\s+with|answers?(?:\s+with)?|code)\s*:?\s*\d{3}\b"
    r"|\bport\s*:?\s*\d+|:\d{2,5}\b|\b(?:SHA|MD|AES|RSA|HS|RS|ES|UTF|ISO|CRC|base)[-\s]?\d+\b|\b\d+[-\s]?bits?\b", re.I)
# Numbers that are: a value next to a unit or business noun ("30 days", "3 to 32 characters", "15%", "$20")
BUSINESS_UNIT = (r"(?:days?|nights?|hours?|hrs?|minutes?|mins?|seconds?|secs?|weeks?|months?|years?|characters?|chars?"
                 r"|letters?|digits?|%|percent|per\s?cent|rooms?|items?|times|guests?|people|persons?|adults?|children"
                 r"|attempts?|tries|decimal\s+places?|places?|records?|results?|entries|rows?|lines?|copies|books?"
                 r"|bookings?|reservations?|orders?|products?|seats?|passengers?|tickets?|units?|pieces?|words?|pages?"
                 r"|stars?|points?|loans?|members?|accounts?|users?|requests?|payments?|invoices?|dollars?|euros?"
                 r"|pounds?|rupees?|cents?|usd|eur|gbp|inr)")
BUSINESS_NUMBER_RE = re.compile(
    r"(?<![\w.,])(\d+(?:[.,]\d+)*)(?:\s*(?:-|–|to|and|or|through)\s*(\d+(?:[.,]\d+)*))?\s*(?:-\s*)?" + BUSINESS_UNIT
    + r"(?![a-z])|[$€£₹]\s?(\d+(?:[.,]\d+)*)", re.I)
# an integration that is the application's own storage (by its name or its kind) or a library inside it
STORAGE_NAME_RE = re.compile(r"\b(?:database|data\s?store|db|cache|sqlite|mysql|mariadb|postgres\w*|sql server|h2|mongo\w*"
                             r"|redis|localdb|file system)\b", re.I)
INTERNAL_KIND_RE = re.compile(r"\bkind:\s*(?:database|data\s?store|storage|file|files|cache|persistence)\b"
                              r"|\bdirection:\s*internal\b", re.I)
TASK_KIND_RE = re.compile(r"\bkind:\s*(?:job|cli|task|startup|start-up)\b", re.I)   # an action nobody clicks


def _strip_code(text: str) -> str:
    """`text` without regex literals (each range quantifier {m,n} kept as "m to n characters"), URLs, paths,
    file names, host:port, quantifiers, character classes, code identifiers and technical numbers."""
    def literal(match: re.Match) -> str:
        ranges = re.findall(r"\{(\d+),(\d+)\}", match.group(0))
        return " ".join(f"{low} to {high} characters" for low, high in ranges) or " "
    text = REGEX_LITERAL_RE.sub(literal, str(text))
    for pattern in CODE_PATTERN_RES:
        text = pattern.sub(" ", text)
    return TECHNICAL_NUMBER_RE.sub(" ", text)


def business_numbers(text: str) -> set:
    """The numbers in `text` a business reader would see: next to a unit or business noun, or after a currency sign."""
    found = set()
    for match in BUSINESS_NUMBER_RE.finditer(_strip_code(text)):
        found.update(g for g in match.groups() if g)
    return found


FACT_FILLER_WORDS = frozenset("there here once other others example such some every non via etc still just same "
                              "either neither whether instead".split())


def _words(text: str) -> set:
    """The stems of `text` once code patterns, placeholders ({id}, <name>), camelCase joins and filler words are
    taken out."""
    text = re.sub(r"\{[^}\s]*\}|<[^>\s]*>", " ", _strip_code(text))
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return _bag(" ".join(w for w in re.findall(r"[A-Za-z]+", text) if w.lower() not in FACT_FILLER_WORDS))


def _name_core(name: str) -> str:
    """A long name's leading clause: up to its first ';', ' (', ' — ', ',' or ' and ', or the label before a ':'
    ("Sign out: forgets the session ..." and "Sign out and clear the session" are "Sign out")."""
    label = re.match(r"^([^:]{3,40}):\s", name)
    if label and len(label.group(1).split()) <= 4:
        return label.group(1)
    return re.split(r";|\s\(|\s[—–]\s|,|\sand\s", name, maxsplit=1)[0]


RULE_NAME_SUPPORT = 0.34   # a rule found by its name words also needs this share of its other body words nearby
LIMITATION_SHARE = 0.5     # a limitation is a sentence, reworded more freely than a name
RULE_BODY_SHARE = 0.5      # a rule found by the words of its name and body, when they are more than ten
# a compound limitation ("no lockout after failed sign-ins, and the interface has no tokens") is often written as
# one list item per part: each part may be found on its own
LIMITATION_CLAUSE_RE = re.compile(r",\s*(?:and|but|so|because|while|whereas)\s+|\s+(?:but|because|whereas)\s+"
                                  r"|\s+and\s+(?=(?:the|there|it|no|they|its|nothing|nobody)\b)|:\s+|\s+[—–]\s+", re.I)


class Route(NamedTuple):
    """One way a fact can be found: `share` of its words, numbers and quoted texts together, and RULE_NAME_SUPPORT
    of its `support` words, in one paragraph of its home section (of the whole document when `anywhere`)."""
    words: set
    numbers: set = set()
    quoted: set = set()
    anywhere: bool = False
    support: set = set()
    share: float = FACT_PRESENT_SHARE
    items: bool = False   # each list item is a unit of its own


def _word_share(count: int, base: float = FACT_PRESENT_SHARE) -> float:
    """The share of `count` words that must meet: a long list of words is reworded more, and even part of it meeting
    in one paragraph is specific."""
    return base if count <= 5 else min(base, 0.5) if count <= 9 else min(base, 0.4)


def fact_terms(fact: dict) -> List[Route]:
    """The ways a fact can be found (any one is enough). Numbers are values a business reader sees (with a unit,
    after a currency sign); quoted texts are messages (two words or more, not code). A rule is found by its values,
    by its messages anywhere (the writer quotes a message where its rule is described), by the words of its name
    and body together, or by the words of its name backed by some words of its body (a two-word name alone is found
    almost anywhere). A limitation is found, within one list item, by the words of its first clause (uncut, not the
    80-character name), part by part, or by a smaller share of all its words. Any other fact: the words of its name
    (or of its leading clause) with the values of its body, plus, for an integration, entity or job, the words of
    its purpose (a technology name is renamed in business words); only a journey keeps its quoted texts (its
    decision messages): elsewhere they are screen labels and messages, which the message check covers."""
    raw = str(fact.get("body", ""))
    quoted = {normalize(q) for q in quoted_messages(raw)
              if " " in q.strip() and re.search(r"[a-z]{2}", q, re.I) and not re.search(r"[<>{}=\\_]|[a-z][A-Z]", q)}
    body = _unquoted(raw)
    numbers = business_numbers(body)
    name = _words(fact["name"])
    if fact["type"] == "limitation":   # its first clause, without asides in brackets, part by part
        first = re.sub(r"\([^()]*\)", " ", body.split(";")[0] if body.strip() else fact["name"])
        parts = [_words(p) for p in LIMITATION_CLAUSE_RE.split(first)]
        parts = [p for p in parts if len(p) >= 3] or [_words(first)]
        return [Route(p, share=_word_share(len(p), LIMITATION_SHARE), items=True) for p in parts + [_words(body)] if p]
    if fact["type"] == "rule":
        said = _words(body)
        # a leading label ("Scope:", "System context:", "Refusal:") files the rule; the words after it name it
        name = _words(re.sub(r"^\s*[A-Za-z][\w -]{1,24}:\s+(?=\S)", "", fact["name"])) or name
        everything = len(name | said) + len(numbers) + len(quoted)
        routes = [Route(name | said, numbers, quoted, share=FACT_PRESENT_SHARE if everything <= 10 else RULE_BODY_SHARE)]
        if numbers or quoted:
            routes.append(Route(set(), numbers, quoted))
        if quoted:
            routes.append(Route(set(), quoted=quoted, anywhere=True))
        if len(name) >= 2:
            routes.append(Route(name, support=said - name))
        if len(name) >= 3:   # a name of three words or more, said in full, identifies the rule on its own
            routes.append(Route(name, share=1.0))
        return routes
    if fact["type"] != "journey":   # a journey's quoted texts are its decision messages, quoted in its description
        quoted = set()
    routes = [Route(name, numbers, quoted, share=_word_share(len(name)))]
    purpose = _words(body.split(";")[0]) if fact["type"] in ("integration", "entity", "job") else set()
    if len(purpose) >= 3:   # a technology or code name is renamed in business words: its purpose stays
        routes.append(Route(purpose, numbers, share=_word_share(len(purpose), 0.5)))
    core = _words(_name_core(fact["name"]))
    if len(core) >= 2 and core != name:   # a name with a trailing detail ("List all stays, newest first")
        routes.append(Route(core, numbers, quoted, share=_word_share(len(core))))
    return routes


def _same_word(a: str, b: str) -> bool:
    """One stem is a prefix of the other: by any length from five letters ("chang" and "change", "compar" and
    "comparison"), by at most two letters from four ("genr" and "genre"), by an inflection from three ("add",
    "adds")."""
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if len(short) < 3 or not long_.startswith(short):
        return False
    rest = long_[len(short):]
    return len(short) >= 5 or (len(short) == 4 and len(rest) <= 2) or rest in ("s", "es", "d", "ed", "ing")


def _word_hits(words: set, said: set, by_prefix: Dict[str, set]) -> int:
    """How many of `words` are said: the same stem, or the same word by _same_word, so inflections need no stemmer
    of their own."""
    return sum(1 for word in words
               if word in said or (len(word) >= 3 and any(_same_word(word, s) for s in by_prefix.get(word[:3], ()))))


_PARAGRAPH_CACHE: Dict[Tuple[str, bool], list] = {}
LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")


def _paragraphs(text: str, items: bool = False) -> list:
    """(flat text, numbers said, stems said, stems by three-letter prefix) per paragraph; blank lines, headings and
    diagrams end a paragraph, and a bold label on a line of its own ("**Add a room type**") joins the paragraph it
    heads. With `items`, each list item is a unit of its own (a list of limitations holds one per item)."""
    if (text, items) in _PARAGRAPH_CACHE:
        return _PARAGRAPH_CACHE[(text, items)]
    chunks, current, last = [], [], -2
    for index, line in outside_fences(text.split("\n")):
        if not line.strip() or re.match(r"^#{1,6}\s", line) or index != last + 1:
            if not re.fullmatch(r"\s*(?:[-*+]\s+)?\*\*[^*]{1,80}\*\*[.:]?\s*", "\n".join(current)):
                chunks.append("\n".join(current))
                current = []
        elif items and LIST_ITEM_RE.match(line) and current:
            chunks.append("\n".join(current))
            current = []
        if line.strip() and not re.match(r"^#{1,6}\s", line):
            current.append(line)
        last = index
    chunks.append("\n".join(current))
    out = []
    for paragraph in chunks:
        if not paragraph.strip():
            continue
        bare = _unquoted(paragraph)
        said_words = set(re.findall(r"[a-z]+", bare.lower()))
        have = set(NUMBER_RE.findall(bare)) | {str(i) for i, w in enumerate(NUMBER_WORDS) if w in said_words}
        stems = _bag(bare)
        by_prefix: Dict[str, set] = {}
        for stem in stems:
            if len(stem) >= 3:
                by_prefix.setdefault(stem[:3], set()).add(stem)
        out.append((normalize(paragraph), have, stems, by_prefix))
    if len(_PARAGRAPH_CACHE) > 64:
        _PARAGRAPH_CACHE.clear()
    _PARAGRAPH_CACHE[(text, items)] = out
    return out


def route_hits(route: Route, paragraph: tuple) -> int:
    """How many of a route's terms (words, numbers, quoted texts) the paragraph says."""
    flat, have, stems, by_prefix = paragraph
    return (_word_hits(route.words, stems, by_prefix) + len(route.numbers & have)
            + sum(1 for q in route.quoted if q in flat))


def route_met(route: Route, paragraph: tuple) -> bool:
    """The route's share of terms is in the paragraph, with RULE_NAME_SUPPORT of its support words when it has
    three or more."""
    total = len(route.words) + len(route.numbers) + len(route.quoted)
    if route_hits(route, paragraph) < route.share * total:
        return False
    if len(route.support) < 3:   # too few other words to ask for
        return True
    return _word_hits(route.support, paragraph[2], paragraph[3]) >= RULE_NAME_SUPPORT * len(route.support)


def fact_present(fact: dict, text: str, whole: Optional[str] = None) -> bool:
    """True when `text` (the fact's home section) names the fact, or when one route of its key terms (fact_terms)
    is met in one paragraph; an `anywhere` route looks in `whole` (the document, default `text`). Code patterns,
    technical numbers and inflections do not count against a fact stated in business words."""
    if normalize(fact["name"]) and normalize(fact["name"]) in normalize(text):
        return True
    routes = [r for r in fact_terms(fact) if r.words or r.numbers or r.quoted]
    if not routes:
        return True   # nothing a business reader could find: nothing to require
    return any(route_met(route, p) for route in routes
               for p in _paragraphs(whole if route.anywhere and whole else text, route.items))


def storage_fact(fact: dict) -> bool:
    """An integration that is the application's own storage (its database, data files, cache), or a library inside
    it (direction internal): neither is a connection to an outside system."""
    return fact["type"] == "integration" and bool(STORAGE_NAME_RE.search(fact["name"])
                                                  or INTERNAL_KIND_RE.search(fact.get("body", "")))


def section_bodies(text: str) -> Dict[str, str]:
    """Each title's text: its heading to the next heading of the same or a higher level (first of a repeated title)."""
    sections = draft_skeleton(text)["sections"]
    bodies: Dict[str, str] = {}
    for k, s in enumerate(sections):
        if s["title"] not in bodies:
            end = next((j for j in range(k + 1, len(sections)) if sections[j]["level"] <= s["level"]), len(sections))
            bodies[s["title"]] = "\n\n".join(x["text"] for x in sections[k:end])
    return bodies


def missing_facts(plan: dict, facts: List[dict], text: str, folder: Path) -> List[Tuple[dict, str]]:
    """(fact, home section) for each non-message fact not described in its home section; the home's text runs from
    its heading to the next heading of the same or a higher level (the whole text when the heading is missing).
    Limitations, scope rules, jobs and start-up or command-line actions may be stated anywhere (writers gather them
    in a known-limitations block, the overview or a section on background tasks).
    Storage integrations (and libraries inside the application) are skipped rather than matched on "keeps its own
    records": the writer is told to say only that the system keeps its own records, a sentence that holds none of
    the fact's own words (database, file, product names) and fits every application alike, so matching it would
    prove nothing; what is stored is checked through the entity facts.
    Facts whose part is not written yet are skipped: the missing part is reported on its own."""
    bodies = section_bodies(text)
    part_of = {t: p["file"] for p in plan["parts"] for t in p["sections"]}
    out = []
    for fact in facts:
        home = plan["allocation"].get(fact["id"], "")
        if fact["type"] == "message" or home not in part_of or not (folder / part_of[home]).is_file() or storage_fact(fact) \
                or (fact.get("inventory") and not fact.get("from_collector")):
            continue   # an item only the inventory found is checked by name (missing_inventory); a collector's fact
            #            that the inventory also lists keeps its full check (capabilities, purpose)
        wide = (fact["type"] in ("limitation", "job") or (fact["type"] == "rule" and fact.get("kind") == "scope")
                or (fact["type"] == "action" and bool(TASK_KIND_RE.search(fact.get("body", "")))))
        if not fact_present(fact, text if wide else bodies.get(home, text), text):
            out.append((fact, home))
    return out


PART_SHRINK_LIMIT = 0.85    # a fix round's part keeps at least this share of its base version's words
PART_SHRINK_MIN_WORDS = 60  # ... unless it lost fewer words than this


def shrunk_parts(root: Path, state: dict, n: int, plan: dict, folder: Path) -> List[str]:
    """Parts of a fix version that lost more than 15% of their base version's words: a part rewritten to fix a few
    issues dropped correct facts with them (5-10% of the words in several Dec 12-13 fix rounds). A soft error: the
    repair pass restores what was lost, and removing corrected or unsupported claims stays allowed."""
    entry = (state.get("versions") or {}).get(str(n)) or {}
    base = entry.get("base")
    if entry.get("origin") != "fix" or base is None:
        return []
    base_folder = part_dir(root, int(base))
    out = []
    for part in plan["parts"]:
        new, old = folder / part["file"], base_folder / part["file"]
        if not (new.is_file() and old.is_file()):
            continue
        before, after = word_count(old.read_text(encoding="utf-8")), word_count(new.read_text(encoding="utf-8"))
        if before and after < PART_SHRINK_LIMIT * before and before - after >= PART_SHRINK_MIN_WORDS:
            out.append(f"{part['file']} shrank to {round(100 * after / before)}% of its words in v_{base} ({before} -> {after}): "
                       f"restore every correct fact the rewrite dropped (compare with {old}); fix issues with small edits")
    return out


PART_SHORT_RATIO = 0.5      # a written part holds at least this share of its sections' draft words ...
PART_SHORT_MIN_WORDS = 300  # ... when the draft gave them at least this many


def short_parts(plan: dict, facts: List[dict], folder: Path) -> List[str]:
    """Parts written at under half of their sections' draft words. The plan's targets are ceilings and the writers
    (Haiku) come in under them: AT-Notepad (Dec 15) kept 9-19% of the draft in six sections. A soft error that names
    the facts homed there, so the repair pass checks each is stated with its values; it never asks for words (a
    length floor made writers pad, and the draft's own repetition may rightly go)."""
    homes = plan.get("allocation") or {}
    by_id = {f["id"]: f for f in facts}
    out = []
    for part in plan["parts"]:
        draft_words, path = int(part.get("v0_words") or 0), folder / part["file"]
        if part.get("preamble") or draft_words < PART_SHORT_MIN_WORDS or not path.is_file():
            continue
        words = word_count(path.read_text(encoding="utf-8"))
        if words >= PART_SHORT_RATIO * draft_words:
            continue
        sections = set(part["sections"])
        # the draft's own items checked against the code first: they hold what the draft said there
        owned = sorted((fid for fid, home in homes.items() if home in sections and fid in by_id),
                       key=lambda fid: (not fid.startswith(V0_FACT_PREFIX), fid))
        named = ", ".join(f"{fid} '{by_id[fid]['name'][:60]}'" for fid in owned[:6])
        out.append(f"{part['file']} has {round(100 * words / draft_words)}% of the draft's words for "
                   f"{', '.join(part['sections'])} ({draft_words} -> {words}): check that every fact homed there is "
                   f"stated with its values, conditions and messages" + (f" ({named})" if named else "")
                   + "; add facts, never filler")
    return out


INVENTORY_KIND_WORDS = {"role": "role", "job": "automated process", "nav": "menu entry"}


def inventory_named(fact: dict, text: str) -> bool:
    """An inventory item is named when its label is in the text, or, in one paragraph, three quarters of the words of its
    label or of its code name split into words (camelCase, snake_case: "Office Eval" for OFFICE_EVAL, inflections
    allowed). Lenient on purpose: the check asks only that each item is there."""
    if normalize(fact.get("label") or fact["name"]) in normalize(text) or normalize(fact["name"]) in normalize(text):
        return True
    module = inventory_module()
    candidates = [_bag(fact.get("label") or fact["name"]), _bag(" ".join(module.split_identifier(fact.get("code_name") or "")))]
    paragraphs = _paragraphs(text, items=True)
    for words in candidates:
        if not words:
            continue
        need = max(1, math.ceil(0.75 * len(words)))
        if any(_word_hits(words, p[2], p[3]) >= need for p in paragraphs):
            return True
    return False


def missing_inventory(plan: dict, facts: List[dict], text: str, folder: Path) -> List[str]:
    """Soft errors, one per home section and kind: the inventory items (roles, automated processes, menu entries read
    from the code, F1) the section does not name. The home's text is its heading to the next heading of the same or a
    higher level; a part not written yet waits."""
    bodies = section_bodies(text)
    part_of = {t: p["file"] for p in plan["parts"] for t in p["sections"]}
    missing: Dict[Tuple[str, str], List[str]] = {}
    for fact in facts:
        kind = fact.get("inventory")
        home = plan["allocation"].get(fact["id"], "")
        if kind not in INVENTORY_KIND_WORDS or home not in part_of or not (folder / part_of[home]).is_file():
            continue
        if not inventory_named(fact, bodies.get(home, text)):
            missing.setdefault((home, kind), []).append(fact.get("label") or fact["name"])
    out = []
    for (home, kind), names in missing.items():
        shown = "; ".join(names[:30]) + (f" and {len(names) - 30} more" if len(names) > 30 else "")
        out.append(f"section '{home}': {len(names)} {INVENTORY_KIND_WORDS[kind]}(s) read from the code are not named here: "
                   f"{shown}; give each its own line, in words (no grouping, no code names)")
    return out


def placeholder_errors(plan: dict, folder: Path, facts: Optional[List[dict]] = None) -> List[str]:
    """Hard errors: a written part holding an unfilled template placeholder (DESCRIBE_HERE, ADD_HERE, TODO_FILL, lorem
    ipsum, an unrendered `{{`) outside code fences. A `{{name}}` inside a quote of verified user-facing text from the
    facts (an e-mail template the code sends as written) is not a placeholder; the same token elsewhere is (PR #102
    review)."""
    inventory = inventory_module()
    allowed = inventory.verified_template_texts(facts or [])
    out = []
    for part in plan["parts"]:
        path = folder / part["file"]
        if path.is_file():
            for line, token in inventory.placeholder_lines(path.read_text(encoding="utf-8"), allowed=allowed)[:5]:
                out.append(f"{part['file']} line {line}: template placeholder '{token}' left in the text; write the fact "
                           "from the packet or remove the line")
    return out


def blank(text: str, phrase: str) -> str:
    """`text` with every occurrence of `phrase` turned into spaces of the same length (line numbers stay right)."""
    return text.replace(phrase, " " * len(phrase)) if phrase else text


def mask_kept_opening(text: str, plan: dict, state: dict, spans: List[Tuple[str, int, int]]) -> str:
    """`text` with the draft's opening field values blanked inside the opening part: the writer keeps them word for word
    (the gate checks that), so there they are not code-speak, whatever technology they name."""
    kept = v0_preamble_fields(plan, state)
    opening_file = plan["parts"][0]["file"] if plan.get("parts") else None
    span = next(((first, last) for name, first, last in spans if name == opening_file), None)
    if not kept or not span:
        return text
    lines = text.split("\n")
    for i in range(span[0] - 1, min(span[1], len(lines))):
        for _, value in kept:
            lines[i] = blank(lines[i], value)
    return "\n".join(lines)


def business_scan(text: str, plan: dict, state: dict, facts: List[dict], spans: List[Tuple[str, int, int]]) -> str:
    """The text the business-language checks read (the gate's and the fix packet's alike): exact user-visible messages
    (quoted as they are), the allowed terms and the kept opening field values are blanked."""
    text = mask_kept_opening(text, plan, state, spans)   # first: an overlapping term must not break the value's match
    for fact in facts:
        if fact["type"] == "message" and fact.get("text"):
            text = blank(text, fact["text"])
    for term in sorted(state.get("allowed_terms") or [], key=len, reverse=True):
        text = re.sub(re.escape(term), lambda m: " " * len(m.group(0)), text, flags=re.I)
    # the status and role labels the screens show (PARTIALLY_PAID, CHECKED_IN) are business words here: the golden
    # FSDs use them as shown, and the check made writers reword them ("Partly paid") (C# monolith, Dec 10)
    for term in sorted((plan.get("names") or {}).get("values shown to users") or [], key=len, reverse=True):
        text = re.sub(r"\b" + re.escape(term) + r"\b", lambda m: " " * len(m.group(0)), text)
    return text


def gate(root: Path, state: dict, n: int, only_parts: Optional[set] = None) -> dict:
    """Deterministic checks of a written version: errors must be fixed; warnings are advice."""
    plan = read_json(root / "plan.json")
    facts, errata = load_facts(root)
    folder = part_dir(root, n)
    errors, warnings = [], []
    for part in plan["parts"]:
        if (only_parts is None or part["index"] in only_parts) and not (folder / part["file"]).is_file():
            errors.append(f"part {part['file']} is missing: write it to {folder / part['file']}")
    if errors and only_parts is None and all(not (folder / p["file"]).is_file() for p in plan["parts"]):
        return {"ok": False, "errors": errors, "warnings": [], "stats": {}}
    text, spans = assemble(root, n)
    lines = text.split("\n")
    relocate = lambda message: re.sub(r"\bline (\d+)", lambda m: where(spans, int(m.group(1))), message)
    draft = version_file(root, 0).read_text(encoding="utf-8")
    # the draft-length rule protects patch edits from deleting content; a document written from the facts is
    # complete by construction and must not be padded to a bloated draft's length (it cost readability)
    errors += [relocate(e) for e in lint(text, draft, find_validator(root)) if not e.startswith("document shrank to")]
    # diagrams: size, and one per planned slot in its section
    sections_at = [(m.group(1), i + 1) for i, line in outside_fences(lines)
                   for m in [re.match(r"^#{2,3}\s+(.*\S)\s*$", line)] if m]
    blocks = list(mermaid_blocks(lines))
    for line_no, body in blocks:
        nodes = mermaid_nodes([b for b in body if b.strip()])
        if nodes > V3_MAX_NODES:
            errors.append(relocate(f"line {line_no}: diagram has about {nodes} nodes; keep it to 8 or fewer (merge steps)"))
        loose = mermaid_disconnected([b for b in body if b.strip()])
        if loose:
            errors.append(relocate(f"line {line_no}: diagram node(s) {', '.join(loose[:4])} have no arrow; connect every node to the flow"))
    def section_of(line_no: int) -> str:
        current = ""
        for title, at in sections_at:
            if at <= line_no:
                current = title
        return current
    have: Dict[str, int] = {}
    for line_no, _ in blocks:
        have[section_of(line_no)] = have.get(section_of(line_no), 0) + 1
    need: Dict[str, int] = {}
    for slot in plan["slots"]:
        need[slot["section"]] = need.get(slot["section"], 0) + 1
    for title, count in need.items():
        if have.get(title, 0) < count:
            errors.append(f"section '{title}' needs {count} mermaid diagram(s), has {have.get(title, 0)}")
    hits = domain_hits(business_scan(text, plan, state, facts, spans))
    for hit in hits[:25]:
        errors.append(relocate(f"line {hit['line']}: {hit['kind']} '{hit['token']}' in the text; say it in business words"))
    if len(hits) > 25:
        errors.append(f"... and {len(hits) - 25} more code or technical terms")
    # every user-visible message, exactly
    flat = normalize(text)
    for fact in facts:
        if fact["type"] == "message" and normalize(fact["text"]) not in flat:
            errors.append(f"message {fact['id']} \"{fact['text'][:120]}\" is missing; quote it exactly where its rule or journey is described")
    # the draft's opening fields, word for word; the error starts with the part file so it goes to that part's writer
    kept_fields = v0_preamble_fields(plan, state)
    opening_file = plan["parts"][0]["file"]
    opening_path = folder / opening_file
    if kept_fields and opening_path.is_file():
        opening_text = opening_path.read_text(encoding="utf-8")
        for label, value in kept_fields:
            if not re.search(r"\*\*" + re.escape(label) + r":\*\*[ \t]*" + re.escape(value), opening_text):
                errors.append(f"{opening_file} opening: keep the draft's field **{label}:** {value} word for word")
    table_rows = [i + 1 for i, line in outside_fences(lines) if TABLE_SEPARATOR_RE.match(line)]
    for line_no in table_rows[:6]:
        errors.append(relocate(f"line {line_no}: a markdown table; the specification is prose and bullet lists with bold "
                               "labels, one fact per sentence; turn each row into a bullet"))
    # sentence units as the team evaluation cuts them: a sentence it merges with a neighbour, or one that packs
    # several facts, is judged as one unit and earns half credit when the golden states only one of its facts.
    # Soft errors: they get the one repair pass, and never fail the version.
    long_sentences = compound_sentences(lines)
    short, backref, packed = merged_sentences(lines)
    listed = list_packed_sentences(lines)
    vague = vague_sentences(lines)
    kinds = (
        ("packed", packed, "bold-label bullets holding several sentences, which the evaluation merges into one unit: keep one "
                           "sentence per bullet (move the others to their own bullets)"),
        ("backref", backref, "sentences starting with It/This/These/That/Those/Such, which the evaluation merges into the sentence "
                             "before: name the subject instead"),
        ("short", short, "sentences of fewer than 10 words, which the evaluation merges into a neighbour: make each a full "
                         "sentence of its own (actor, subject, outcome; 10+ words), keeping its fact"),
        ("long", [line for line, _ in long_sentences], "sentences of 35+ words packing several facts into one evaluation unit: "
                                                       "split each so every sentence states one fact"),
        ("listed", listed, "long sentences that pack a list (menu entries, columns, fields) into a statement: state the "
                           "requirement in one sentence, then the list in its own sentence (S8)"),
        ("vague", vague, "sentences that name a limit, check or message without giving it, which reviewers credit only in part: "
                         "state the exact number, value or quoted message when the facts give it; otherwise keep the sentence as it "
                         "is, and never invent a value (S9)"),
    )
    unit_lines = 0
    for _, found, advice in kinds:
        by_part: Dict[str, List[str]] = {}
        for line_no in dict.fromkeys(found):
            spot = where(spans, line_no)
            name, _, rest = spot.rpartition(" line ")
            if name:   # lines outside every part (the footer) belong to no writer
                by_part.setdefault(name, []).append(rest)
        for name, at in by_part.items():
            shown = ", ".join(at[:25]) + (f" and {len(at) - 25} more" if len(at) > 25 else "")
            errors.append(f"{name} lines {shown}: {len(at)} {advice} (the evaluation merges or packs these)")
            unit_lines += len(at)
    errors += placeholder_errors(plan, folder, facts)
    errors += [relocate(conflict) for conflict in count_conflicts(lines)]
    filled = set((state.get("versions", {}).get(str(n)) or {}).get("filled_from_draft") or [])
    errors += draft_copies(plan, folder, draft, facts, errata, filled)
    for count, match in ((len(DEFERRAL_RE.findall(text)), "pointer"),):
        if count:
            errors.append(f"{count} statement(s) only point to another section ('See the ...'); state the rule briefly instead")
    # repetition (advice, an error when there is a lot of it)
    plan_repeats = repeat_plan(text)
    repeats = sum(len(item["shrink"]) for item in plan_repeats)
    if repeats > V3_REPEAT_WARN:
        sink = errors if repeats > V3_REPEAT_ERROR else warnings
        for item in plan_repeats[:8]:
            for m in item["shrink"][:2]:
                sink.append(relocate(f"line {m['line']} repeats a statement stated in full in '{item['keep']['section']}'; shrink it to a few words"))
    # coverage: every fact is described in its home section (soft after the repair pass). Listed last so they never
    # push a hard error past the cap; the hard errors are also reported in full, before the cap. A fact whose part
    # is not written yet waits for that part.
    errors += [f"section '{home}': {fact['id']} '{fact['name']}' is not described here; state it in business words"
               for fact, home in missing_facts(plan, facts, text, folder)]
    errors += missing_inventory(plan, facts, text, folder)
    errors += shrunk_parts(root, state, n, plan, folder)
    errors += short_parts(plan, facts, folder)
    words = word_count(text)
    # the target is a ceiling, and the advice asks for facts, never more words: "add the detail" made Sonnet write page
    # chrome (2.5 times the golden), while Haiku, which writes under its budget, needs the push to state every fact
    # with its values (without it Haiku's recall fell 1-2 points on the monoliths, Dec 11)
    if words < 0.9 * plan["target_words"]:
        warnings.append(f"{words} words against the plan's {plan['target_words']}: check that every fact in the packet "
                        "is stated with its values, conditions and messages; add facts, never filler or page chrome")
    # hard errors first: the cap must never hide one from the repair writer (it would fail the version unseen)
    hard = [e for e in errors if not SOFT_GATE_ERRORS_RE.search(e)]
    errors = hard + [e for e in errors if SOFT_GATE_ERRORS_RE.search(e)]
    return {"ok": not errors, "errors": errors[:60], "warnings": warnings[:30], "hard_errors": hard,
            "stats": {"words": words, "diagrams": len(blocks), "code_speak": len(hits), "repeats": repeats,
                      "tables": len(table_rows), "long_sentences": len(long_sentences), "short_sentences": len(short),
                      "backref_sentences": len(backref), "packed_bullets": len(packed), "list_packed": len(listed),
                      "unit_issues": unit_lines}}


COUNT_WORDS = {w: k for k, w in enumerate(("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
                                           "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
                                           "seventeen", "eighteen", "nineteen", "twenty"))}
COUNT_CLAIM_RE = re.compile(
    r"(?i)\b(?:(has|have|holds?|works on|uses|supports|offers|covers|serves|manages|keeps|there are)\s+)?"
    r"(\d+|" + "|".join(COUNT_WORDS) + r")\s+((?:(?:core|main|key|business|supporting|user|staff)\s+)*)"
    r"(records|functions|roles|screens|pages|statuses|journeys|processes|reports|entities|capabilities|areas)\b")


def count_conflicts(lines: List[str]) -> List[str]:
    """The document counting the same things twice with different numbers ("ten core business records" in the
    overview, "nine core records" in the data section): one of them is false (C# 500, Dec 10)."""
    seen: Dict[str, Dict[int, int]] = {}
    for index, line in outside_fences(lines):
        for match in COUNT_CLAIM_RE.finditer(line):
            verb, number, adjectives, noun = match.groups()
            if not verb and not adjectives.strip():
                continue   # "two records per stay" counts something else
            value = int(number) if number.isdigit() else COUNT_WORDS[number.lower()]
            # whose count: "A reservation has five statuses" and "A room has four statuses" count different things
            before = re.findall(r"[A-Za-z]+", line[:match.start()].split(".")[-1])
            subject = before[-1].lower() if verb and before else ""
            key = " ".join(([subject] if subject else []) + adjectives.lower().split() + [noun.lower()])
            seen.setdefault(key, {}).setdefault(value, index + 1)
    out = []
    for key, numbers in seen.items():
        if len(numbers) > 1:
            told = ", ".join(f"line {line} says {value}" for value, line in sorted(numbers.items(), key=lambda kv: kv[1]))
            out.append(f"the count of {key} differs ({told}); give one count that matches the list, or none")
    return out


COPY_MIN_CHARS = 60      # a sentence this long matching the draft word for word was copied, not rewritten
COPY_MAX_SHARE = 0.3     # a part with more of its sentences copied from the draft was pasted, not written


def _long_sentences(text: str) -> Iterator[Tuple[int, str]]:
    """(line number in `text`, normalized sentence) for every sentence of COPY_MIN_CHARS+ characters."""
    for index, line in outside_fences(text.split("\n")):
        for piece in SENTENCE_SPLIT_RE.split(re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", line)):
            norm = normalize(piece)
            if len(norm) >= COPY_MIN_CHARS:
                yield index + 1, norm


def _claim_sentences(text: str, claim: bool = False) -> Iterator[Tuple[int, str]]:
    """(line number in `text`, normalized sentence) for every sentence of LEDGER_MIN_WORDS+ content words, line by line
    (as apply_errata replaces them), a bullet's mark and bold label left out. A correction must reach a short statement
    too: "The application has no screens or forms." is 41 characters and passed the 60-character copy test (PR #98
    review). A `claim` (one statement) has its wrapped lines joined first."""
    if claim:
        text = " ".join(text.split())
    for index, line in outside_fences(text.split("\n")):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "|", "![", "<", "---")):
            continue
        body = re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", line)
        body = re.sub(r"^\s*\*\*[^*\n]+\*\*\s*[-\u2013\u2014:.]?\s*", "", body)
        for piece in SENTENCE_SPLIT_RE.split(body):
            norm = normalize(piece)
            if norm and len(_bag(norm)) >= LEDGER_MIN_WORDS:
                yield index + 1, norm


def draft_copies(plan: dict, folder: Path, draft: str, facts: List[dict], errata: List[dict],
                 filled: Optional[set] = None) -> List[str]:
    """Parts holding the draft's statements instead of text written from the facts. A contradicted draft
    statement is an error anywhere (34 reached a published document through parts filled from the draft, VB.NET
    500-line, Dec 10). A part a writer copied from the draft is an error too, unless the pipeline `filled` it
    from the draft itself (a writer stopped; it carries the corrections), or the sentence is a fact (kept
    narrative). The opening part keeps the draft's fields by design: it gets no copy test, but a corrected statement
    in it is an error like anywhere else (PR #98 review)."""
    drafted = {s for _, s in _long_sentences(draft)}
    stated = normalize(" ".join(f"{_txt(f.get('text'))} {_txt(f.get('statement'))} {_txt(f.get('body'))}" for f in facts))
    wrong = {s for e in errata for _, s in _claim_sentences(_txt(e.get("claim")), claim=True)}
    out = []
    for number, part in enumerate(plan["parts"]):
        path = folder / part["file"]
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        flagged = [(line, sentence) for line, sentence in _claim_sentences(text) if sentence in wrong]   # every part
        for line, sentence in flagged[:5]:
            out.append(f"{part['file']} line {line}: '{' '.join(sentence.split()[:8])} ...' is a draft statement the "
                       "code check corrected; write the correction the packet gives instead")
        if number == 0:
            continue   # the opening keeps the draft's fields and overview by design: no copy test
        sentences = list(_long_sentences(text))
        copied = [s for _, s in sentences if s in drafted and s not in stated]
        if part["file"] not in (filled or set()) and len(copied) >= 5 and len(copied) > COPY_MAX_SHARE * len(sentences):
            out.append(f"{part['file']}: {len(copied)} of {len(sentences)} sentences are the draft's, word for word; "
                       "write the part from the packet's facts and corrections, never from the draft")
    return out


MESSAGE_HOMES = ("validation rules", "business logic", "business rules and processes", "decision points")


def errors_for_parts(plan: dict, errors: List[str], parts: set, owned: Optional[set] = None) -> List[str]:
    """The gate errors one writer of `parts` must fix, so parallel writers never fix (or duplicate) each other's:
    an error naming a part file goes to that part's writer; one naming a section to the writer of that section;
    a missing message to the writer of the rules section; anything else to the writer of the lowest part some
    writer owns (`owned`: the parts this version's writers hold; default every part)."""
    files = {p["index"]: p["file"] for p in plan["parts"]}
    section_part = {t: p["index"] for p in plan["parts"] for t in p["sections"]}
    keys = {s["title"]: s.get("key", s["title"].lower()) for s in plan.get("sections", [])}
    rules_part = next((section_part[t] for t, k in keys.items() if k in MESSAGE_HOMES and t in section_part), None)
    held = set(files) if owned is None else set(files) & set(owned)
    first = min(held) if held else (min(files) if files else 0)
    mine_files = {files[i] for i in parts if i in files}
    out = []
    waiting = any(re.match(r"^part p_\d{2,}\.md is missing", e) and re.search(r"p_\d{2,}\.md", e).group(0) not in mine_files
                  for e in errors)   # another writer is still writing: its messages are not missing yet
    for e in errors:
        named = re.match(r"^part (p_\d{2,}\.md) is missing", e)
        if named:
            if named.group(1) in mine_files:
                out.append(e)
            continue
        owner = re.match(r"^(p_\d{2,}\.md)(?=[\s:])", e)   # "p_02.md line 5: ..." and "p_02.md: 6 of 10 ..."
        if owner:
            if owner.group(1) in mine_files:
                out.append(e)
            continue
        m = re.search(r"section '([^']+)'", e)
        if m and m.group(1) in section_part:
            if section_part[m.group(1)] in parts:
                out.append(e)
            continue
        if re.match(r"^message \S+ ", e):
            if not waiting and (rules_part if rules_part is not None else first) in parts:
                out.append(e)
            continue
        if first in parts:
            out.append(e)
    return out


def cmd_check_draft(args) -> int:
    root, state = load(args.work_root)
    only = {int(x) for x in str(args.parts).split(",") if x.strip().isdigit()} if args.parts else None
    result = gate(root, state, args.version, only)
    if only is not None:
        groups = (state.get("v3") or {}).get("writers", {}).get(str(args.version)) or []
        plan = read_json(root / "plan.json")
        result["errors"] = errors_for_parts(plan, result["errors"], only, {i for g in groups for i in g} or None)
        folder = part_dir(root, args.version)
        if any(p["index"] not in only and not (folder / p["file"]).is_file() for p in plan["parts"]):
            # another writer is still writing: a message it will quote is not missing yet (the orchestrator's own
            # check, after every writer, reports the ones still missing)
            result["errors"] = [e for e in result["errors"] if not re.match(r"^message \S+ ", e)]
        result["ok"] = not result["errors"]
    emit(result)
    return 0 if result["ok"] else 2


# ---------------------------------------------------------------- v3 fix round


def errata_from(root: Path, n: int) -> List[dict]:
    try:
        claims = read_json(eval_dir(root, n) / "correctness.json").get("claims", [])
    except Failure:
        return []
    out = []
    for claim in claims:
        if isinstance(claim, dict) and str(claim.get("verdict", "")).upper() in ("CONTRADICTED", "PARTIAL", "UNSUPPORTED") and claim.get("correction"):
            out.append({"claim": _txt(claim.get("claim")), "correction": _txt(claim.get("correction")),
                        "section": _txt(claim.get("section")), "verdict": claim.get("verdict"), "from_version": n})
    return out


def baseline_answered(root: Path) -> bool:
    """The draft's judges have both written their files (the correctness checker one file, or every shard of it)."""
    d = eval_dir(root, 0)
    return (d / "quality.json").is_file() and ((d / "correctness.json").is_file() or any(d.glob("correctness_*.json")))


def draft_errata(root: Path, state: dict) -> List[dict]:
    """The corrections of the scored draft's judge; none while v_0 is not scored."""
    return errata_from(root, 0) if draft_scored(state) else []


def drop_refuted_limitations(facts: List[dict], errata: List[dict]) -> List[dict]:
    """Remove (and report) the limitations that say what the draft's judge found contradicted by the code. The
    collector's gaps are not checked against the code, and a false one was repeated in every packet (AT-Notepad G19).
    Only limitations: losing one costs a sentence, and the judge's correction states the real behaviour."""
    wrong = [e["claim"] for e in errata if str(e.get("verdict", "")).upper() == "CONTRADICTED" and e.get("claim")]
    refuted = [f for f in facts if f["type"] == "limitation" and any(
        same_statement(SEARCHED_RE.sub(" ", f["body"]), claim) for claim in wrong)]
    facts[:] = [f for f in facts if not any(f is x for x in refuted)]
    return [{"id": f["id"], "reason": "the draft's judge found the same claim contradicted by the code: " + f["body"][:160]}
            for f in refuted]


def add_errata(root: Path, new: List[dict]) -> int:
    """Add corrections to facts.json (each once); returns how many were new."""
    facts, errata = load_facts(root)
    known = {e["correction"] for e in errata}
    fresh = [e for e in new if e.get("correction") and e["correction"] not in known]
    if fresh:
        write_json(root / "facts.json", {**read_json(root / "facts.json"), "facts": facts, "errata": errata + fresh})
    return len(fresh)


def write_fix_packet(root: Path, state: dict, n: int, base: int) -> Path:
    """The issues the judges and the gate found in the base version, located by part and line."""
    plan = read_json(root / "plan.json")
    facts, errata = load_facts(root)
    text = version_file(root, n).read_text(encoding="utf-8")
    _, spans = assemble(root, n)
    items = statements(text)
    grams = [shingle_set(i["text"]) for i in items]
    issues: Dict[str, List[str]] = {}

    def put(line: Optional[int], section: str, message: str) -> None:
        if line:
            key = where(spans, line).split(" ")[0]
        else:
            key = next((p["file"] for p in plan["parts"] if section_key(section) in {section_key(t) for t in p["sections"]}),
                       "anywhere")
        issues.setdefault(key, []).append(message)

    try:
        claims = read_json(eval_dir(root, base) / "correctness.json").get("claims", [])
    except Failure:
        claims = []
    for claim in claims:
        verdict = str(claim.get("verdict", "")).upper() if isinstance(claim, dict) else ""
        if verdict not in ("CONTRADICTED", "PARTIAL", "UNSUPPORTED"):
            continue
        places = locate(claim.get("claim", ""), items, grams)
        fix = claim.get("correction") or ("remove it, or reduce it to what the facts support" if verdict == "UNSUPPORTED" else "")
        message = f"[{verdict.lower()} claim] \"{_txt(claim.get('claim'))[:220]}\" -> {fix}"
        if places:
            for found in places[:6]:
                put(found["line"], "", f"{where(spans, found['line'])}: {message}")
        else:
            put(None, _txt(claim.get("section")), f"(section {_txt(claim.get('section'))}): {message}")
    try:
        gaps = read_json(eval_dir(root, base) / "quality.json").get("gaps", [])
    except Failure:
        gaps = []
    flat_lines = [normalize(line) for line in text.split("\n")]
    for gap in gaps:
        if not isinstance(gap, dict):
            continue
        quote = normalize(_txt(gap.get("quote")))
        line = next((i + 1 for i, l in enumerate(flat_lines) if quote and len(quote) >= 8 and quote[:80] in l), None)
        label = f"[{_txt(gap.get('priority')) or 'medium'} {_txt(gap.get('dimension'))}]"
        ref = f" (evidence {gap['evidence_ref']})" if gap.get("evidence_ref") else ""
        message = (f"{where(spans, line) + ': ' if line else ''}{label} {_txt(gap.get('issue'))} -> {_txt(gap.get('fix'))}{ref}")
        put(line, _txt(gap.get("section")), message)
    for item in repeat_plan(text)[:12]:
        for m in item["shrink"][:3]:
            put(m["line"], "", f"{where(spans, m['line'])}: [repeat] states again what '{item['keep']['section']}' states in full; shrink it to a few words")
    for hit in domain_hits(business_scan(text, plan, state, facts, spans))[:20]:
        put(hit["line"], "", f"{where(spans, hit['line'])}: [code-speak] '{hit['token']}' -> business words")
    folder = part_dir(root, n)
    lines = [f"# Fix packet: version {n} (copied from v_{base}, scored {overall_of(state, base)})", "",
             f"The parts of version {n} are in `{folder}`. Fix every issue below in the part it names; leave parts "
             "without issues alone. Then run "
             f"`{V3_SCRIPT} check-draft --work-root {shlex.quote(str(root))} --version {n}` and fix what it prints.", ""]
    for key in sorted(issues):
        lines += [f"## {key}" + (f" (`{folder / key}`)" if key.startswith("p_") else ""), ""]
        lines += [f"{i}. {issue}" for i, issue in enumerate(issues[key], 1)]
        lines.append("")
    lines += render_names(plan)
    lines += render_facts_block(facts, errata)
    path = root / "packets" / f"v_{n}_fix.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, ("\n".join(lines) + "\n").encode("utf-8"))
    return path


# ---------------------------------------------------------------- v3 driver


def launch(state: dict, root: Path, tasks: List[dict], note: str) -> dict:
    return {"action": "launch", "work_root": str(root), "note": note, "tasks": tasks}


def kv(**items) -> str:
    return "\n".join(f"{k}={v}" for k, v in items.items() if v not in (None, ""))


def evaluator_tasks(root: Path, state: dict, n: int, only: Optional[Dict[str, List[str]]] = None) -> List[dict]:
    entry = entry_for(state, n)
    token = entry["eval"]["token"]
    common = dict(project_id=state["project_id"], application_id=state.get("application_id", ""), version=n, token=token,
                  document=str(version_file(root, n)), evidence=str(root / "evidence.json"), **inputs_of(state),
                  scope=state.get("scope", ""))
    tasks = []
    # A service sub-run checks its document with one checker: the services already run side by side, and every extra
    # checker re-reads the same code (a 7-service run spent 18 checker sessions per version on ~7,000-word documents).
    split = not only and not state.get("single_checker")
    text = version_file(root, n).read_text(encoding="utf-8")
    config = v3_config(state)
    groups = correctness_shards(text, config["shard_words"], config["max_shards"]) if split else []
    # negative, permission and numeric sentences, each sent to the checker that owns its section
    checks = must_check_for(root, text, groups) if only is None or CORRECTNESS_AGENT in only else [[]]
    if groups:
        entry["eval"]["shards"] = len(groups)
        save(root, state)
        for k, group in enumerate(groups, 1):
            tasks.append({"agent": CORRECTNESS_AGENT, "description": f"Correctness eval v{n} ({k}/{len(groups)})",
                          "prompt": kv(**common, output=str(eval_dir(root, n) / f"correctness_{k}.json"),
                                       sections=json.dumps(group), claims=config["claims"], problems="",
                                       must_check=json.dumps(checks[k - 1]) if checks[k - 1] else "")})
    elif only is None or CORRECTNESS_AGENT in only:
        if only:
            entry["eval"]["shards"] = 0   # a relaunch checks the whole document in one go
            save(root, state)
        tasks.append({"agent": CORRECTNESS_AGENT, "description": f"Correctness eval v{n}",
                      "prompt": kv(**common, output=str(eval_dir(root, n) / "correctness.json"),
                                   claims=min(SINGLE_CHECKER_MAX_CLAIMS, config["claims"] * 2),
                                   problems=json.dumps(only[CORRECTNESS_AGENT]) if only else "",
                                   must_check=json.dumps(checks[0]) if checks[0] else "")})
    if only is None or QUALITY_AGENT in only:
        ledger = eval_dir(root, n) / "traceability.json"   # built when the evaluation began (cmd_begin_eval)
        candidates = eval_dir(root, n) / "repeat_candidates.json"
        if n > 0 and version_file(root, n).is_file():   # the pairs the judge confirms as repeats (none for the draft)
            write_json(candidates, {"version": n, "pairs": repeat_candidates(version_file(root, n).read_text(encoding="utf-8"))})
        tasks.append({"agent": QUALITY_AGENT, "description": f"Quality eval v{n}",
                      "prompt": kv(**common, draft=str(root / "skeleton.md"), output=str(eval_dir(root, n) / "quality.json"),
                                   gaps=config["gaps"], problems=json.dumps(only[QUALITY_AGENT]) if only else "",
                                   ledger=str(ledger) if n > 0 and ledger.is_file() else "")})
        if only is None and n > 0 and candidates.is_file():
            # the candidate pairs are judged by their own small task (the pairs only, no document in its context):
            # the full quality judge was stopped mid-reply and the pairs were never judged (VB.NET 500, Dec 10)
            tasks.append({"agent": QUALITY_AGENT, "description": f"Repeat check v{n}",
                          "prompt": kv(project_id=common.get("project_id", ""), version=n, mode="repeats",
                                       repeat_candidates=str(candidates),
                                       output=str(eval_dir(root, n) / "quality_repeats.json"))})
    return tasks


def writer_tasks(root: Path, state: dict, n: int, mode: str, errors: Optional[List[str]] = None) -> List[dict]:
    v3 = state["v3"]
    groups = v3["writers"].get(str(n)) or [[p["index"] for p in read_json(root / "plan.json")["parts"]]]
    tasks = []
    plan = read_json(root / "plan.json") if len(groups) > 1 and errors else None
    for w, indexes in enumerate(groups, 1):
        mine = errors_for_parts(plan, errors, set(indexes), {i for g in groups for i in g}) if plan is not None else errors
        if mode == "repair" and len(groups) > 1 and not mine:
            continue   # nothing of this writer's parts to repair
        if mode in ("fix", "repair") and state["versions"][str(n)].get("recovery"):
            packet = root / "packets" / f"v_{n}_recover.md"
        elif mode == "fix" or (mode == "repair" and state["versions"][str(n)].get("origin") == "fix"):
            packet = root / "packets" / f"v_{n}_fix.md"
        else:
            packet = root / "packets" / f"v_{n}_w{w}.md"
            if mode == "repair" and 0 in indexes and packet.is_file() and DRAFT_OPENING_MARK not in packet.read_text(encoding="utf-8"):
                # a run resumed across the change that keeps the draft's opening: its packet predates the block, so
                # the writer could not keep the fields the gate now asks for; write the packet again (same plan, facts)
                if v0_opening(read_json(root / "plan.json"), state):
                    write_packet(root, state, n, w, len(groups), set(indexes))
        tasks.append({"agent": WRITER_AGENT,
                      "description": (f"Write v{n}" if mode == "write" else f"Fix v{n}" if mode == "fix" else f"Repair v{n}")
                      + (f" part set {w}" if len(groups) > 1 else ""),
                      "prompt": kv(project_id=state["project_id"], work_root=str(root), version=n, mode=mode,
                                   packet=str(packet), evidence=str(root / "evidence.json"),
                                   source=inputs_of(state)["source"], scope=state.get("scope", ""),
                                   parts=",".join(str(i) for i in indexes) if len(groups) > 1 else "",
                                   check_errors=json.dumps(mine[:40]) if mine else "")})
        if mode == "fix":
            break
    return tasks


def collector_task(root: Path, state: dict, problems: Optional[List[str]] = None, part: str = "evidence.json") -> dict:
    categories = ",".join(EVIDENCE_PARTS[part]) if split_collection(state) else ""
    return {"agent": EVIDENCE_AGENT, "description": "Collect evidence" + (f" ({EVIDENCE_PART_NAMES[part]})" if categories else ""),
            "prompt": kv(project_id=state["project_id"], application_id=state.get("application_id", ""),
                         **inputs_of(state), output=str(root / part), scope=state.get("scope", ""),
                         categories=categories, problems=json.dumps(problems) if problems else "")}


# Medium and large code is read by three collectors in parallel, each with part of the lists (one collector on a
# medium code base stopped early or wrote a thin file: C#, VB.NET and Java monoliths, Dec 9). The main one writes the
# header and its lists to evidence.json; the others write theirs to their own file, merged into it by the check.
EVIDENCE_PARTS = {
    "evidence.json": ("frameworks", "modules", "business_functions", "entry_points", "integrations", "jobs", "gaps"),
    "evidence_ui.json": ("screens", "user_roles", "journeys", "messages"),
    "evidence_data.json": ("entities", "business_rules"),
}
EVIDENCE_PART_NAMES = {"evidence.json": "functions and entry points", "evidence_ui.json": "screens, roles, journeys and messages",
                       "evidence_data.json": "records and rules"}


def split_collection(state: dict) -> bool:
    """Three collectors for a medium or large code base; one for a smaller one, a service sub-run or a template run."""
    return (str((state.get("v3") or {}).get("size_profile") or "") in ("medium", "large")
            and not state.get("scope") and not state.get("template_draft"))


def collector_tasks(root: Path, state: dict, problems: Optional[List[str]] = None) -> List[dict]:
    """The collectors to launch: all of them first; on a retry only those whose lists are still empty (all when
    none is: the problems are then about the whole file)."""
    if not split_collection(state):
        return [collector_task(root, state, problems)]
    parts = list(EVIDENCE_PARTS)
    if problems is not None:
        try:
            merged = read_json(root / "evidence.json")
        except Failure:
            merged = None
        asked = {key for problem in problems if problem.startswith("the evidence is unfinished")
                 for key in re.findall(r"\b[a-z_]+\b", problem.split(":", 1)[1].split(" are empty")[0])}
        empty = [part for part in parts if not isinstance(merged, dict)
                 or (part == "evidence.json" and evidence_problems_header(merged))
                 or not any(merged.get(key) for key in EVIDENCE_PARTS[part] if key != "gaps")
                 or bool(asked & set(EVIDENCE_PARTS[part]))]   # a list the check asks for (journeys, messages)
        # a file no repair made valid: only its collector writes it again; the other parts are kept
        broken = [part for part in parts if any(p.startswith(f"{part} is not valid JSON") for p in problems)]
        if "evidence.json" in broken:
            empty = []
        parts = [part for part in parts if part in broken or part in empty] or parts
    return [collector_task(root, state, own_problems(problems, part), part) for part in parts]


def own_problems(problems: Optional[List[str]], part: str) -> Optional[List[str]]:
    """The problems a collector is told about: a file that is not valid JSON hears only its parse error; another
    part's parse error is never its own."""
    if problems is None:
        return None
    if any(p.startswith(f"{part} is not valid JSON") for p in problems):
        return [p for p in problems if p.startswith(f"{part} is not valid JSON")]
    return [p for p in problems if not any(p.startswith(f"{other} is not valid JSON") for other in EVIDENCE_PARTS
                                           if other != part)]


def evidence_problems_header(evidence: dict) -> bool:
    return evidence.get("schema_version") != SCHEMA_VERSION or not isinstance(evidence.get("language_evidence"), dict)


def merge_evidence_parts(root: Path, truncated: bool = True) -> Tuple[List[str], Dict[str, str]]:
    """Copy the lists of evidence_ui.json and evidence_data.json into evidence.json (a part's non-empty list wins).
    Returns the repairs made to the parts, and the parts that are still not valid JSON with their parse errors."""
    path = root / "evidence.json"
    notes, broken, parts = [], {}, {}
    for part in EVIDENCE_PARTS:
        if part == "evidence.json" or not (root / part).is_file():
            continue
        fixed = repair_evidence_file(root / part, part_evidence_usable(part), truncated)
        if fixed:
            notes.append(f"{part}: {fixed}")
        try:
            parts[part] = read_json(root / part)
        except Failure as exc:
            broken[part] = str(exc).split("is not valid JSON: ", 1)[-1]
    try:
        merged = read_json(path) if path.is_file() else {}
    except Failure:
        return notes, broken   # the main file is broken: its problem is reported and its collector runs again
    if not isinstance(merged, dict):
        return notes, broken
    changed = False
    for part, data in parts.items():
        for key in EVIDENCE_PARTS[part]:
            value = data.get(key) if isinstance(data, dict) else None
            if isinstance(value, list) and value:
                merged[key] = value
                changed = True
    if changed:
        write_json(path, merged)
    return notes, broken


V0_VERDICTS = ("SUPPORTED", "CONTRADICTED", "UNSUPPORTED", "OUT_OF_SCOPE")
V0_VERDICT_NEEDS = {"SUPPORTED": ("type", "name", "statement", "ref"), "CONTRADICTED": ("correction", "ref"),
                    "UNSUPPORTED": ("reason",), "OUT_OF_SCOPE": ("reason",)}


def reconcile_file(root: Path, k: int, retry: bool = False, chunk: Optional[int] = None) -> Path:
    """Shard k's output: shard_<k>.json, its retry chunk j shard_<k>_retry_<j>.json (shard_<k>_retry.json: the one
    retry of a run started before retries were split)."""
    suffix = f"_retry_{chunk}" if chunk else "_retry" if retry else ""
    return root / "reconcile" / f"shard_{k}{suffix}.json"


def v0_retry_chunks(ids: List[str], per_shard: int) -> List[List[str]]:
    """A shard's missing ids for the retry, in order, in even chunks of at most half the shard size (at least
    V0_RETRY_MIN_CHUNK): a reconciler that stopped on a full shard gets a smaller task the second time."""
    if not ids:
        return []
    limit = max(V0_RETRY_MIN_CHUNK, per_shard // 2)
    n = -(-len(ids) // limit)
    size, extra = divmod(len(ids), n)
    chunks, begin = [], 0
    for j in range(n):
        end = begin + size + (1 if j < extra else 0)
        chunks.append(ids[begin:end])
        begin = end
    return chunks


def retry_chunks_of(retries: dict, k: int) -> List[Tuple[Optional[int], List[str]]]:
    """Shard k's retry chunks as (chunk number, ids); a run started before retries were split holds one flat list,
    answered in shard_<k>_retry.json (chunk None)."""
    held = retries.get(str(k)) or []
    if held and all(isinstance(vid, str) for vid in held):
        return [(None, list(held))]
    return [(j, list(ids)) for j, ids in enumerate(held, 1) if isinstance(ids, list) and ids]


def _verdict_problem(verdict) -> Optional[str]:
    if not isinstance(verdict, dict) or not isinstance(verdict.get("id"), str):
        return "every verdict must be an object with a string id"
    vid, kind = verdict["id"], verdict.get("verdict")
    if kind not in V0_VERDICTS:
        return f"{vid}: verdict must be one of {', '.join(V0_VERDICTS)}"
    empty = [key for key in V0_VERDICT_NEEDS[kind] if not _txt(verdict.get(key))]
    if empty:
        return f"{vid}: a {kind} verdict needs {', '.join(empty)}"
    ftype = verdict.get("type")
    if kind == "SUPPORTED" and not (isinstance(ftype, str) and ftype.strip().lower() in V0_FACT_TYPES):
        return f"{vid}: type must be one of {', '.join(sorted(V0_FACT_TYPES))}"
    return None


def _checked_verdicts(data, ids: set) -> Tuple[Dict[str, dict], List[str]]:
    """The valid verdicts of a reconciler's output, by id, and the problems with the rest."""
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("verdicts"), list):
        return {}, ['write {"schema_version": 1, "verdicts": [...]} with one verdict per id']
    good: Dict[str, dict] = {}
    problems: List[str] = []
    for verdict in data["verdicts"]:
        problem = _verdict_problem(verdict)
        if problem is None and verdict["id"] not in ids:
            problem = f"{verdict['id']} is not one of your ids"
        if problem is None and verdict["id"] in good:
            problem = f"{verdict['id']} is answered twice"
        if problem:
            problems.append(problem)
        else:
            good[verdict["id"]] = verdict
    return good, problems


def reconcile_problems(data, ids: set) -> List[str]:
    """What is wrong with a reconciler's output for these ids (ids it left out are not problems: they are asked
    again, then recorded as unchecked)."""
    return _checked_verdicts(data, set(ids))[1][:MAX_REPORTED]


RECONCILE_OBJECT_RE = re.compile(r'\{\s*"(?:schema_version|verdicts)"')


def _reconcile_objects(text: str) -> List[dict]:
    """The output objects in a text that is not one JSON value: objects written one after another (a staged write
    that appended instead of replacing), or a valid object followed by junk. Decoded one after another; where one
    does not decode, the next that starts like an output object is tried; a truncated last one is left out."""
    decoder, found, pos = json.JSONDecoder(), [], 0
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            return found
        try:
            value, end = decoder.raw_decode(text, pos)
        except (ValueError, RecursionError):
            value, end = None, pos + 1
        if isinstance(value, dict) and isinstance(value.get("verdicts"), list):
            found.append(value)
            pos = end
            continue
        nxt = RECONCILE_OBJECT_RE.search(text, max(end, pos + 1))
        if nxt is None:
            return found
        pos = nxt.start()


def read_reconcile(path: Path):
    """A reconciler's output, forgiving a trailing comma left by a staged write, several objects written one after
    another (their verdicts merged in order, a later verdict for an id replacing an earlier one) and junk after the
    object; None when missing, when nothing in it is readable, or when it is not an object (an array would stop a
    resume, PR #98 review). Never raises on a bad file."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    repaired = drop_trailing_commas(text)
    for candidate in (text, repaired):
        try:
            data = json.loads(candidate)
        except (ValueError, RecursionError):
            continue
        return data if isinstance(data, dict) else None
    objects = _reconcile_objects(repaired)
    if not objects:
        return None
    by_id: Dict[str, dict] = {}
    others: List[object] = []   # verdicts without a string id stay, so the problems name them
    for obj in objects:
        for verdict in obj["verdicts"]:
            if isinstance(verdict, dict) and isinstance(verdict.get("id"), str):
                by_id[verdict["id"]] = verdict   # a later verdict for the same id replaces the earlier one
            else:
                others.append(verdict)
    version = next((obj["schema_version"] for obj in reversed(objects) if "schema_version" in obj), None)
    return {"schema_version": version, "verdicts": list(by_id.values()) + others}


def reconciler_task(root: Path, state: dict, k: int, total: int, ids: List[str], retry: bool = False,
                    problems: Optional[List[str]] = None, chunk: Optional[int] = None, chunks: int = 0) -> dict:
    """The reconciler for shard k of `total` (first attempt), or for chunk `chunk` of `chunks` of its retry."""
    label = f", missing items {chunk}/{chunks}" if chunk else ", missing items" if retry else ""
    return {"agent": V0_RECONCILER_AGENT,
            "description": f"Check the draft against the code ({k}/{total}){label}",
            "prompt": kv(project_id=state["project_id"], application_id=state.get("application_id", ""),
                         items=str(root / "v0_items.json"), ids=json.dumps(ids), evidence=str(root / "evidence.json"),
                         **inputs_of(state), scope=state.get("scope", ""),
                         output=str(reconcile_file(root, k, retry, chunk)),
                         problems=json.dumps(problems) if problems else "")}


TEST_CODE_REASON = "test code, not the application"


def ref_paths(ref: str) -> List[str]:
    """The files a verdict's ref names, without their line numbers: "a/b.py:39-41, c/d.vb:7" -> ["a/b.py", "c/d.vb"]."""
    paths = []
    for part in re.split(r"\s*[,;]\s*(?=[^\d\s])", str(ref or "")):   # a comma or semicolon that starts a new path
        path = re.sub(r"(?::\d[\d,\s–-]*)+$", "", part.strip()).strip().strip("`'\"")
        path = re.sub(r"^\./", "", path)
        if path:
            paths.append(path)
    return paths


def test_ref(ref: str, test_dirs: Tuple[str, ...], base: Optional[Path]) -> bool:
    """Every file the ref names is test code: under one of the source profile's test_dirs, below a folder whose name
    alone makes it a test folder (tests, __tests__, Hotel.Tests), or a test file (is_test_file, reading the file under
    `base`, the source tree, when there is one)."""
    def is_test(path: str) -> bool:
        if any(path == d or path.startswith(d.rstrip("/") + "/") for d in test_dirs if d):
            return True
        if any(_test_dir_by_name(part) is True for part in PurePosixPath(path).parts[:-1]):
            return True
        return is_test_file(base / path if base is not None else Path(path), base)

    paths = ref_paths(ref)
    return bool(paths) and all(is_test(path) for path in paths)


def drop_test_support(root: Path, verdicts: Dict[str, dict]) -> int:
    """Turn each SUPPORTED verdict whose ref is test code (test_ref, with the run's source_profile.json test_dirs and
    its source link) into OUT_OF_SCOPE, reason TEST_CODE_REASON: behaviour only a test shows is the test's, not the
    application's. Returns how many were turned."""
    profile = root / "source_profile.json"
    test_dirs = tuple(str(d) for d in (read_json(profile).get("test_dirs") or [])) if profile.is_file() else ()
    base = root / SOURCE_LINK if (root / SOURCE_LINK).is_dir() else None
    turned = 0
    for vid, verdict in list(verdicts.items()):
        if verdict.get("verdict") == "SUPPORTED" and test_ref(_txt(verdict.get("ref")), test_dirs, base):
            verdicts[vid] = {"id": vid, "verdict": "OUT_OF_SCOPE", "reason": TEST_CODE_REASON, "ref": verdict["ref"]}
            turned += 1
    return turned


def merge_reconcile(root: Path) -> dict:
    """Join the reconcilers' valid verdicts (a shard's first answer, then its retry chunks in order) into
    reconcile.json: {"verdicts", "matched", "unchecked"}; an id that no valid verdict answers is unchecked. A
    SUPPORTED verdict that cites only test code is recorded as OUT_OF_SCOPE (drop_test_support)."""
    rec = (read_json(root / "state.json").get("v3") or {}).get("reconcile") or {}
    shards = rec.get("shards") or []
    retries = rec.get("retries") or {}
    found: Dict[str, dict] = {}
    for k, ids in enumerate(shards, 1):
        answers = [(reconcile_file(root, k), ids)]
        answers += [(reconcile_file(root, k, True, chunk), allowed) for chunk, allowed in retry_chunks_of(retries, k)]
        for path, allowed in answers:
            if allowed:
                good, _ = _checked_verdicts(read_reconcile(path), set(allowed))
                for vid, verdict in good.items():
                    found.setdefault(vid, verdict)
    drop_test_support(root, found)
    order = [vid for ids in shards for vid in ids]
    result = {"verdicts": [found[vid] for vid in order if vid in found],
              "matched": read_json(root / "v0_items.json").get("matched") or [],
              "unchecked": [vid for vid in order if vid not in found]}
    write_json(root / "reconcile.json", result)
    return result


# ---------------------------------------------------------------- V0 ledger: where each draft item went
#
# One row per V0 item for a written version: kept (supported or matched, and found), missing (supported or matched,
# not found), removed (the code contradicts it, or it is unsupported or out of scope), contradicted_kept (the code
# contradicts it and its differing words are still there) or unchecked (no reconciler answered it).

LEDGER_STATUSES = ("kept", "missing", "removed", "contradicted_kept", "unchecked")
V0_GAPS_MAX = 50


def ledger_available(root: Path) -> bool:
    """The reconcile phase ran: the draft's items and the verdicts on them are in the work root."""
    return (root / "v0_items.json").is_file() and (root / "reconcile.json").is_file()


# A line's leading label: a bold one ("**Staff members:**", "**Rule name:**") or a plain one of a few Title Case
# words and a colon ("Business Trigger:", "Step-by-Step Flow:"; never "Usernames are case-sensitive:"), after any
# bullet or "↳" marker. What follows it is the line's content.
LEDGER_MARKER_RE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?(?:↳\s*)?")
_TITLE_WORD = r"[A-Z][\w/&'()-]*"
LEDGER_LABEL_RE = re.compile(r"^(?:\*\*[^*\n]{1,80}?\*\*|\*?" + _TITLE_WORD + r"(?: (?:" + _TITLE_WORD
                             + r"|and|or|of|by|to|the|for|in|&)){0,4}:\*?(?=\s|$))\s*[:.]?\s*")
LEDGER_MIN_WORDS = 3            # a claim of fewer content words is said almost anywhere: it is not tested on its own
LEDGER_CONTRADICTED_WORDS = 3   # a contradicted claim is still there only when this many of its own words are


def ledger_claim(item: dict) -> str:
    """What a draft item says: its text, line by line, without each line's leading label (a label, a term or a
    heading names the item; it is not what the item claims)."""
    lines = []
    for line in _txt(item.get("text")).split("\n"):
        rest = LEDGER_LABEL_RE.sub("", LEDGER_MARKER_RE.sub("", line, count=1), count=1).strip()
        if rest:
            lines.append(rest)
    return " ".join(lines)


LEDGER_BLOCK_START_RE = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|\|)")


def ledger_paragraphs(doc: str) -> List[str]:
    """The version's blocks a draft item is looked for in, outside code fences: each paragraph, with each list item
    (and its wrapped lines) and each table row a block of its own: a list of forty rules written without blank lines
    is forty statements, not one paragraph that holds every word. A bold label alone on its line joins the block it
    heads."""
    blocks: List[str] = []
    for paragraph in re.split(r"\n\s*\n", _retain_prose(doc)):
        current: List[str] = []
        for line in paragraph.split("\n"):
            if LEDGER_BLOCK_START_RE.match(line) and current and not V0_LABEL_ONLY_RE.match("\n".join(current).strip()):
                blocks.append("\n".join(current))
                current = []
            current.append(line)
        if current:
            blocks.append("\n".join(current))
    return [b for b in blocks if b.strip()]


def _fact_said(fact: dict, doc: str) -> bool:
    """The gate's fact_present on the fact's statement alone: never on its name (a reconciler's name is often the
    item's label, found in a heading). A limitation keeps its own routes; any other fact is found as a rule is, by the
    words, values and messages of its statement."""
    body = _txt(fact.get("body"))
    if len(_bag(body)) < LEDGER_MIN_WORDS:
        return False
    return fact_present({"type": "limitation" if fact.get("type") == "limitation" else "rule", "name": "", "body": body},
                        doc)


def _contradiction_kept(claim: str, correction: str, doc_norm: str, paragraphs: List[str]) -> bool:
    """The contradicted claim is still in the version: at least LEDGER_CONTRADICTED_WORDS (and 60%) of the claim's
    words and numbers that the correction does not use are said together in one paragraph, or the whole claim is there
    word for word in a paragraph that does not say the correction."""
    def tokens(text: str) -> set:
        return _bag(text) | _numbers_in(text)

    own = tokens(claim) - tokens(correction)
    if len(own) >= LEDGER_CONTRADICTED_WORDS:
        need = max(LEDGER_CONTRADICTED_WORDS, math.ceil(V0_MATCH_SHARE * len(own)))
        return any(len(own & tokens(p)) >= need for p in paragraphs)
    norm = _retain_norm(claim)
    return (len(_bag(claim)) >= LEDGER_MIN_WORDS and norm in doc_norm
            and any(norm in _retain_norm(p) and not same_statement(correction, p) for p in paragraphs))


def v0_ledger(root: Path, n: int) -> dict:
    """Trace every V0 item to version n; writes evaluations/v_n/traceability.json:
    {"version", "rows": [{"id", "section", "text", "verdict", "status", "reason", "fact"}], "counts", "by_section"}.
    Only what an item says counts, never its label, a Title Case term or a fact's name (ledger_claim): a supported (or
    matched) item is kept when the reconciler's statement, or the item's claim, is said with the same polarity in one
    block (ledger_paragraphs), or when the gate's fact_present finds its fact's statement (_fact_said). A contradicted
    item is contradicted_kept when its own claim words are still said together (_contradiction_kept)."""
    data = read_json(root / "v0_items.json")
    items = [i for i in data.get("items") or [] if isinstance(i, dict)]
    rec = read_json(root / "reconcile.json")
    matched = set(rec.get("matched") or data.get("matched") or [])
    verdicts = {str(v.get("id")): v for v in rec.get("verdicts") or [] if isinstance(v, dict)}
    try:
        facts = read_json(root / "facts.json").get("facts") or []
    except Failure:
        facts = []
    by_v0: Dict[str, dict] = {}
    for fact in facts:
        for vid in ([fact["v0_id"]] if fact.get("v0_id") else []) + list(fact.get("v0_ids") or []):
            by_v0.setdefault(vid, fact)
    doc = version_file(root, n).read_text(encoding="utf-8")
    doc_norm = _retain_norm(_retain_prose(doc))
    paragraphs = ledger_paragraphs(doc)
    one_per_block = "\n\n".join(paragraphs)   # what fact_present reads: one paragraph per block

    def said(text: str) -> bool:
        return len(_bag(text)) >= LEDGER_MIN_WORDS and any(same_statement(text, p) for p in paragraphs)

    rows = []
    for item in items:
        vid = str(item.get("id"))
        verdict = verdicts.get(vid) or {}
        kind = "MATCHED" if vid in matched else str(verdict.get("verdict") or "UNCHECKED").upper()
        fact = by_v0.get(vid)
        if kind == "MATCHED" and fact is None:   # the evidence fact that states it most closely
            bag = _bag(item.get("text", ""))
            fact = max((f for f in facts if f.get("type") != "message" and v0_matched(item, [f])),
                       key=lambda f: len(bag & _bag(f"{f['name']} {f['body']}")) / (1 + len(_bag(f"{f['name']} {f['body']}"))),
                       default=None)
        status, reason = "unchecked", ""
        claim = ledger_claim(item)
        if kind in ("SUPPORTED", "MATCHED"):
            found = (said(_txt(verdict.get("statement"))) or said(claim)
                     or (fact is not None and _fact_said(fact, one_per_block)))
            status = "kept" if found else "missing"
        elif kind == "CONTRADICTED":
            correction = _txt(verdict.get("correction"))
            still = _contradiction_kept(claim, correction, doc_norm, paragraphs)
            status, reason = ("contradicted_kept" if still else "removed"), correction
        elif kind in ("UNSUPPORTED", "OUT_OF_SCOPE"):
            status, reason = "removed", _txt(verdict.get("reason") or verdict.get("correction"))
        rows.append({"id": vid, "section": _txt(item.get("section")), "text": _txt(item.get("text")), "verdict": kind,
                     "status": status, "reason": reason, "fact": (fact or {}).get("id", "")})
    ledger = ledger_from_rows(n, rows)
    eval_dir(root, n).mkdir(parents=True, exist_ok=True)
    write_json(eval_dir(root, n) / "traceability.json", ledger)
    return ledger


def ledger_from_rows(n: int, rows: List[dict]) -> dict:
    """A ledger's file content: its rows, counted in total and by section."""
    counts = {"items": len(rows), "supported": sum(r["verdict"] == "SUPPORTED" for r in rows),
              "matched": sum(r["verdict"] == "MATCHED" for r in rows)}
    counts.update({s: sum(r["status"] == s for r in rows) for s in LEDGER_STATUSES})
    by_section: Dict[str, Dict[str, int]] = {}
    for row in rows:
        by_section.setdefault(row["section"], {s: 0 for s in LEDGER_STATUSES})[row["status"]] += 1
    return {"version": n, "rows": rows, "counts": counts, "by_section": by_section}


def ledger_metrics(ledger: Optional[dict]) -> dict:
    """The metrics keys of a ledger (None values when the draft was not checked); gaps are reported here, never as a
    refine_status."""
    counts = (ledger or {}).get("counts") or {}
    if not ledger:
        return {key: None for key in ("v0_items", "v0_supported", "v0_kept", "v0_missing", "v0_removed",
                                      "v0_contradicted_kept", "v0_gaps")}
    return {"v0_items": counts.get("items", 0),
            "v0_supported": counts.get("supported", 0) + counts.get("matched", 0),
            "v0_kept": counts.get("kept", 0), "v0_missing": counts.get("missing", 0),
            "v0_removed": counts.get("removed", 0), "v0_contradicted_kept": counts.get("contradicted_kept", 0),
            "v0_gaps": [r["text"] for r in ledger.get("rows") or [] if r.get("status") == "missing"][:V0_GAPS_MAX]}


def ledger_summary(ledger: Optional[dict]) -> str:
    counts = (ledger or {}).get("counts")
    if not counts:
        return ""
    return (f"kept={counts.get('kept', 0)} missing={counts.get('missing', 0)} removed={counts.get('removed', 0)} "
            f"contradicted_kept={counts.get('contradicted_kept', 0)} unchecked={counts.get('unchecked', 0)} "
            f"of {counts.get('items', 0)} items ({counts.get('supported', 0) + counts.get('matched', 0)} supported)")


def write_recovery_packet(root: Path, state: dict, n: int, base: int) -> Path:
    """The recovery round's packet: only the supported draft items version `base` left out (with their fact ids,
    names and statements, under their home sections) and the corrections for the contradicted draft statements it
    still holds; the writer adds or fixes those and changes nothing else."""
    plan = read_json(root / "plan.json")
    facts, _ = load_facts(root)
    path = eval_dir(root, base) / "traceability.json"
    ledger = read_json(path) if path.is_file() else (v0_ledger(root, base) if ledger_available(root) else {})
    by_id = {f["id"]: f for f in facts}
    folder = part_dir(root, n)

    def place(section: str) -> Tuple[str, str]:
        if section == OPENING_SECTION and plan["parts"]:
            return plan["parts"][0]["file"], section   # the draft's opening lives in the opening part
        key = section_key(section)
        part = next((p for p in plan["parts"] if key in {section_key(t) for t in p["sections"]}), None)
        return (part["file"] if part else "anywhere"), section

    cover: Dict[Tuple[str, str], List[str]] = {}
    fix: Dict[Tuple[str, str], List[str]] = {}
    # the checked statement of each draft item: what the ledger looks for, so the writer is given it word for word
    # (given only the item's fact, writers restated the fact and the item stayed missing: 34 -> 33, C# Dec 13)
    statements = {str(v.get("id")): _txt(v.get("statement")) for v in read_json(root / "reconcile.json").get("verdicts") or []
                  if isinstance(v, dict)} if (root / "reconcile.json").is_file() else {}
    for row in ledger.get("rows") or []:
        if row.get("status") == "missing":
            fact = by_id.get(row.get("fact") or "")
            home = (plan.get("allocation") or {}).get(fact["id"], "") if fact else ""
            said = statements.get(row["id"]) or row["text"]
            line = f"{row['id']}: {said}" + (f" (fact {fact['id']} {fact['name']})" if fact else "")
            entries = cover.setdefault(place(home or row.get("section", "")), [])
            if line not in entries:   # several draft items of one fact used to repeat the fact's whole body
                entries.append(line)
        elif row.get("status") == "contradicted_kept":
            fix.setdefault(place(row.get("section", "")), []).append(
                f"The version still says \"{row['text'][:220]}\" -> {row['reason']}")
    lines = [f"# Recovery packet: version {n} (copied from v_{base}, scored {overall_of(state, base)})", "",
             f"The parts of version {n} are in `{folder}`. Version {base} left out statements of the CLI draft that the "
             "code supports, kept draft statements the code contradicts, or holds claims the judges found wrong (the "
             "headings below say which). Add or fix ONLY the items below, each in "
             "the part and section it names, in business words; change nothing else. Then run "
             f"`{V3_SCRIPT} check-draft --work-root {shlex.quote(str(root))} --version {n}` and fix what it prints.", ""]

    def block(title: str, groups: Dict[Tuple[str, str], List[str]]) -> None:
        if not groups:
            return
        lines.extend([f"## {title}", ""])
        for (file, section), entries in sorted(groups.items()):
            where_ = f" (`{folder / file}`)" if file.startswith("p_") else ""
            lines.extend([f"### {file}{where_}: {section or 'any section'}", ""])
            lines.extend(f"{k}. {entry}" for k, entry in enumerate(entries, 1))
            lines.append("")

    judged: Dict[Tuple[str, str], List[str]] = {}
    for claim in _json_obj(eval_dir(root, base) / "correctness.json").get("claims") or []:
        verdict = str(claim.get("verdict", "")).upper() if isinstance(claim, dict) else ""
        if verdict in ("CONTRADICTED", "UNSUPPORTED"):
            fix_ = _txt(claim.get("correction")) or "remove it, or reduce it to what the facts support"
            judged.setdefault(place(_txt(claim.get("section"))), []).append(
                f"[{verdict.lower()}] \"{_txt(claim.get('claim'))[:220]}\" -> {fix_}")
    block("Must also cover (from the draft, checked against the code)", cover)
    block("Correct (the draft's statement is contradicted by the code)", fix)
    block("Correct (the judges found these claims wrong; change every place they are stated)", judged)
    path = root / "packets" / f"v_{n}_recover.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, ("\n".join(lines) + "\n").encode("utf-8"))
    return path


def open_write(root: Path, state: dict, n: int, base: Optional[int]) -> None:
    """Create version n (written from the plan, or copied from `base` for a fix round)."""
    folder = part_dir(root, n)
    fresh_dir(folder)
    if base is not None:
        for path in part_dir(root, base).glob("p_*.md"):
            shutil.copyfile(path, folder / path.name)
        shutil.copyfile(version_file(root, base), version_file(root, n))
    else:
        version_file(root, n).write_text("", encoding="utf-8")
    state["versions"][str(n)] = {"origin": "fix" if base is not None else "write", "base": base if base is not None else 0,
                                 "base_sha256": state["versions"][str(base if base is not None else 0)]["sha256"],
                                 "status": "editing", "attempts": 0, "created_at": now()}
    filled = state["versions"][str(base)].get("filled_from_draft") if base is not None else None
    if filled:   # the copied parts still hold the draft's text: the copy check must keep accepting them
        state["versions"][str(n)]["filled_from_draft"] = list(filled)


def open_round(root: Path, state: dict, n: int, base: Optional[int], groups: Optional[List[List[int]]] = None) -> None:
    """Open version n as the round being written by `groups` (default: one writer for every part); caller saves."""
    open_write(root, state, n, base)
    v3 = state["v3"]
    v3["writers"][str(n)] = groups if groups is not None else [[p["index"] for p in read_json(root / "plan.json")["parts"]]]
    v3["current"] = n
    v3["phase"] = "write"


def gate_summary(result: dict) -> dict:
    """What a version's entry keeps of a gate result: the error and warning counts and the gate's stats."""
    return {"errors": len(result["errors"]), "warnings": len(result["warnings"]), **result.get("stats", {})}


def best_written(state: dict) -> Optional[int]:
    """The best scored version written by this run (v_1 and later); ties go to the later version, and a recovery
    round's version is preferred as in best_version."""
    best = None
    for n in version_numbers(state):
        score = overall_of(state, n)
        if n > 0 and score is not None and (best is None or score >= overall_of(state, best)):
            best = n
    return recovery_preferred(state, best)


def needs_recovery(state: dict, n: int) -> bool:
    """One recovery round is due: the draft was checked against the code, no recovery ran yet, and version n's
    ledger has more than V0_RECOVER_SHARE of the supported items missing or still stating what the code contradicts."""
    v3 = state.get("v3") or {}
    if v3.get("draft_check") != "reconcile" or v3.get("recovered"):
        return False
    counts = state["versions"][str(n)].get("ledger") or {}
    base = int(counts.get("supported") or 0) + int(counts.get("matched") or 0)
    lost = int(counts.get("missing") or 0) + int(counts.get("contradicted_kept") or 0)
    return base > 0 and lost > V0_RECOVER_SHARE * base


def needs_correction(state: dict, n: int) -> bool:
    """The judges found claims of version n contradicted by the code or unsupported, no fix round is left (iterations
    used up, or a plateau), and the
    one targeted round (recovery) has not run: it corrects those claims before publishing. With the default single
    version, judge-found contradictions were published unfixed (AT-Notepad, Dec 15: two flagged, both published)."""
    claims = state["versions"][str(n)].get("claims") or {}
    return not (state.get("v3") or {}).get("recovered") and \
        int(claims.get("contradicted") or 0) + int(claims.get("unsupported") or 0) > 0


def v3_decide(state: dict) -> Tuple[str, Optional[str]]:
    # the recovery round's version does not count toward max_iterations (nor toward the plateau check)
    edits = [n for n in version_numbers(state) if n > 0 and not state["versions"][str(n)].get("recovery")]
    best = best_written(state)
    if best is None:  # nothing written by this run was scored: a fix round would only patch the CLI draft
        return "publish", "loop_error"
    if needs_recovery(state, best):
        return "recover", None
    # the threshold is met by the version that will publish (no_worse_than_draft may swap the best written one
    # for the draft), so a 9.6 rewrite never ends a run as threshold_met while the 9.0 draft is published
    published = best_version(state)
    if published is not None and overall_of(state, published) >= state["threshold"]:
        return "publish", "threshold_met"
    if len(edits) >= state["max_iterations"]:
        return ("recover", None) if needs_correction(state, best) else ("publish", "max_iterations")
    if len(edits) >= 2:
        latest = edits[-1]
        earlier = [overall_of(state, m) for m in edits if m < latest and overall_of(state, m) is not None]
        current = overall_of(state, latest)
        if earlier and (current is None or current < max(earlier) + PLATEAU_DELTA):
            return ("recover", None) if needs_correction(state, best) else ("publish", "plateau")
    return "edit", None


def report_lines(root: Path, state: dict) -> List[str]:
    published = state.get("published") or {}
    lines = [f"status={published.get('status')} output={published.get('output')} metrics={published.get('metrics')}"]
    version = published.get("version")
    if version is not None:
        lines.append(f"published=v_{version} overall={published.get('overall')}/10 threshold={state['threshold']}")
        worse = downgrades(state, version)
        if worse:
            lines.append("WARNING published version is worse than the draft on: " + "; ".join(worse))
        elif version == 0 and any(downgrades(state, m) for m in version_numbers(state)):
            lines.append("WARNING the draft was published: every refined version was worse than it on some measure")
    elif state.get("publish_error"):
        lines.append(f"nothing was published: {state['publish_error']['error']}")
    else:
        lines.append("published the CLI draft unchanged")
    lines.append("versions: " + ", ".join(f"v_{n} {overall_of(state, n) if overall_of(state, n) is not None else state['versions'][str(n)]['status']}"
                                          for n in version_numbers(state)))
    capped = (state.get("evidence") or {}).get("capped") or []
    if capped:
        lines.append("evidence_capped=" + ",".join(capped))
    lines += [line for line in evidence_notes(state) if line.startswith("WARNING")]
    if (root / "traceability.json").is_file():
        summary = ledger_summary(read_json(root / "traceability.json"))
        if summary:
            lines.append(f"v0 ledger: {summary}")
    lines.append(f"report={root / 'report.md'}")
    return lines


# Gate errors that are recorded (gate_left) but do not discard a write that still fails them after the repair pass.
SOFT_GATE_ERRORS_RE = re.compile(r"business words|technical terms|is missing; quote|diagram has about|mermaid diagram\(s\)|repeats a statement|have no arrow|a markdown table"
                                 r"|evaluation merges|keep the draft's field|is not described here|only point to another section|give one count"
                                 r"|read from the code are not named here|of its words in v_|of the draft's words for")


def v3_publish(root: Path, state: dict, status: str) -> None:
    version = None
    if not status.startswith("passthrough_"):
        version = best_version(state)
    code, out = run_cmd(cmd_publish, work_root=str(root), output=state["output"], status=status, version=version)
    if code != 0:   # e.g. a template draft with nothing scored: nothing is written, and the report says so
        root, state = load(str(root))
        state["publish_error"] = {"status": status, "error": out.get("error") or out.get("text") or str(out), "at": now()}
        save(root, state)


def v3_reconcile(root: Path, state: dict) -> Optional[dict]:
    """The reconcile phase: check the draft's items against the code before planning. First entry: write
    v0_items.json and launch one reconciler per shard, with the draft's baseline evaluation beside them. Next: relaunch
    once, for the ids a shard left out or answered invalidly. Then merge into reconcile.json and move on to plan.
    Returns the action to print, or None to continue with the next phase. Nothing is published from here."""
    first = state["v3"].get("reconcile") is None
    tasks, note = reconcile_round(root, state, build_facts(read_json(root / "evidence.json")))
    if tasks:
        if first and state["v3"].get("baseline", True):
            shards = len(tasks)
            write_draft_skeleton(root)   # the quality judge reads it; build_plan has not run yet
            code, _ = run_cmd(cmd_begin_eval, work_root=str(root), version=0)
            root, state = load(str(root))
            if code == 0:
                tasks += evaluator_tasks(root, state, 0)
                state["v3"]["baseline_launched"] = True
                save(root, state)
            if len(tasks) > shards:
                note = "the draft's baseline evaluation and " + note
        return launch(state, root, tasks, note)
    root, state = load(str(root))
    state["v3"]["phase"] = "plan"   # with nothing left to check, the plan launches the baseline as before
    save(root, state)
    return None


def reconcile_round(root: Path, state: dict, facts: List[dict]) -> Tuple[List[dict], str]:
    """One step of checking the draft (version 0 of `root`: a run's work root, or a microservices parent's) against
    the code: (reconciler tasks, note) to launch, or ([], "") once reconcile.json is written. First entry: write
    v0_items.json (items `facts` already state are matched) and one reconciler per shard, sized by the run's size
    profile (v3_config); next: relaunch once, for the ids a shard left out or answered invalidly, in smaller chunks
    (v0_retry_chunks); then merge. The state is saved at every change."""
    v3 = state["v3"]
    rec = v3.get("reconcile")
    config = v3_config(state)
    if rec is None:
        items = build_v0_items(version_file(root, 0).read_text(encoding="utf-8"))
        shards, matched = v0_shards(items, facts, config["v0_items_per_shard"], config["v0_max_shards"])
        write_json(root / "v0_items.json", {"items": items, "matched": matched})
        folder = root / "reconcile"
        fresh_dir(folder)
        v3["reconcile"] = {"shards": shards, "retries": {}, "retried": False}
        save(root, state)
        if shards:
            return ([reconciler_task(root, state, k, len(shards), ids) for k, ids in enumerate(shards, 1)],
                    f"checking the draft's items against the code ({len(shards)} reconciler(s))")
    else:
        interrupted = rec.pop("interrupted", None)   # set by forgive_interrupted on resume: a first attempt again
        if interrupted and not rec.get("retried"):
            save(root, state)
            return ([reconciler_task(root, state, k, len(rec["shards"]), rec["shards"][k - 1]) for k in interrupted],
                    f"{len(interrupted)} reconciler(s) stopped by the interruption; launching them again")
    if rec is not None and not rec.get("retried"):
        rec["retried"] = True
        tasks = []
        for k, ids in enumerate(rec["shards"], 1):
            good, problems = _checked_verdicts(read_reconcile(reconcile_file(root, k)), set(ids))
            missing = [vid for vid in ids if vid not in good]
            if missing:
                chunks = v0_retry_chunks(missing, config["v0_items_per_shard"])
                rec["retries"][str(k)] = chunks
                for j, chunk_ids in enumerate(chunks, 1):
                    mine = [p for p in problems   # a problem naming another chunk's id is not this chunk's
                            if not re.match(r"V\d+\b", p) or re.match(r"V\d+\b", p).group(0) in chunk_ids]
                    tasks.append(reconciler_task(
                        root, state, k, len(rec["shards"]), chunk_ids, retry=True, chunk=j, chunks=len(chunks),
                        problems=mine[:MAX_REPORTED] or ["these ids had no verdict in the earlier answer"]))
        save(root, state)
        if tasks:
            shards = len(rec["retries"])
            return tasks, (f"{shards} reconciler(s) left items unanswered; asking once more, "
                           f"in {len(tasks)} smaller task(s)")
    merge_reconcile(root)
    return [], ""


def v3_advance(root: Path) -> dict:
    for _ in range(30):
        root, state = load(str(root))
        v3 = state.setdefault("v3", {"phase": "evidence", "attempts": {}, "writers": {}})
        phase, attempts = v3["phase"], v3["attempts"]
        if phase == "evidence":
            if not attempts.get("evidence"):
                attempts["evidence"] = 1
                save(root, state)
                return launch(state, root, collector_tasks(root, state), "collect the evidence")
            code, out = run_cmd(cmd_check_evidence, work_root=str(root))
            root, state = load(str(root))
            v3, attempts = state["v3"], state["v3"]["attempts"]
            if code == 0:
                # a state from before the draft check has no draft_check key: it plans straight away, as it did;
                # a service sub-run waits for its parent to check the application's draft and route the items
                v3["phase"] = ("reconcile" if v3.get("draft_check") == "reconcile"
                               else "reconcile_wait" if v3.get("await_parent") else "plan")
            elif code == 3:
                v3_publish(root, state, "passthrough_no_application_code")
                root, state = load(str(root))
                state["v3"]["phase"] = "done"
            elif attempts["evidence"] < V3_EVIDENCE_ATTEMPTS:
                attempts["evidence"] += 1
                save(root, state)
                problems = list(out.get("problems") or [])
                if attempts["evidence"] == V3_EVIDENCE_ATTEMPTS:
                    # the last try is the lean one: a collection that keeps running out of room (context compaction on
                    # a large code base) still leaves a usable file instead of handing back the draft unchanged
                    problems.append("Earlier collections ended without a usable file. Keep every entry evidence.json "
                                    "already holds; when it holds none, write it first from mcm_digest.json and "
                                    "source_profile.json. Then read only the files that add business rules, messages and "
                                    "journeys, rewriting the file after every few files.")
                return launch(state, root, collector_tasks(root, state, problems), "evidence was invalid; collect again")
            else:
                v3_publish(root, state, "passthrough_evidence_unavailable")
                root, state = load(str(root))
                state["v3"]["phase"] = "done"
            save(root, state)
            continue
        if phase == "reconcile":
            action = v3_reconcile(root, state)
            if action is not None:
                return action
            continue
        if phase == "reconcile_wait":
            if v3.get("await_parent"):
                return {"action": "wait", "work_root": str(root),
                        "note": "waiting for the application's draft to be checked against the code"}
            v3["phase"] = "plan"   # released: the parent wrote this service's share of the draft's items
            save(root, state)
            continue
        if phase == "plan":
            tasks = []
            if (state["versions"].get("0") or {}).get("status") == "evaluating" and baseline_answered(root):
                # the draft's judges ran beside the reconcilers and are done: score them before the plan is built, so
                # the claims they found wrong reach the writers as corrections, and a limitation saying the same is
                # not a fact (AT-Notepad, Dec 16: a false close rule the v_0 judge had flagged was written into 12
                # lines because the writers ran before its verdict was read)
                tasks += v3_score(root, 0)
                root, state = load(str(root))
                v3 = state["v3"]
            plan = build_plan(root, state)
            add_errata(root, draft_errata(root, state))
            groups = writer_groups(plan, state)
            if v3.get("baseline", True) and not v3.get("baseline_launched"):   # launched beside the reconcilers
                code, out = run_cmd(cmd_begin_eval, work_root=str(root), version=0)
                root, state = load(str(root))
                if code == 0:
                    tasks += evaluator_tasks(root, state, 0)
            v3 = state["v3"]
            open_round(root, state, 1, None, groups)
            save(root, state)
            for w, indexes in enumerate(groups, 1):
                write_packet(root, state, 1, w, len(groups), set(indexes))
            tasks += writer_tasks(root, state, 1, "write")
            baseline = "baseline evaluation and " if any(t["agent"] != WRITER_AGENT for t in tasks) else ""
            return launch(state, root, tasks, f"{baseline}writing v1 ({len(groups)} writer(s))")
        if phase == "write":
            n = v3["current"]
            tasks: List[dict] = []
            for m in version_numbers(state):
                if m != n and state["versions"][str(m)]["status"] == "evaluating":
                    tasks += v3_score(root, m)
                    root, state = load(str(root))
            v3, attempts = state["v3"], state["v3"]["attempts"]
            entry = state["versions"][str(n)]
            if entry["status"] in ("editing", "lint_failed"):
                result = gate(root, state, n)
                root, state = load(str(root))
                v3, attempts, entry = state["v3"], state["v3"]["attempts"], state["versions"][str(n)]
                entry["attempts"] = entry.get("attempts", 0) + 1
                entry["gate"] = gate_summary(result)
                if result["ok"]:
                    entry.update(status="edited", sha256=sha256_file(version_file(root, n)), edited_at=now())
                    entry.pop("lint_errors", None)
                    shutil.copyfile(version_file(root, n), snapshot_file(root, n))
                elif entry["attempts"] < 2:
                    entry.update(status="lint_failed", lint_errors=result["errors"][:MAX_REPORTED])
                    save(root, state)
                    tasks += writer_tasks(root, state, n, "repair", result["errors"])
                    return launch(state, root, tasks, f"v{n} failed its checks; one repair pass")
                else:
                    # a writer whose reply the provider's safety filter blocked leaves its parts unwritten (Haiku 5.5:
                    # 22 of 157 writer sessions, Dec 10; the repair writer of the same parts can be blocked again):
                    # the parts still missing get one more writer before the draft's text stands in for them
                    missing = [e for e in result.get("hard_errors", result["errors"])
                               if re.match(r"^part p_\d{2,}\.md is missing", e)]
                    if missing and not entry.get("rescued"):
                        entry.update(status="lint_failed", rescued=True, lint_errors=result["errors"][:MAX_REPORTED])
                        save(root, state)
                        tasks += writer_tasks(root, state, n, "repair", missing)
                        return launch(state, root, tasks, f"v{n}: {len(missing)} part(s) still missing; one more writer")
                    # parts still missing after that (a writer that stopped) take the draft's own text for their
                    # sections, with its corrections: no worse than the draft, and the refined ones are kept
                    # a template draft (no CLI draft, or a service sub-run) holds placeholders, never content to keep
                    filled = [] if state.get("template_draft") else fill_missing_parts_from_draft(root, n)
                    if filled:
                        entry["filled_from_draft"] = filled
                        save(root, state)
                        result = gate(root, state, n)
                        root, state = load(str(root))
                        v3, attempts, entry = state["v3"], state["v3"]["attempts"], state["versions"][str(n)]
                        entry["gate"] = gate_summary(result)
                    # the hard errors as the gate counted them before its cap (a result without them: the capped list)
                    hard = result.get("hard_errors", [e for e in result["errors"] if not SOFT_GATE_ERRORS_RE.search(e)])
                    if not hard and version_file(root, n).read_text(encoding="utf-8").strip():
                        entry.update(status="edited", sha256=sha256_file(version_file(root, n)), edited_at=now(),
                                     gate_left=result["errors"][:20])
                        shutil.copyfile(version_file(root, n), snapshot_file(root, n))
                    else:
                        entry.update(status="failed", reason="checks failed twice", lint_errors=result["errors"][:MAX_REPORTED], failed_at=now())
                save(root, state)
            if tasks:
                return launch(state, root, tasks, "evaluator retry")
            if entry["status"] == "edited":
                code, out = run_cmd(cmd_begin_eval, work_root=str(root), version=n)
                root, state = load(str(root))
                state["v3"]["phase"] = "eval"
                save(root, state)
                return launch(state, root, evaluator_tasks(root, state, n), f"evaluate v{n}")
            state["v3"]["phase"] = "decide"
            save(root, state)
            continue
        if phase == "eval":
            n = v3["current"]
            tasks = v3_score(root, n)
            root, state = load(str(root))
            if tasks:
                return launch(state, root, tasks, f"evaluator retry for v{n}")
            state["v3"]["phase"] = "decide"
            save(root, state)
            continue
        if phase == "decide":
            action, status = v3_decide(state)
            if action == "publish":
                v3_publish(root, state, status)
                root, state = load(str(root))
                state["v3"]["phase"] = "done"
                save(root, state)
                continue
            base = best_written(state)
            n = max(version_numbers(state)) + 1
            if action == "recover":
                # one targeted round: the draft's supported items the version left out, the contradicted draft
                # statements it kept and the claims the judges found wrong; it does not count toward max_iterations
                facts, errata = load_facts(root)
                known = {e["correction"] for e in errata}
                errata += [e for e in errata_from(root, base) if e["correction"] not in known]
                write_json(root / "facts.json", {**read_json(root / "facts.json"), "facts": facts, "errata": errata})
                open_round(root, state, n, base)
                state["versions"][str(n)]["recovery"] = True
                state["v3"]["recovered"] = True
                save(root, state)
                write_recovery_packet(root, state, n, base)
                return launch(state, root, writer_tasks(root, state, n, "fix"),
                              f"recover v{n} from v{base}: the draft's missing items and the claims the judges found wrong")
            facts, errata = load_facts(root)
            known = {e["correction"] for e in errata}
            errata += [e for e in errata_from(root, base) if e["correction"] not in known]
            # keep every other key of facts.json (the scope rules dropped when the plan was built, ...)
            write_json(root / "facts.json", {**read_json(root / "facts.json"), "facts": facts, "errata": errata})
            open_round(root, state, n, base)
            save(root, state)
            write_fix_packet(root, state, n, base)
            return launch(state, root, writer_tasks(root, state, n, "fix"), f"fix v{n} from v{base}")
        if phase == "done":
            return {"action": "done", "work_root": str(root), "lines": report_lines(root, state)}
    return {"action": "error", "message": "the run did not settle; run status to inspect it"}


def v3_score(root: Path, n: int) -> List[dict]:
    """Score version n; on invalid output return relaunch tasks once, then mark it evaluation_failed."""
    code, out = run_cmd(cmd_score, work_root=str(root), version=n)
    if code == 0:
        return []
    root, state = load(str(root))
    key = f"eval{n}"
    if code == 2 and state["v3"]["attempts"].get(key, 0) < 1:
        state["v3"]["attempts"][key] = 1
        save(root, state)
        return evaluator_tasks(root, state, n, out.get("retry"))
    run_cmd(cmd_eval_failed, work_root=str(root), version=n, reason=json.dumps(out)[:300])
    return []


# ---------------------------------------------------------------- microservices: one FSD per service
#
# The team's golden FSD for a microservices application is one service-scoped FSD per backend service (the gateway
# included), each with the whole template, joined under "# Business Functional Specification — <Service>". A single
# system-level FSD cannot state what each service owns, so its recall and consistency against that golden stay low.
# Here every backend service gets its own sub-run (the v3 pipeline unchanged: evidence, plan, write, gate, judges)
# on that service's code with the frontend as context, all advanced together so their tasks run in parallel, and the
# parent joins the results.

SERVICE_TEMPLATE = """# Business Functional Specification — {title}

**System/Application Name:** {system}
**Document Purpose:** Service-scoped Business Functional Specification
**Analysis Date:** {date}
**Source of Analysis:** Reverse engineering from the service's source code, the shared application screens, and the scan's model of the service
**Scope Exclusions:** This document excludes technical implementation details including programming languages, frameworks, database schemas, system architecture, performance metrics, infrastructure requirements, and deployment specifications
**Intended Audience:** Business managers, product owners, business analysts, compliance officers, end users, stakeholders, operations staff

---

**Executive Overview**

To be written from the service's code.

---

## Business Overview

### What This Service Does

### Who Uses It

### Business Value

## Functional Capabilities

### Core Business Functions

### Feature Specifications

## User Journeys

### Primary User Journeys

### User Actions and Outcomes

## Business Rules and Processes

### Business Logic

### Validation Rules

### Decision Points

## Data and Information

### Business Data Types

### Information Flow

## Business Interfaces

### User Interactions

### External Business Connections

## Glossary
"""
SERVICES_DIR_REL = ".legacyleap/fsd-refine/_services"


def humanize_service(name: str) -> str:
    words = [w for w in re.split(r"[-_.\s]+", name) if w and w.lower() not in ("service", "svc", "api", "ms")]
    title = " ".join(w.capitalize() for w in words) or name
    return "API Gateway" if title.lower() in ("gateway", "api gateway") else f"{title} Service"


def discover_services(root: Path) -> List[dict]:
    """Services of a microservices scan (.legacyleap/service_discovery.json): name, source folder, frontend or not, model.
    [] unless there are at least two backend services (a monolith or a single service keeps the one-document flow)."""
    legacy = discover_local_source(root)
    if not legacy:
        return []
    models: Dict[str, Path] = {}
    for f in sorted((root / "scan_assessment_reports").glob("services/**/meta_cognitive_model.json")):
        try:
            if f.parent.name not in models or f.stat().st_mtime > models[f.parent.name].stat().st_mtime:
                models[f.parent.name] = f
        except OSError:
            continue
    try:
        disc = json.loads((root / ".legacyleap" / "service_discovery.json").read_text(encoding="utf-8"))
        entries = disc.get("services") if isinstance(disc, dict) else None
    except (OSError, ValueError):
        entries = None
    if not isinstance(entries, list):
        # no discovery file (a copied workspace, a pod): the scan's per-service model folders name the services;
        # each is matched to the source folder of the same name
        entries = []
        for name in sorted(models):
            hits = [d for d in Path(legacy).glob("*") if d.is_dir() and d.name == name]
            hits += [d for d in Path(legacy).glob("*/*") if d.is_dir() and d.name == name]
            if hits:
                entries.append({"name": name, "path": str(hits[0].relative_to(legacy))})
    out = []
    for e in entries:
        if not isinstance(e, dict) or not e.get("name") or not e.get("path") \
                or _test_dir_by_name(str(e["name"])) is True:   # Shop.Tests, e2e-tests
            continue
        folder = service_folder(root, Path(legacy), str(e["path"]))
        # a test project by the source profile's rules (HotelReservationTests beside HotelReservation, an xunit
        # project); LabTests or OnlineTest services stay
        if folder is None or is_test_dir(folder):
            continue
        frontend = is_frontend(folder, str(e.get("language") or ""))
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", str(e["name"])).strip("-.") or "service"
        out.append({"name": name, "source": str(folder), "frontend": frontend,
                    "mcm": str(models[e["name"]]) if e["name"] in models else ""})
    return out if sum(1 for s in out if not s["frontend"]) >= 2 else []


def service_folder(root: Path, legacy: Path, rel: str) -> Optional[Path]:
    """The service's folder: discovery paths are relative to the scan's code root, which may be legacy_code itself or
    the repository folder inside it (then the path can start with that folder's name)."""
    rel_path = Path(rel)
    if rel_path.is_absolute() or ".." in rel_path.parts:
        return None
    candidates = [legacy / rel_path, root / "legacy_code" / rel_path]
    if rel_path.parts and rel_path.parts[0] == legacy.name:
        candidates.insert(1, legacy.joinpath(*rel_path.parts[1:]) if len(rel_path.parts) > 1 else legacy)
    return next((c for c in candidates if c.is_dir()), None)


BACKEND_MARKERS = ("pom.xml", "build.gradle", "build.gradle.kts", "go.mod", "requirements.txt", "pyproject.toml",
                   "composer.json", "Gemfile", "Cargo.toml")
FRONTEND_DEPENDENCIES = ("@angular/core", "react", "vue", "svelte", "@sveltejs/kit", "next", "nuxt", "ember-source")
SERVER_DEPENDENCIES = ("express", "@nestjs/core", "fastify", "koa", "hapi", "@hapi/hapi", "restify", "sails")


def is_frontend(folder: Path, language: str) -> bool:
    """A browser application (Angular, React, Vue, ...), not a Node backend or a backend with tooling in package.json."""
    if (folder / "angular.json").is_file():
        return True
    if any((folder / m).is_file() for m in BACKEND_MARKERS) or any(folder.glob("*.csproj")) or any(folder.glob("*.vbproj")) \
            or any(folder.glob("*.sln")):
        return False
    try:
        package = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        deps = {**(package.get("dependencies") or {}), **(package.get("devDependencies") or {})}
    except (OSError, ValueError, AttributeError):
        deps = {}
    if any(d in deps for d in SERVER_DEPENDENCIES):
        return False
    if any(d in deps for d in FRONTEND_DEPENDENCIES):
        return True
    return False if deps else language.lower() in ("typescript", "javascript") and not any(folder.rglob("server.*"))


# ---------------------------------------------------------------- the shared frontend, mapped once
#
# Every service's evidence collector used to get the whole shared frontend and search it for the screens that reach
# its service: a 7-service application paid for reading the same frontend 7 times. The frontend is now mapped once,
# without a model: which API path each frontend file calls, which backend service serves that path (from the paths
# declared in each service's own route code), and which screens and components use those files. Each service's view
# then holds only its slice of the frontend (plus the shared routing, menu and sign-in files) and frontend_map.json.
# When the mapping finds nothing usable, every service gets the whole frontend as before.

FRONTEND_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".vue", ".svelte", ".html")
FRONTEND_SKIP_DIRS = {"node_modules", "dist", "build", ".angular", "coverage", "e2e", ".git", "assets", "public", "www"}
FRONTEND_SHELL_TOKENS = {"app", "main", "index", "routing", "routes", "router", "shell", "layout", "nav", "navbar",
                         "navigation", "sidebar", "rail", "header", "guard", "guards", "interceptor", "interceptors", "auth",
                         "login", "logout", "session", "environment", "env", "config", "paths", "endpoints"}
FRONTEND_I18N_DIRS = {"i18n", "locale", "locales", "lang", "langs", "translations"}


def is_shell_file(name: str) -> bool:
    """Shared files every service gets (routing, layout, sign-in, environment): matched on whole name tokens, so
    `author-list` or a restaurant's `menu-card` stay business screens."""
    tokens = [t for t in re.split(r"[^a-z0-9]+", name.lower()) if t]
    return bool(set(tokens[:-1] or tokens) & FRONTEND_SHELL_TOKENS)
FRONTEND_TEST_RE = re.compile(r"(?i)(\.spec\.|\.test\.|\.stories\.|__tests__|/tests?/)")
BACKEND_EXTENSIONS = (".java", ".kt", ".scala", ".groovy", ".cs", ".vb", ".py", ".js", ".ts", ".go", ".rb", ".php")
ROUTE_HINT_RE = re.compile(r"Mapping\b|@Path\b|Route\b|\broute\b|router\.|app\.(?:get|post|put|patch|delete|use)\b"
                           r"|Http(?:Get|Post|Put|Patch|Delete)\b|urlpatterns|\bpath\(|Map(?:Get|Post|Put|Patch|Delete|Group)\b"
                           r"|@(?:Get|Post|Put|Patch|Delete|Controller)\(|\.route\(")
STRING_RE = re.compile(r"""[`'"]([^`'"\n]{1,200})[`'"]""")
HTTP_CALL_RE = re.compile(r"(?i)\bhttp\w*\.|\bfetch\(|axios|\$\.(?:ajax|get|post)|\b(?:get|post|put|patch|delete)\s*[<(]|url")
IMPORT_RE = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\(\s*|templateUrl\s*:\s*)['"]([^'"\s]+)['"]""")
ROUTE_DEF_RES = (
    re.compile(r"""path\s*:\s*['"]([^'"]*)['"][^{}]*?(?:component|loadComponent|element)\s*:\s*<?\s*(\w+)""", re.S),
    re.compile(r"""<Route[^>]*?path=["']([^"']+)["'][^>]*?(?:element|component)=\{\s*<?\s*(\w+)""", re.S),
)
GENERIC_SEGMENTS = {"api", "rest", "services", "service"}
FRONTEND_MAX_FILE_BYTES = 400_000


def api_segments(path: str) -> List[str]:
    """`/api/v1/reservations/${id}/confirm` -> ['reservations', '{}', 'confirm']: generic leading segments dropped,
    parameters in any syntax ({id}, :id, <id>, ${id}) as '{}'."""
    path = re.sub(r"^\$\{[^}]*\}", "", path.strip())          # a base-URL prefix such as ${root}
    path = re.sub(r"^[a-z]+://[^/]+", "", path).split("?")[0].split("#")[0]
    segs = []
    for seg in path.strip("/").split("/"):
        if not seg:
            continue
        if re.fullmatch(r"\{[^}]*\}|:\w+|<[^>]*>|\$\{[^}]*\}|\*+|\[[^\]]*\]", seg) or "${" in seg:
            segs.append("{}")
        else:
            segs.append(seg.lower())
    while segs and (segs[0] in GENERIC_SEGMENTS or re.fullmatch(r"v\d+", segs[0])):
        segs.pop(0)
    return segs


def frontend_files(folder: Path) -> List[Path]:
    out = []
    memo: Dict[Path, bool] = {}
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if not path.is_file() or any(part in FRONTEND_SKIP_DIRS - {"assets", "public"} for part in rel.parts[:-1]):
            continue
        if any(part in ("assets", "public") for part in rel.parts[:-1]) and not (
                path.suffix.lower() == ".json" and any(part.lower() in FRONTEND_I18N_DIRS for part in rel.parts[:-1])):
            continue
        i18n = path.suffix.lower() == ".json" and any(part.lower() in FRONTEND_I18N_DIRS for part in rel.parts[:-1])
        if i18n:   # on-screen labels and messages: shared by every slice (assets/ is otherwise skipped)
            out.append(path)
            continue
        if path.suffix.lower() in FRONTEND_EXTENSIONS and not FRONTEND_TEST_RE.search("/" + rel.as_posix()) \
                and not under_test_dir(folder, rel.parts[:-1], memo) and not is_test_file(path, root=path.parent):
            try:
                if path.stat().st_size <= FRONTEND_MAX_FILE_BYTES:
                    out.append(path)
            except OSError:
                continue
    return out


def service_routes(folder: Path) -> List[List[str]]:
    """The API paths a backend service declares in its own route code (annotations, attributes, route tables)."""
    routes = []
    memo: Dict[Path, bool] = {}
    for path in folder.rglob("*"):
        rel = path.relative_to(folder).as_posix().lower()
        if not path.is_file() or path.suffix.lower() not in BACKEND_EXTENSIONS or re.search(r"(^|/)(tests?|node_modules|target|bin|obj|build|dist)/", rel) \
                or under_test_dir(folder, path.relative_to(folder).parts[:-1], memo) or is_test_file(path, root=path.parent):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        controller = [re.sub(r"Controller$", "", c).lower() for c in re.findall(r"\bclass\s+(\w+?Controller)\b", text)]
        for line in text.split("\n"):
            if not ROUTE_HINT_RE.search(line):
                continue
            for literal in STRING_RE.findall(line):
                if "/" not in literal and not re.fullmatch(r"[a-z][\w-]*", literal):
                    continue
                if controller and "[controller]" in literal.lower():
                    literal = re.sub(r"(?i)\[controller\]", controller[0], literal)
                segs = api_segments(literal)
                if any(s != "{}" for s in segs) and not any(c in "".join(segs) for c in " =;,()"):
                    routes.append(segs)
    return routes


def route_score(call: List[str], route: List[str]) -> int:
    """How many fixed segments of a declared route lead the called path (0 when the route is not a prefix of it)."""
    if not route or len(route) > len(call):
        return 0
    score = 0
    for c, r in zip(call, route):
        if r == "{}":
            continue
        if c != r:
            return 0
        score += 1
    return score


METHOD_START_RE = re.compile(r"^\s*(?:(?:public|private|protected|static|async|export|readonly|function)\s+)*(\w+)\s*(?:<[^>]*>)?\s*\(\s*$")
HTTP_CLIENT_RE = re.compile(r"(?i)\bhttp\w*\s*\.\s*(?:get|post|put|patch|delete|request|head)\b|\bfetch\s*\(|\baxios\b|\$\.ajax|XMLHttpRequest")
METHOD_DEF_RE = re.compile(r"^\s*(?:(?:public|private|protected|static|async|export|readonly|function)\s+)*(\w+)\s*"
                           r"(?:=\s*(?:async\s*)?\([^)]*\)\s*=>|\([^)]*\)\s*(?::\s*[^{;=]+)?\{)")


def frontend_calls(files: List[Path], folder: Path) -> Tuple[Dict[str, List[List[str]]], set, Dict[str, Dict[str, List[List[str]]]]]:
    """For each frontend file (relative path), the API paths it calls: path literals (with /api/ in them, or on an
    HTTP-call line) and names of path constants defined in another file (`API.users` -> /api/users). Also returns the
    constants files (three or more path constants, such as api-paths.ts: shared by every service, never a call site)
    and, per API client file, which of its methods call which paths (so a screen counts for a service only when it
    uses a method that reaches that service, not every method of a client shared by several services)."""
    texts = {}
    for path in files:
        try:
            texts[path.relative_to(folder).as_posix()] = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    symbols: Dict[str, Tuple[str, List[str]]] = {}
    direct: Dict[str, List[List[str]]] = {}
    defined: Dict[str, int] = {}
    for rel, text in texts.items():
        for line in text.split("\n"):
            if re.match(r"\s*(?:import|export\s+\*|export\s+\{)", line):
                continue
            for literal in STRING_RE.findall(line):
                if literal.startswith(".") or re.search(r"\.(?:service|component|module|ts|js|html|css)$", literal):
                    continue
                if not ("/api/" in literal or literal.startswith("/api") or (literal.startswith(("/", "${")) and HTTP_CALL_RE.search(line))):
                    continue
                segs = api_segments(literal)
                if not any(x != "{}" for x in segs):
                    continue
                direct.setdefault(rel, []).append(segs)
                m = re.match(r"\s*(?:export\s+)?(?:(?:const|let|var|readonly|private|public|protected|static)\s+)*(\w+)\s*[:=]", line)
                if m:
                    defined[rel] = defined.get(rel, 0) + 1
                    symbols.setdefault(m.group(1), (rel, segs))
    # a constants file (api-paths.ts) defines paths and calls nothing; a client class with URL fields is a call site
    constants = {rel for rel, n in defined.items() if n >= 3 and not HTTP_CLIENT_RE.search(texts[rel])}
    calls: Dict[str, List[List[str]]] = {}
    methods: Dict[str, Dict[str, List[List[str]]]] = {}
    uncertain: set = set()
    refs = [(name, segs, re.compile(r"\.\s*" + re.escape(name) + r"\b")) for name, (owner, segs) in symbols.items() if owner in constants]
    for rel, text in texts.items():
        if rel in constants:
            continue
        found: List[List[str]] = []
        current = ""
        for line in text.split("\n"):
            m = METHOD_DEF_RE.match(line) or METHOD_START_RE.match(line)
            if m and m.group(1) not in ("if", "for", "while", "switch", "catch", "return", "constructor", "function"):
                current = m.group(1)
            hits = []
            if not re.match(r"\s*(?:import|export\s+\*|export\s+\{)", line):
                for literal in STRING_RE.findall(line):
                    if literal.startswith(".") or not ("/api/" in literal or literal.startswith("/api")
                                                       or (literal.startswith(("/", "${")) and HTTP_CALL_RE.search(line))):
                        continue
                    segs = api_segments(literal)
                    if any(x != "{}" for x in segs):
                        hits.append(segs)
            hits += [segs for name, segs, pattern in refs if pattern.search(line)]
            found += hits
            if hits and current:
                methods.setdefault(rel, {}).setdefault(current, []).extend(hits)
            elif hits:
                uncertain.add(rel)   # a call outside any method we recognised: do not filter this client's users
        if found:
            calls[rel] = found
    for rel in uncertain:
        methods.pop(rel, None)
    return calls, constants, methods


def import_graph(files: List[Path], folder: Path) -> Dict[str, set]:
    """Which frontend files each file imports: relative imports, and alias imports (`@core/booking.service`,
    `src/app/...`) resolved by a unique match of their path on the frontend's files."""
    known = {p.relative_to(folder).as_posix() for p in files}
    stems: Dict[str, List[str]] = {}
    for k in known:
        stems.setdefault(re.sub(r"(/index)?\.(ts|tsx|js|jsx|mjs|vue|svelte|html)$", "", k), []).append(k)

    def by_suffix(spec: str) -> Optional[str]:
        parts = spec.split("/")
        if parts[0].startswith(("@", "~", "#")) and len(parts) > 1:
            parts = parts[1:]
        tail = "/".join(parts)
        hits = [k for stem, ks in stems.items() if stem == tail or stem.endswith("/" + tail) for k in ks
                if not k.endswith(".html") or tail.endswith(".html")]
        return hits[0] if len(hits) == 1 else None

    graph: Dict[str, set] = {}
    for path in files:
        rel = path.relative_to(folder).as_posix()
        if path.suffix.lower() == ".json":
            graph[rel] = set()
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        deps = set()
        for target in IMPORT_RE.findall(text):
            if target.startswith("."):
                base = os.path.normpath(os.path.join(os.path.dirname(rel), target)).replace(os.sep, "/")
                for candidate in [base] + [base + ext for ext in FRONTEND_EXTENSIONS] + [base + "/index" + ext for ext in (".ts", ".tsx", ".js", ".jsx")]:
                    if candidate in known:
                        deps.add(candidate)
                        break
            elif "/" in target:
                hit = by_suffix(target)
                if hit:
                    deps.add(hit)
        stem = re.sub(r"\.(ts|tsx|js|jsx)$", "", rel)
        if stem + ".html" in known and stem + ".html" != rel:
            deps.add(stem + ".html")   # an Angular component's template beside it
        graph[rel] = deps
    return graph


def map_frontends(frontends: List[dict], backends: List[dict]) -> Dict[str, dict]:
    """Per frontend: {ok, files: {service name: [relative files]}, map: what each service's frontend_map.json says}."""
    routes = {b["name"]: service_routes(Path(b["source"])) for b in backends if "gateway" not in b["name"].lower()}
    result = {}
    for fe in frontends:
        folder = Path(fe["source"])
        files = frontend_files(folder)
        calls, constants, methods = frontend_calls(files, folder)
        texts = {}
        for p in files:
            try:
                texts[p.relative_to(folder).as_posix()] = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
        graph = import_graph(files, folder)
        users: Dict[str, set] = {}
        for rel, deps in graph.items():
            for dep in deps:
                users.setdefault(dep, set()).add(rel)
        shell = {p.relative_to(folder).as_posix() for p in files if is_shell_file(p.name)}
        shell |= constants
        shell |= {p.relative_to(folder).as_posix() for p in files if p.suffix.lower() == ".json"}
        def owners_of(segs: List[str]) -> List[str]:
            # a gateway that routes by service name (/booking-service/..., /booking/...) names the owner itself
            stem = lambda x: re.sub(r"[-_.]?(service|svc|api)$", "", x.lower())
            named = [n for n in routes if segs and segs[0] != "{}" and stem(segs[0]) == stem(n)]
            if named:
                return named
            scores = {n: max((route_score(segs, r) for r in rs), default=0) for n, rs in routes.items()}
            best = max(scores.values(), default=0)
            return sorted(n for n, v in scores.items() if v and v == best)

        call_rows: Dict[str, dict] = {}
        seeds: Dict[str, set] = {name: set() for name in routes}
        for rel, paths in calls.items():
            for segs in paths:
                owners = owners_of(segs)
                key = "/" + "/".join(segs)
                row = call_rows.setdefault(key, {"path": key, "services": owners, "files": []})
                if rel not in row["files"]:
                    row["files"].append(rel)
                for owner in owners:
                    seeds[owner].add(rel)
        matched = sum(1 for r in call_rows.values() if r["services"])
        ok = bool(call_rows) and matched * 2 >= len(call_rows)
        screens = []
        for rel in sorted(shell):
            if "rout" not in rel.lower():
                continue
            text = (folder / rel).read_text(encoding="utf-8", errors="replace")
            for pattern in ROUTE_DEF_RES:
                screens += [{"route": "/" + p.lstrip("/"), "component": c, "file": rel} for p, c in pattern.findall(text)]
        per_service: Dict[str, List[str]] = {}
        for b in backends:
            name = b["name"]
            mine = set(seeds.get(name, set()))
            keep = set(shell)
            for seed in mine:
                keep.add(seed)
                served = [m for m, paths in (methods.get(seed) or {}).items()
                          if any(name in owners_of(segs) for segs in paths)]
                frontier = {u for u in users.get(seed, set()) if u not in shell
                            and (not served or any(re.search(r"\b" + re.escape(m) + r"\s*\(", texts.get(u, "")) for m in served))}
                keep |= frontier
                frontier = {u for f in frontier for u in users.get(f, set()) if u not in shell and u not in calls} - keep
                keep |= frontier     # the parents of those screens (a page that holds the component)
            todo = [k for k in keep if k not in shell]
            while todo:              # what those files need (models, shared widgets, templates), but not other services' clients
                for dep in graph.get(todo.pop(), set()):
                    if dep not in keep and (dep not in calls or dep in mine):
                        keep.add(dep)
                        todo.append(dep)
            screens_kept = keep - shell - {m for m in mine if users.get(m)}   # a client file is not a screen; a page that calls the API is
            # no call reaches this service, or no screen was found for its calls: the map cannot show what the
            # service's screens are, so it gets the whole frontend (None), as before the map
            if "gateway" in name.lower():   # it serves no screen itself: routing, sign-in and the map are its frontend
                per_service[name] = sorted(shell)
            else:
                per_service[name] = sorted(keep) if mine and screens_kept else None
        result[fe["name"]] = {"ok": ok, "files": per_service, "total": len(files),
                              "calls": sorted(call_rows.values(), key=lambda r: r["path"]), "screens": screens[:200]}
    return result


def frontend_map_for(service: dict, fe: dict, mapped: dict) -> dict:
    mine = [r for r in mapped["calls"] if service["name"] in r["services"]]
    return {
        "frontend": fe["name"],
        "service": service["name"],
        "how_to_use": ("The frontend folder holds only the files that reach this service (the screens and components whose "
                       "API calls this service serves, and what they import) plus the shared routing, menu and sign-in "
                       "files. `screens` lists every screen of the application and `calls` every API call with the "
                       "service that serves it, so the application's full list of capabilities is here without reading "
                       "the other screens."),
        "screens": mapped["screens"],
        "calls_to_this_service": mine,
        "calls": [{"path": r["path"], "services": r["services"]} for r in mapped["calls"]],
        "files_included": len(mapped["files"].get(service["name"]) or []) or mapped["total"],
        "files_in_frontend": mapped["total"],
    }


def frontend_sliced(fm: Optional[dict], name: str) -> bool:
    return bool(fm and fm.get("ok") and fm.get("files", {}).get(name))


def service_view(base: Path, service: dict, frontends: List[dict], mapped: Optional[Dict[str, dict]] = None) -> Path:
    """The service's code plus the frontend(s) as context, copied side by side (tools do not follow symlinks). With a
    usable frontend map, only this service's slice of each frontend is copied, with frontend_map.json beside it."""
    view = base / "views" / service["name"]
    fresh_dir(view)
    skip = shutil.ignore_patterns("node_modules", ".git", "target", "bin", "obj", "dist", ".angular", "*.class", "*.jar", "*.dll")
    maps = []
    try:
        shutil.copytree(service["source"], view / service["name"], ignore=skip, symlinks=True, ignore_dangling_symlinks=True)
        for fe in frontends:
            fm = (mapped or {}).get(fe["name"])
            if not frontend_sliced(fm, service["name"]):
                shutil.copytree(fe["source"], view / fe["name"], ignore=skip, symlinks=True, ignore_dangling_symlinks=True)
                if fm and fm.get("ok"):
                    maps.append(frontend_map_for(service, fe, fm))   # the map still lists the screens and calls
                continue
            for rel in fm["files"][service["name"]]:
                src, dst = Path(fe["source"]) / rel, view / fe["name"] / rel
                if src.is_file() and not src.is_symlink():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dst)
            for extra in ("package.json", "README.md"):
                if (Path(fe["source"]) / extra).is_file():
                    (view / fe["name"]).mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(Path(fe["source"]) / extra, view / fe["name"] / extra)
            maps.append(frontend_map_for(service, fe, fm))
    except (OSError, shutil.Error) as exc:
        raise Failure(f"could not copy the code of {service['name']}: {str(exc)[:200]}")
    if maps:
        write_json(view / "frontend_map.json", maps[0] if len(maps) == 1 else {"frontends": maps})
    return view


def service_order(name: str) -> Tuple[int, str]:
    return (0 if "gateway" in name.lower() else 1, name.lower())


def start_services(root: Path, resolved: dict, services: List[dict], threshold: float, max_iterations: int,
                   baseline: bool = True, config: Optional[Dict[str, int]] = None, draft_check: str = "reconcile") -> Path:
    """Set up one sub-run per backend service and the parent that joins them; returns the parent work root.
    With draft_check=reconcile and a real CLI draft, the parent checks the draft's items once (services_reconcile)
    and the services wait for their share of them after their evidence is in."""
    project_id = str(resolved["project_id"]).strip()
    if not project_id or project_id in (".", "..") or re.search(r"[/\\\s]", project_id) or project_id.startswith("_"):
        raise Failure(f"invalid project_id {project_id!r}; use a single directory name")
    parent = root / ".legacyleap" / "fsd-refine" / project_id
    base = root / SERVICES_DIR_REL / project_id
    if base.resolve().parent != (root / SERVICES_DIR_REL).resolve():
        raise Failure(f"services folder {base} is outside {SERVICES_DIR_REL}")
    fresh_dir(base)
    code, out = run_cmd(cmd_init, work_root=str(parent), input=resolved["input"], output=resolved["output"],
                        project_id=project_id, application_id=resolved.get("application_id", ""), threshold=threshold,
                        max_iterations=max_iterations, source=resolved.get("source", ""), mcm=resolved.get("mcm", ""),
                        template_draft=bool(resolved.get("template_draft")))
    if code != 0:
        raise Failure(out.get("error", "init of the parent run failed"))
    frontends = [s for s in services if s["frontend"]]
    backends = sorted((s for s in services if not s["frontend"]), key=lambda s: service_order(s["name"]))
    try:   # once for all services: which frontend files reach which service (no model involved)
        mapped = map_frontends(frontends, backends) if frontends else {}
    except Exception:   # a map is an optimisation: without one every service gets the whole frontend, as before
        mapped = {}
    system = re.sub(r"[_-]+", " ", root.name).strip().title() or "Application"
    names = [humanize_service(s["name"]) for s in backends]
    allowed = sorted({n for n in names} | {"API Gateway", "gateway", "the gateway"} | {s["name"] for s in services})
    # a template draft has no items of its own to check
    draft_check = "ignore" if resolved.get("template_draft") else draft_check
    subs = []
    for service, title in zip(backends, names):
        sub_id = f"{project_id}--{service['name']}"
        sub_root = root / ".legacyleap" / "fsd-refine" / sub_id
        draft = base / "templates" / service["name"] / "Draft_fsd.md"
        draft.parent.mkdir(parents=True, exist_ok=True)
        draft.write_text(SERVICE_TEMPLATE.format(title=title, system=system, date=datetime.now().strftime("%B %d, %Y")), encoding="utf-8")
        view = service_view(base, service, frontends, mapped)
        published = Path(resolved["output"]).parent
        if published.name == OUTPUT_FOLDER:   # v1_refine/Latest_FSD_Document/ -> v1_refine/services/<s>/Latest_FSD_Document/
            output = published.parent / "services" / service["name"] / OUTPUT_FOLDER / "Latest_fsd.md"
        else:
            output = published / "services" / service["name"] / "Latest_fsd.md"
        code, out = run_cmd(cmd_init, work_root=str(sub_root), input=str(draft), output=str(output), project_id=sub_id,
                            application_id=resolved.get("application_id", ""), threshold=threshold,
                            max_iterations=max_iterations, source=str(view), mcm=service.get("mcm", ""), template_draft=True)
        if code != 0:
            raise Failure(f"init of {service['name']} failed: {out.get('error', '')}")
        sub_root, sub_state = load(str(sub_root))
        others = ", ".join(n for n in names if n != title)
        fe = ", ".join(f["name"] for f in frontends) or "none"
        sliced = any(frontend_sliced(mapped.get(f["name"]), service["name"]) for f in frontends)
        frontend_note = (
            f"The source holds this service's code in {service['name']}/ and, from the shared frontend ({fe}), only the "
            f"screens and components that call this service plus the shared routing, menu and sign-in files; "
            f"frontend_map.json lists every screen of the application and which service each API call reaches, so read "
            f"it first and do not look for the other screens. "
            if sliced else
            f"The source holds this service's code in {service['name']}/ and the shared frontend ({fe}) as context only. ")
        sub_state["scope"] = (
            f"This FSD covers only the {title} ({service['name']}) of a microservices system whose other services are: {others}. "
            + frontend_note +
            f"Describe what this service owns and decides, what it does not do (each in its own sentence), which other services it "
            f"calls or is called by and for what (by the names above), how people reach it (the application's screens and the "
            f"gateway), and only the screens, actions and messages that reach this service. Leave out the other services' rules."
        )
        sub_state["allowed_terms"] = allowed
        sub_state["max_words"] = V3_SERVICE_MAX_WORDS
        sub_state["single_checker"] = True
        # the options given to `start` reach every service; defaults scale with the service's own code. A service
        # starts from the service template (no draft of its own to check): the parent checks the application's draft
        # once and routes its items to the services, which wait for them after their evidence is accepted
        sub_state["v3"] = {"phase": "evidence", "attempts": {}, "writers": {}, "baseline": False, "draft_check": "ignore",
                           "config": dict(config or {}), "size_profile": run_size_profile(sub_state)}
        if draft_check == "reconcile":
            sub_state["v3"]["await_parent"] = True
        save(sub_root, sub_state)
        subs.append({"name": service["name"], "title": title, "root": str(sub_root), "done": False})
    parent, state = load(str(parent))
    state["mode"] = "services"
    state["services"] = subs
    state["system_title"] = system
    # the CLI draft (a whole-system FSD) is scored once, as in a monolith run, so the report shows v0 -> refined;
    # the services are still written from their own code under their own outline
    state["v3"] = {"phase": "services", "attempts": {}, "writers": {},
                   "baseline": "pending" if baseline and not state.get("template_draft") else False,
                   "config": dict(config or {}), "size_profile": run_size_profile(state), "draft_check": draft_check}
    save(parent, state)
    return parent


def assemble_services(parent: Path, state: dict) -> dict:
    """Join each service's best version under its H1 in the golden's layout and publish it as the parent's version 1."""
    chunks = [f"# {state.get('system_title', 'Application')} — Microservices FSD", "",
              f"Business Functional Specifications for the {len(state['services'])} services of the application, one per service.",
              ""]
    scores, joined, joined_names = [], 0, []
    kpis: Dict[str, List[str]] = {}
    for svc in state["services"]:
        try:
            sub_root, sub_state = load(svc["root"])
        except Exception:
            continue
        n = best_version(sub_state)
        if n is None:
            continue
        text = version_file(sub_root, n).read_text(encoding="utf-8").strip()
        title = svc["title"]   # from the service's folder name; a bold "... service" phrase in the text is often a rule label
        text = re.sub(r"\A#\s+[^\n]*", f"# Business Functional Specification — {title}", text, count=1)
        if not text.startswith("# "):
            text = f"# Business Functional Specification — {title}\n\n{text}"
        chunks += ["---", "", text, ""]
        scores.append(overall_of(sub_state, n))
        joined_names.append(svc["name"])
        try:
            for field, names in (read_json(eval_dir(sub_root, n) / "quality.json").get("kpi_items") or {}).items():
                kpis.setdefault(field, []).extend(x for x in names if isinstance(x, str))
        except Failure:
            pass
        joined += 1
    if not joined:
        raise Failure("no service produced a scored FSD")
    body = "\n".join(chunks).rstrip() + "\n"
    n = 1
    path = version_file(parent, n)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    snap = snapshot_file(parent, n)
    snap.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, snap)
    write_json(eval_dir(parent, n) / "quality.json", {"kpi_items": kpis})   # the published sidecar counts the services' KPIs
    overall = round(sum(scores) / len(scores), 2)
    missing = [s["name"] for s in state["services"] if s.get("error") or not s.get("done")]
    missing += [s["name"] for s in state["services"] if s["name"] not in missing and s["name"] not in joined_names]
    state.setdefault("versions", {})[str(n)] = {"origin": "services", "status": "scored", "overall": overall,
                                                "sha256": sha256_file(path), "created_at": now(),
                                                "services": {s["name"]: s.get("done") for s in state["services"]}}
    save(parent, state)
    status = "partial_services" if missing else ("threshold_met" if overall >= state["threshold"] else "max_iterations")
    state["versions"][str(n)]["missing_services"] = missing
    save(parent, state)
    try:   # before the publish, whose metrics and report carry it
        ledger = services_ledger(parent, state)
    except (Failure, OSError, KeyError, TypeError, ValueError, AttributeError):
        ledger = None
    code, out = run_cmd(cmd_publish, work_root=str(parent), output=state["output"], status=status, version=n)
    if code != 0:
        raise Failure(out.get("error", "publish failed"))
    parent, state = load(str(parent))
    state["v3"]["phase"] = "done"
    save(parent, state)
    lines = [f"status={status} output={state['output']} services={joined}/{len(state['services'])} overall={overall}/10"
             + (f" missing={','.join(missing)}" if missing else "")]
    if overall_of(state, 0) is not None:
        lines.append(f"v_0 (the CLI draft, scored as one document) {overall_of(state, 0)}/10 -> services {overall}/10")
    if ledger_summary(ledger):
        lines.append(f"v0 ledger: {ledger_summary(ledger)}")
    lines += [f"  {s['name']}: {'done' if s.get('done') and not s.get('error') else s.get('error', 'not finished')}" for s in state["services"]]
    return {"action": "done", "work_root": str(parent), "lines": lines}


def merged_service_evidence(state: dict) -> Optional[dict]:
    """The services' accepted evidence packs joined into one for the whole application (None until every service that
    is still running has one): what the draft's baseline evaluation checks the system-wide CLI draft against."""
    packs = []
    for svc in state["services"]:
        try:
            sub_root, sub = load(svc["root"])
        except Exception:
            continue
        if (sub.get("evidence") or {}).get("status") == "ok":
            packs.append(read_json(sub_root / "evidence.json"))
        elif not svc.get("done"):
            return None
    if not packs:
        return None
    merged: Dict[str, object] = {"schema_version": SCHEMA_VERSION, "project_id": state["project_id"],
                                 "application_id": state.get("application_id", ""), "has_application_code": True}
    languages: List[str] = []
    for pack in packs:
        for lang in ((pack.get("language_evidence") or {}).get("languages") or []):
            if lang not in languages:
                languages.append(lang)
        for key, value in pack.items():
            if isinstance(value, list):
                seen = merged.setdefault(key, [])
                for item in value:
                    if item not in seen:
                        seen.append(item)
    merged["language_evidence"] = {"languages": languages, "code_files": sum(
        int((p.get("language_evidence") or {}).get("code_files") or 0) for p in packs), "sample_files": [],
        "notes": f"Joined from the evidence of {len(packs)} services."}
    return merged


def services_baseline(parent: Path) -> List[dict]:
    """Score the CLI draft once for the whole application: launched with the services' first writers (after their
    evidence is in), scored on the next step. Returns the tasks to add to the batch."""
    parent, state = load(str(parent))
    v3 = state["v3"]
    if v3.get("baseline") == "pending":
        merged = merged_service_evidence(state)
        if merged is None:
            if all(s.get("done") for s in state["services"]):
                v3["baseline"] = "skipped"
                save(parent, state)
            return []
        write_json(parent / "evidence.json", merged)
        code, _ = run_cmd(cmd_check_evidence, work_root=str(parent))
        parent, state = load(str(parent))
        if code != 0:
            state["v3"]["baseline"] = "skipped"
            save(parent, state)
            return []
        if not (parent / "skeleton.md").is_file():
            shutil.copyfile(version_file(parent, 0), parent / "skeleton.md")
        code, _ = run_cmd(cmd_begin_eval, work_root=str(parent), version=0)
        parent, state = load(str(parent))
        if code != 0:
            state["v3"]["baseline"] = "skipped"
            save(parent, state)
            return []
        state["v3"]["baseline"] = "running"
        save(parent, state)
        return evaluator_tasks(parent, state, 0)
    if v3.get("baseline") == "running":
        tasks = v3_score(parent, 0)
        if not tasks:
            parent, state = load(str(parent))
            state["v3"]["baseline"] = "done"
            save(parent, state)
        return tasks
    return []


# ---------------------------------------------------------------- microservices: the CLI draft checked once
#
# The CLI draft is one FSD for the whole application, while each service is written from the service template, so
# the services never check a draft of their own (draft_check=ignore). The parent checks the draft once instead: when
# every running service's evidence is accepted, it builds v0_items.json from the draft, matches the items against the
# services' joined evidence and launches reconcilers for the rest (reconcile_round, as a monolith run does). Then it
# routes each supported, matched or contradicted item to the services whose facts state it best (route_v0_items) and
# writes each service's share as its own v0_items.json and reconcile.json. A service whose evidence is accepted waits
# in phase reconcile_wait until then, so every service's plan is built with its share. The services are advanced
# together by services_advance, so the wait costs no more than the reconcilers' own time.

V0_ROUTED_VERDICTS = ("SUPPORTED", "MATCHED", "CONTRADICTED")


def route_v0_items(verdicts: List[dict], items: List[dict], services: List[dict]) -> Dict[str, List[dict]]:
    """The draft items each service is given, by service name, in draft order. `verdicts` are the reconciler's (a
    matched item has verdict MATCHED); `services` are {"name", "facts"}. A SUPPORTED, MATCHED or CONTRADICTED item
    goes to the service(s) with the fact that states it best (same polarity, V0_MATCH_SHARE of its words); with no
    such fact, to the service(s) whose fact names and bodies share the most of its words; to none when none share
    any. Ties go to every tied service."""
    by_id = {str(i.get("id")): i for i in items if isinstance(i, dict)}
    order = {vid: k for k, vid in enumerate(by_id)}
    said = [(s["name"], [f"{f.get('name', '')} {f.get('body', '')}" for f in s.get("facts") or []
                         if f.get("type") != "message"]) for s in services]
    union = {name: set().union(*(_bag(t) for t in texts)) for name, texts in said}
    routed: Dict[str, List[dict]] = {s["name"]: [] for s in services}
    seen = set()
    for v in verdicts:
        vid, kind = str(v.get("id", "")), str(v.get("verdict", "")).upper()
        if kind not in V0_ROUTED_VERDICTS or vid not in by_id or vid in seen:
            continue
        seen.add(vid)
        item = by_id[vid]
        statement = (_txt(v.get("statement")) if kind == "SUPPORTED" else "") or _txt(item.get("text"))
        if kind == "CONTRADICTED":
            statement += " " + _txt(v.get("correction"))
        bag = _bag(statement)
        if not bag:
            continue
        best = {name: max((len(bag & _bag(t)) / len(bag) for t in texts if negated(t) == negated(statement)), default=0.0)
                for name, texts in said}
        top = max(best.values(), default=0.0)
        if top >= V0_MATCH_SHARE:
            chosen = [name for name, share in best.items() if share == top]
        else:
            overlap = {name: len(bag & words) for name, words in union.items()}
            most = max(overlap.values(), default=0)
            chosen = [name for name, count in overlap.items() if count == most] if most else []
        for name in chosen:
            routed[name].append(item)
    return {name: sorted(found, key=lambda i: order[str(i.get("id"))]) for name, found in routed.items()}


def route_to_services(parent: Path) -> Dict[str, List[str]]:
    """Write each service's share of the parent's checked draft items (v0_items.json and reconcile.json in its work
    root, before its plan is built); returns the routed ids by service name."""
    parent, state = load(str(parent))
    rec = read_json(parent / "reconcile.json")
    inventory = read_json(parent / "v0_items.json")
    matched = list(rec.get("matched") or [])
    verdicts = [v for v in rec.get("verdicts") or [] if isinstance(v, dict)]
    services = []
    for svc in state["services"]:
        if svc.get("done"):
            continue
        sub_root, sub = load(svc["root"])
        if (sub.get("evidence") or {}).get("status") == "ok":
            services.append({"name": svc["name"], "root": sub_root,
                             "facts": build_facts(read_json(sub_root / "evidence.json"))})
    routed = route_v0_items(verdicts + [{"id": vid, "verdict": "MATCHED"} for vid in matched],
                            inventory.get("items") or [], services)
    routes: Dict[str, List[str]] = {}
    for service in services:
        mine = routed.get(service["name"]) or []
        if not mine:
            continue
        ids = [str(i["id"]) for i in mine]
        write_json(service["root"] / "v0_items.json", {"items": mine, "matched": [vid for vid in ids if vid in matched]})
        write_json(service["root"] / "reconcile.json", {"verdicts": [v for v in verdicts if v.get("id") in ids],
                                                        "matched": [vid for vid in ids if vid in matched], "unchecked": []})
        routes[service["name"]] = ids
    return routes


def release_services(parent: Path, routes: Dict[str, List[str]], error: str = "") -> None:
    """End the parent's draft check: the waiting services go on to plan (with their share, when routed)."""
    parent, state = load(str(parent))
    for svc in state["services"]:
        try:
            sub_root, sub = load(svc["root"])
        except Exception:
            continue
        if (sub.get("v3") or {}).get("await_parent"):
            sub["v3"]["await_parent"] = False
            save(sub_root, sub)
    state["v3"].update(reconciled=True, routes=routes)
    if error:
        state["v3"]["reconcile_error"] = error[:300]
    save(parent, state)


def services_reconcile(parent: Path) -> Tuple[List[dict], bool]:
    """The parent's one check of the CLI draft: (reconciler tasks to launch, whether the services were released
    in this call). Starts once every running service's evidence is accepted; a failure releases the services
    without items rather than stopping the run."""
    parent, state = load(str(parent))
    v3 = state["v3"]
    if v3.get("draft_check") != "reconcile" or v3.get("reconciled"):
        return [], False
    merged = merged_service_evidence(state)
    if merged is None:
        if all(s.get("done") for s in state["services"]):
            release_services(parent, {}, "no service evidence to check the draft against")
            return [], True
        return [], False
    try:
        if not (parent / "evidence.json").is_file():
            write_json(parent / "evidence.json", merged)
        tasks, _ = reconcile_round(parent, state, build_facts(merged))
        if tasks:
            return tasks, False
        routes, error = route_to_services(parent), ""
    except (Failure, OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        routes, error = {}, f"{type(exc).__name__}: {exc}"
    release_services(parent, routes, error)
    return [], True


def services_ledger(parent: Path, state: dict) -> Optional[dict]:
    """The application's V0 ledger, joined from the services' ledgers of their best versions and written to the
    parent's traceability.json: an item is kept if any service kept it (or the joined document holds it), and
    missing only when every service it was routed to missed it. None when the draft was not checked."""
    (parent / "traceability.json").unlink(missing_ok=True)
    if not ledger_available(parent):
        return None
    joined = v0_ledger(parent, 1)   # the parent's own check, on the joined document
    found: Dict[str, List[Tuple[str, dict]]] = {}
    for svc in state["services"]:
        try:
            sub_root, sub = load(svc["root"])
            n = best_version(sub)
            rows = v0_ledger(sub_root, n)["rows"] if n and ledger_available(sub_root) else []
        except (Failure, OSError, KeyError, TypeError, ValueError, AttributeError):
            continue
        for row in rows:
            found.setdefault(row["id"], []).append((svc["name"], row))
    routes = state["v3"].get("routes") or {}
    rows = []
    for row in joined["rows"]:
        theirs = found.get(row["id"], [])
        statuses = {r["status"] for _, r in theirs} | {row["status"]}
        status = "kept" if "kept" in statuses else "contradicted_kept" if "contradicted_kept" in statuses else row["status"]
        rows.append(dict(row, status=status, fact=next((r["fact"] for _, r in theirs if r.get("fact")), row["fact"]),
                         services=[name for name, ids in routes.items() if row["id"] in ids]))
    ledger = ledger_from_rows(1, rows)
    write_json(parent / "traceability.json", ledger)
    return ledger


def advance_services(parent: Path, names: Optional[set] = None) -> Tuple[List[dict], List[str], List[str]]:
    """Advance the unfinished service sub-runs (only `names`, when given): (tasks, notes, the services waiting for
    the parent's draft check)."""
    parent, state = load(str(parent))
    tasks, notes, waiting = [], [], []
    for svc in state["services"]:
        if svc.get("done") or (names is not None and svc["name"] not in names):
            continue
        action = safe_advance(Path(svc["root"]))
        kind = action.get("action")
        if kind == "launch":
            tasks.extend(action.get("tasks") or [])
            notes.append(f"{svc['name']}: {action.get('note', '')}")
        elif kind == "wait":
            waiting.append(svc["name"])
        elif kind == "done":
            svc["done"] = True
        else:
            svc["done"], svc["error"] = True, str(action.get("message", "error"))[:300]
    save(parent, state)
    return tasks, notes, waiting


def services_advance(parent: Path) -> dict:
    """Advance every unfinished service sub-run and launch all of their tasks in one batch; join when all are done."""
    tasks, notes, waiting = advance_services(parent)
    checking, released = services_reconcile(parent)   # after the services: their evidence, accepted just now
    if checking:
        tasks.extend(checking)
        notes.append("the application's draft checked against the code")
    if waiting and not released and not tasks and not load(str(parent))[1]["v3"].get("reconciled"):
        # nothing would ever release them: go on without the draft's items
        release_services(parent, {}, "the draft check could not start")
        released = True
    if waiting and released:   # their share of the draft's items is written: plan and write in this same batch
        more, more_notes, _ = advance_services(parent, set(waiting))
        tasks.extend(more)
        notes.extend(more_notes)
    extra = services_baseline(parent)   # after the services: their evidence, accepted just now, is what it checks against
    parent, state = load(str(parent))
    if extra:
        tasks.extend(extra)
        notes.append("draft baseline evaluation")
    if tasks:
        return launch(state, parent, tasks, "; ".join(notes))
    return assemble_services(parent, state)


def forgive_interrupted(root: Path) -> None:
    """On resume, an evidence collection that was killed before it wrote evidence.json does not count as an attempt:
    otherwise the resumed run's only retry is its last one, and one bad collection publishes the draft unchanged.
    A microservices parent passes this on to each unfinished service sub-run."""
    try:
        root, state = load(str(root))
    except Exception:
        return
    v3 = state.get("v3") or {}
    if v3.get("phase") == "evidence" and not (root / "evidence.json").is_file() and (v3.get("attempts") or {}).get("evidence"):
        v3["attempts"]["evidence"] = 0
        save(root, state)
    rec = v3.get("reconcile")
    parent_checking = state.get("mode") == "services" and not v3.get("reconciled")
    if (v3.get("phase") == "reconcile" or parent_checking) and isinstance(rec, dict) and not rec.get("retried"):
        # killed during the first reconcile wave: a reconciler that wrote nothing runs again as a first attempt, so the
        # one retry is left for the ids a reconciler really leaves out
        # a reconciler writes its file first, so "interrupted" means no verdicts yet, not "no file"
        rec["interrupted"] = [k for k in range(1, len(rec.get("shards") or []) + 1)
                              if not ((read_reconcile(reconcile_file(root, k)) or {}).get("verdicts") or [])]
        save(root, state)
    for svc in state.get("services") or []:
        if not svc.get("done"):
            forgive_interrupted(Path(svc["root"]))


def switched_off(value) -> bool:
    """Whether a typed on/off setting (services=, baseline=) says off."""
    return str(value).lower() in ("off", "no", "false", "0")


def cmd_start(args) -> int:
    """Resolve the inputs, start a run, and print the first action."""
    code, resolved = run_cmd(cmd_resolve_input, raw=args.raw or "", root=args.root)
    if code != 0:
        emit({"action": "error", "message": resolved.get("error", "could not resolve the inputs")})
        return 1
    try:
        threshold = float(resolved.get("threshold") or DEFAULT_THRESHOLD)
        max_iterations = int(str(resolved.get("max_iterations") or V3_DEFAULT_MAX_ITERATIONS))
    except ValueError:
        emit({"action": "error", "message": "threshold must be a number (e.g. 9.5) and max_iterations a whole number (e.g. 3)"})
        return 1
    if not 0 < threshold <= 10 or max_iterations < 1:
        emit({"action": "error", "message": "threshold must be above 0 and at most 10, and max_iterations at least 1"})
        return 1
    project_id = resolved["project_id"]
    root = Path(args.root).resolve() / ".legacyleap" / "fsd-refine" / project_id
    raw = parse_raw_arguments(args.raw or "")
    try:
        config = parse_v3_options(raw)
    except Failure as exc:
        emit({"action": "error", "message": str(exc)})
        return 1
    draft_check = str(raw.get("draft_check") or "reconcile").lower()
    if draft_check not in ("reconcile", "ignore"):
        emit({"action": "error", "message": "draft_check must be reconcile (check the draft's items against the code) or ignore"})
        return 1
    if str(raw.get("resume", "")).lower() in ("yes", "on", "true", "1") and (root / "state.json").is_file():
        # carry on an interrupted run (lost connection, restarted pod) from its work root: same draft, same state
        _, previous = load(str(root))
        same_draft = previous.get("input_sha256") == hashlib.sha256(Path(resolved["input"]).read_bytes()).hexdigest() or bool(
            previous.get("template_draft") and resolved.get("template_draft"))  # the template carries the date: it is the same "draft" all week
        if same_draft and (previous.get("v3") or {}).get("phase") not in (None, "done"):
            forgive_interrupted(root)
            action = safe_advance(root)
            kept = (previous.get("v3") or {}).get("draft_check") or "ignore"
            if raw.get("draft_check") and draft_check != kept:   # the run keeps the setting it started with
                action["note"] = (f"draft_check={draft_check} is ignored on resume (this run keeps draft_check={kept}); "
                                  + str(action.get("note") or ""))
            emit(action)
            return 0
    services = [] if switched_off(raw.get("services", "")) else discover_services(Path(args.root).resolve())
    if services:
        try:
            parent = start_services(Path(args.root).resolve(), resolved, services, threshold, max_iterations,
                                    baseline=not switched_off(raw.get("baseline", "on")),
                                    config=config, draft_check=draft_check)
        except Failure as exc:
            emit({"action": "error", "message": f"microservices mode: {exc}"})
            return 1
        emit(safe_advance(parent))
        return 0
    code, out = run_cmd(cmd_init, work_root=str(root), input=resolved["input"], output=resolved["output"],
                        project_id=project_id, application_id=resolved.get("application_id", ""),
                        threshold=threshold, max_iterations=max_iterations,
                        source=resolved.get("source", ""), mcm=resolved.get("mcm", ""),
                        template_draft=bool(resolved.get("template_draft")))
    if code != 0:
        emit({"action": "error", "message": out.get("error", "init failed")})
        return 1
    root, state = load(str(root))
    state["v3"] = {"phase": "evidence", "attempts": {}, "writers": {},
                   "baseline": not state.get("template_draft")
                   and not switched_off(raw.get("baseline", "on")),
                   "config": config, "size_profile": run_size_profile(state),
                   # a template draft (no real V0) and a scoped service run have no draft of their own to check
                   "draft_check": "ignore" if state.get("template_draft") or state.get("scope") else draft_check}
    save(root, state)
    action = safe_advance(root)
    if state.get("warnings"):
        action["warnings"] = state["warnings"]
    emit(action)
    return 0


def safe_advance(root: Path) -> dict:
    """The next action; on an unexpected failure, publish the best version so far and say why, never a traceback."""
    try:
        if (root / "state.json").is_file() and (read_json(root / "state.json") or {}).get("mode") == "services":
            return services_advance(root)
        return v3_advance(root)
    except Exception as exc:  # the hosted flow waits for a published document, whatever went wrong
        message = f"{type(exc).__name__}: {exc}"
        try:
            root, state = load(str(root))
            if (state.get("published") or {}).get("status") == PROVISIONAL_STATUS or (
                    state.get("template_draft") and best_version(state) is not None):
                v3_publish(root, state, "loop_error")
                message += "; published the best version so far as loop_error"
        except Exception as inner:
            message += f"; publishing also failed: {inner}"
        return {"action": "error", "work_root": str(root), "message": message}


def cmd_step(args) -> int:
    emit(safe_advance(Path(args.work_root).absolute()))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="State machine for the universal-fsd-refine agent.")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, handler, help_text: str, version: bool = False) -> argparse.ArgumentParser:
        command = sub.add_parser(name, help=help_text)
        command.add_argument("--work-root", required=True)
        if version:
            command.add_argument("--version", type=int, required=True)
        command.set_defaults(handler=handler)
        return command

    command = add("init", cmd_init, "start a run from the CLI draft and publish the draft provisionally")
    command.add_argument("--input", required=True)
    command.add_argument("--output", required=True)
    command.add_argument("--project-id", required=True)
    command.add_argument("--application-id", default="")
    command.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    command.add_argument("--max-iterations", type=int, default=V3_DEFAULT_MAX_ITERATIONS)
    command.add_argument("--source", default="", help="legacy source tree on disk (the flow copies it to /app/legacy_code)")
    command.add_argument("--mcm", default="", help="meta_cognitive_model.json from the scan")
    command.add_argument("--template-draft", action="store_true",
                         help="the input is the pipeline template (no CLI draft): never publish it")
    add("check-evidence", cmd_check_evidence, "validate evidence.json; exit 3 when no application code was found")
    add("begin-eval", cmd_begin_eval, "open an evaluation round for one version", version=True)
    add("score", cmd_score, "score a version from its two evaluations; exit 2 names evaluators to rerun", version=True)
    command = add("eval-failed", cmd_eval_failed, "record that a version could not be evaluated", version=True)
    command.add_argument("--reason", default="")
    command = add("publish", cmd_publish, "write the chosen version to the output path with its metrics sidecar")
    command.add_argument("--output", required=True)
    command.add_argument("--status", required=True, choices=PUBLISH_STATUSES)
    command.add_argument("--version", type=int)
    add("status", cmd_status, "print a summary of the run")
    command = add("retention", cmd_retention, "how much of the draft (v_0) survives in a version (JSON)")
    command.add_argument("--version", type=int, help="default: the published version, else the best scored one")

    command = sub.add_parser("resolve-input", help="work out init arguments from typed text and the local workspace")
    command.add_argument("--raw", default="", help="the text the caller typed; may be empty")
    command.add_argument("--root", default=".")
    command.set_defaults(handler=cmd_resolve_input)

    command = sub.add_parser("start", help="v3: resolve inputs, start a run, print the first action (JSON)")
    command.add_argument("--raw", default="", help="the text the caller typed; may be empty")
    command.add_argument("--root", default=".")
    command.set_defaults(handler=cmd_start)
    add("step", cmd_step, "v3: check what the last tasks produced and print the next action (JSON)")
    command = add("check-draft", cmd_check_draft, "v3: assemble a written version from its parts and check it", version=True)
    command.add_argument("--parts", default="", help="comma-separated part numbers this writer owns")

    command = sub.add_parser("repeats", help="list statements repeated across sections and where each is kept")
    command.add_argument("--file", required=True)
    command.add_argument("--limit", type=int, default=20)
    command.set_defaults(handler=cmd_repeats)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except Failure as exc:
        print(f"error: {exc}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
