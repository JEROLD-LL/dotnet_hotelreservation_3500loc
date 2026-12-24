#!/usr/bin/env python3
"""
Simple agent-driven modernization pipeline controller.

Coordinates real legacyleap-tui agent invocations, native build/test/startup
validation, bounded repair and checkpoint/resume for application modernization.

Entry point for the modernization-executor multi-agent command.
Agents understand and change code; this script coordinates their execution
and measures results.

Usage (called by the command, not directly by users):
    python3 modernize.py prepare  <workspace>
    python3 modernize.py approve  <workspace> <run-id>
    python3 modernize.py run      <workspace> <run-id>
    python3 modernize.py resume   <workspace> <run-id>
    python3 modernize.py status   <workspace> <run-id>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging

import os
import signal
import subprocess
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SCHEMA_VERSION = 1
MAX_REPAIR_CALLS = 10
DEFAULT_PARITY_THRESHOLD = 100
WORKER_TASK_MAX_RETRIES = 1
RUN_DIR_PREFIX = "run-"

# Activity-aware timeout defaults (seconds)
DEFAULT_TIMEOUT_POLICY = {
    "worker_soft": 900,
    "worker_hard": 1800,
    "test_create_soft": 600,
    "test_create_hard": 1200,
    "parity_soft": 600,
    "parity_hard": 1200,
    "build_timeout": 300,
    "test_timeout": 600,
    "startup_timeout": 120,
    "startup_timeout_lightweight": 60,
    "runtime_timeout": 30,
    "termination_grace": 10,
    "poll_interval": 5.0,
    "quiet_grace": 30.0,
    "startup_grace": 60.0,
}

AGENT_MODERNIZER = "modernization-executor"
AGENT_BEHAVIOR_TESTS = "modernization-behavior-tests"
AGENT_PARITY = "modernization-parity"

STAGES = ["modernize", "test_create", "build", "test_run", "startup", "parity"]
MANDATORY_STEPS = ["modernize", "test_create", "build", "test_run", "startup", "runtime"]
COMMAND_STEP_MAP = {"build": "build", "test": "test_run", "startup": "startup", "runtime": "runtime"}
VALID_WORKER_STATUSES = {"completed", "blocked", "failed"}
POSITIVE_RECEIPT_STATUSES = {"passed", "completed", "success"}
COMMAND_STEPS = set(COMMAND_STEP_MAP.values())
AGENT_STEPS = set(MANDATORY_STEPS) - COMMAND_STEPS
VALID_PIPELINE_STEPS = {"modernize", "test_create", "build", "test_run", "startup",
                        "runtime", "validate", "parity"}

FINAL_STATUSES = {
    "success", "success_with_limitations", "needs_remediation",
    "blocked", "unable_to_verify", "failed", "interrupted",
}

SECRET_ENV_PATTERNS = {"API_KEY", "API_SECRET", "SECRET_KEY", "TOKEN", "PASSWORD",
                       "CREDENTIALS", "AUTH_TOKEN", "ACCESS_TOKEN", "SECRET"}

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

class JsonlHandler(logging.Handler):
    """Append structured JSONL events to the events file."""

    def __init__(self, events_path: Path):
        super().__init__()
        self._path = events_path
        self._seq = 0
        self._written_bytes: list[bytes] = []
        if events_path.exists():
            try:
                text = events_path.read_text()
                lines = text.splitlines()
                valid_lines = []
                for line in lines:
                    if not line.strip():
                        continue
                    try:
                        event = json.loads(line)
                        valid_lines.append(line)
                        seq = event.get("sequence", 0)
                        if seq > self._seq:
                            self._seq = seq
                    except json.JSONDecodeError:
                        pass
                if len(valid_lines) < len([ln for ln in lines if ln.strip()]):
                    events_path.write_text(
                        "\n".join(valid_lines) + ("\n" if valid_lines else ""))
            except OSError:
                pass

    def emit(self, record: logging.LogRecord) -> None:
        self._seq += 1
        event = {
            "schema_version": SCHEMA_VERSION,
            "timestamp_utc": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
            "sequence": self._seq,
            "level": record.levelname,
            "message": record.getMessage(),
        }
        if hasattr(record, "event_data"):
            event.update(record.event_data)
        line = json.dumps(event, default=str) + "\n"
        self._written_bytes.append(line.encode())
        with open(self._path, "a") as f:
            f.write(line)


def setup_logging(run_dir: Path | None = None) -> logging.Logger:
    logger = logging.getLogger("modernize")
    for h in logger.handlers[:]:
        h.close()
        logger.removeHandler(h)
    logger.setLevel(logging.DEBUG)
    console = logging.StreamHandler(sys.stderr)
    console.setLevel(logging.INFO)
    console.setFormatter(logging.Formatter(
        "\033[36m%(asctime)s\033[0m [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S"
    ))
    logger.addHandler(console)
    if run_dir:
        logs_dir = run_dir / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(logs_dir / "controller.log")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(message)s"
        ))
        logger.addHandler(file_handler)
        jsonl_handler = JsonlHandler(run_dir / "events.jsonl")
        logger.addHandler(jsonl_handler)
    return logger


def log_event(logger: logging.Logger, message: str, **data: Any) -> None:
    record = logger.makeRecord(
        logger.name, logging.INFO, "", 0, message, (), None
    )
    record.event_data = data  # type: ignore[attr-defined]
    logger.handle(record)

# ---------------------------------------------------------------------------
# File hashing
# ---------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_str(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def sha256_tree(root: Path) -> str:
    root = root.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Tree root does not exist: {root}")
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_symlink():
            target = p.resolve()
            if not _is_within(target, root):
                raise ValueError(f"Symlink escapes tree boundary: {p} -> {target}")
        if p.is_file() and not p.is_symlink():
            h.update(str(p.relative_to(root)).encode())
            h.update(sha256_file(p).encode())
    return h.hexdigest()

# ---------------------------------------------------------------------------
# Atomic state writes
# ---------------------------------------------------------------------------

def atomic_write_json(path: Path, data: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2, default=str)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _hash_state_serialization(state: dict) -> str:
    """Compute the SHA-256 of the exact bytes atomic_write_json would produce."""
    content = json.dumps(state, indent=2, default=str) + "\n"
    return hashlib.sha256(content.encode()).hexdigest()

# ---------------------------------------------------------------------------
# Lock / process ownership
# ---------------------------------------------------------------------------

class RunLock:
    """File-based lock preventing overlapping writers."""

    def __init__(self, lock_path: Path):
        self._path = lock_path
        self._fd: int | None = None

    def acquire(self) -> bool:
        import fcntl
        try:
            self._fd = os.open(str(self._path), os.O_CREAT | os.O_WRONLY, 0o644)
            fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.write(self._fd, f"{os.getpid()}\n".encode())
            os.fsync(self._fd)
            return True
        except (OSError, BlockingIOError):
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None
            return False

    def release(self) -> None:
        if self._fd is not None:
            import fcntl
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None

    def __enter__(self) -> "RunLock":
        if not self.acquire():
            raise RuntimeError(f"Cannot acquire lock: {self._path}")
        return self

    def __exit__(self, *_: Any) -> None:
        self.release()

# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------

def _resolve_metadata_path(workspace: Path, raw: str) -> Path:
    p = Path(raw)
    if not p.is_absolute():
        p = workspace / p
    return p


def _is_within(child: Path, parent: Path) -> bool:
    try:
        cr = child.resolve()
        pr = parent.resolve()
        return cr == pr or (str(cr) + os.sep).startswith(str(pr) + os.sep)
    except (OSError, ValueError):
        return False

# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def discover_workspace(workspace: Path) -> dict:
    """Discover inputs, legacy capabilities and workspace configuration."""
    meta_path = workspace / ".legacyleap" / "metadata.json"
    if not meta_path.exists():
        raise FileNotFoundError(f"No metadata.json at {meta_path}")

    with open(meta_path) as f:
        metadata = json.load(f)

    legacy_code_raw = metadata.get("legacy_code", "legacy_code")
    legacy_code = _resolve_metadata_path(workspace, legacy_code_raw)
    ws_resolved = workspace.resolve()
    legacy_outside = not _is_within(legacy_code, ws_resolved)

    legacy_project = metadata.get("legacy_project_name", "")
    if legacy_project:
        legacy_root = legacy_code / legacy_project
    elif legacy_code.is_dir() and not legacy_outside:
        subdirs = [d for d in legacy_code.iterdir()
                   if d.is_dir() and not d.name.startswith(".")]
        if len(subdirs) == 1:
            legacy_root = subdirs[0]
        elif len(subdirs) > 1:
            raise ValueError(
                f"Multiple legacy projects in {legacy_code}; "
                "set legacy_project_name in metadata")
        else:
            legacy_root = legacy_code
    else:
        legacy_root = legacy_code

    legacy_root_exists = (legacy_root.is_dir()
                          and not legacy_outside
                          and _is_within(legacy_root, ws_resolved))

    recs_path = None
    for c in sorted(workspace.glob(
            "modernization/*/recommendations/MODERNIZATION_RECOMMENDATIONS.md"),
            reverse=True):
        if c.exists():
            recs_path = c
            break
    if not recs_path:
        bare = (workspace / "modernization" / "recommendations"
                / "MODERNIZATION_RECOMMENDATIONS.md")
        if bare.exists():
            recs_path = bare

    dep_map_path = None
    for c in sorted(workspace.glob(
            "modernization/*/dependencies/DEPENDENCY_MAP.md"), reverse=True):
        if c.exists():
            dep_map_path = c
            break
    if not dep_map_path:
        bare = workspace / "modernization" / "dependencies" / "DEPENDENCY_MAP.md"
        if bare.exists():
            dep_map_path = bare

    installed_agents: list[str] = []
    agent_dir = workspace / ".legacyleap" / "agent" / "leap-os"
    if agent_dir.is_dir():
        installed_agents = [f.stem for f in sorted(agent_dir.glob("*.md"))]

    config_path = workspace / "leap-os" / "config.yml"
    config_version = None
    if config_path.exists():
        for line in config_path.read_text().splitlines():
            if line.startswith("version:"):
                config_version = line.split(":", 1)[1].strip()
                break

    model_env = os.environ.get("MODERNIZATION_MODEL", "")

    scan_reports_raw = metadata.get("scan_assessment_reports", "")
    mcm_path = None
    if scan_reports_raw:
        scan_reports = _resolve_metadata_path(workspace, scan_reports_raw)
        if scan_reports.is_dir():
            candidate_mcm = scan_reports / "meta_cognitive_model.json"
            if candidate_mcm.exists():
                mcm_path = candidate_mcm

    missing: list[str] = []
    for agent_id in [AGENT_MODERNIZER, AGENT_BEHAVIOR_TESTS, AGENT_PARITY]:
        if agent_id not in installed_agents:
            missing.append(agent_id)

    return {
        "workspace": str(workspace),
        "metadata": metadata,
        "legacy_root": str(legacy_root),
        "legacy_root_exists": legacy_root_exists,
        "recommendations_path": str(recs_path) if recs_path else None,
        "dependency_map_path": str(dep_map_path) if dep_map_path else None,
        "mcm_path": str(mcm_path) if mcm_path else None,
        "installed_agents": installed_agents,
        "required_agents": {
            "modernizer": AGENT_MODERNIZER,
            "behavior_tests": AGENT_BEHAVIOR_TESTS,
            "parity": AGENT_PARITY,
        },
        "missing_agents": missing,
        "config_version": config_version,
        "model_override": model_env or None,
        "project_name": metadata.get("name", ""),
        "legacy_backend": metadata.get("legacy_backend", ""),
        "legacy_framework": metadata.get("legacy_framework", ""),
        "migration_config": metadata.get("migration_config", ""),
    }

# ---------------------------------------------------------------------------
# Plan creation and approval
# ---------------------------------------------------------------------------

def create_plan(discovery: dict, output_version: str = "v_1") -> dict:
    """Build the approval plan from discovery."""
    ws = Path(discovery["workspace"])
    output_root = ws / "modernization" / output_version / "modernized_code"

    plan = {
        "schema_version": SCHEMA_VERSION,
        "workspace": discovery["workspace"],
        "project_name": discovery["project_name"],
        "legacy_root": discovery["legacy_root"],
        "legacy_backend": discovery["legacy_backend"],
        "legacy_framework": discovery["legacy_framework"],
        "migration_config": discovery["migration_config"],
        "recommendations_path": discovery["recommendations_path"],
        "dependency_map_path": discovery["dependency_map_path"],
        "mcm_path": discovery["mcm_path"],
        "output_root": str(output_root),
        "output_version": output_version,
        "agents": {
            "modernizer": AGENT_MODERNIZER,
            "behavior_tests": AGENT_BEHAVIOR_TESTS,
            "parity": AGENT_PARITY,
        },
        "model_policy": {
            "override": discovery["model_override"],
            "source": ("MODERNIZATION_MODEL env"
                       if discovery["model_override"]
                       else "native_tui_config"),
        },
        "parity_threshold": DEFAULT_PARITY_THRESHOLD,
        "repair_budget": MAX_REPAIR_CALLS,
        "worker_retry_limit": WORKER_TASK_MAX_RETRIES,
        "timeout_policy": dict(DEFAULT_TIMEOUT_POLICY),
        "commands": {},
        "capabilities": [],
        "critical_capabilities": [],
        "approved": False,
        "approved_at": None,
        "approved_by": None,
    }

    plan["commands"] = _default_commands_for_stack(
        discovery["legacy_backend"], output_root)

    return plan


def _default_commands_for_stack(backend: str, output_root: Path) -> dict:
    if backend == "java":
        pom = str(output_root / "pom.xml")
        return {
            "build": {
                "argv": ["mvn", "-f", pom, "compile", "-q"],
                "cwd": str(output_root), "timeout": 300,
            },
            "test": {
                "argv": ["mvn", "-f", pom, "test", "-q"],
                "cwd": str(output_root), "timeout": 600,
                "report_path": str(
                    output_root / "target" / "surefire-reports"),
            },
            "startup": {
                "argv": ["mvn", "-f", pom, "spring-boot:run"],
                "cwd": str(output_root), "timeout": 120,
                "service": True,
                "readiness": {
                    "http": {"url": "http://localhost:8080/actuator/health",
                             "expect_status": 200}},
            },
            "runtime": {
                "argv": ["curl", "-sf", "http://localhost:8080/actuator/health"],
                "cwd": str(output_root), "timeout": 30,
            },
        }
    if backend == "dotnet":
        return {
            "build": {"argv": ["dotnet", "build", "--nologo", "-v", "q"],
                      "cwd": str(output_root), "timeout": 300},
            "test": {"argv": ["dotnet", "test", "--nologo", "-v", "q"],
                     "cwd": str(output_root), "timeout": 600},
            "startup": {"argv": ["dotnet", "run", "--no-build"],
                        "cwd": str(output_root), "timeout": 120,
                        "service": True,
                        "readiness": {
                            "http": {"url": "http://localhost:5000/health",
                                     "expect_status": 200}}},
            "runtime": {"argv": ["curl", "-sf", "http://localhost:5000/health"],
                        "cwd": str(output_root), "timeout": 30},
        }
    if backend == "python":
        report = str(output_root / "test-report.xml")
        return {
            "build": {"argv": ["pip", "install", "-e", "."],
                      "cwd": str(output_root), "timeout": 300},
            "test": {"argv": ["python", "-m", "pytest", "--tb=short", "-q",
                              "--junitxml", report],
                     "cwd": str(output_root), "timeout": 600,
                     "report_path": report},
            "startup": {"argv": ["python", "-m", "app"],
                        "cwd": str(output_root), "timeout": 60,
                        "service": True,
                        "readiness": {
                            "http": {"url": "http://localhost:8000/health",
                                     "expect_status": 200}}},
            "runtime": {"argv": ["curl", "-sf", "http://localhost:8000/health"],
                        "cwd": str(output_root), "timeout": 30},
        }
    if backend in ("node", "nodejs", "javascript", "typescript"):
        return {
            "build": {"argv": ["npm", "run", "build"],
                      "cwd": str(output_root), "timeout": 300},
            "test": {"argv": ["npm", "test"],
                     "cwd": str(output_root), "timeout": 600},
            "startup": {"argv": ["npm", "start"],
                        "cwd": str(output_root), "timeout": 60,
                        "service": True,
                        "readiness": {
                            "http": {"url": "http://localhost:3000/health",
                                     "expect_status": 200}}},
            "runtime": {"argv": ["curl", "-sf", "http://localhost:3000/health"],
                        "cwd": str(output_root), "timeout": 30},
        }
    return {}


def plan_digest(plan: dict) -> str:
    stable = {k: v for k, v in plan.items()
              if k not in ("approved", "approved_at", "approved_by",
                           "approved_plan_sha256",
                           "_approved_recommendations_sha256")}
    return sha256_str(json.dumps(stable, sort_keys=True, default=str))


def validate_plan_for_approval(plan: dict) -> list[str]:
    errors: list[str] = []
    if not plan.get("capabilities"):
        errors.append("Empty capability inventory")
    threshold = plan.get("parity_threshold")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        errors.append(f"Invalid parity_threshold type: {type(threshold).__name__}")
    elif threshold != threshold:
        errors.append("parity_threshold is NaN")
    elif threshold < 0 or threshold > 100:
        errors.append(f"parity_threshold out of range: {threshold}")
    budget = plan.get("repair_budget", 0)
    if not isinstance(budget, (int, float)) or isinstance(budget, bool) or budget < 0:
        errors.append(f"Invalid repair_budget: {budget}")
    commands = plan.get("commands", {})
    if not commands:
        errors.append("Empty command set")
    else:
        required_commands = {v: k for k, v in COMMAND_STEP_MAP.items()}
        for step_name in MANDATORY_STEPS:
            cmd_key = required_commands.get(step_name)
            if cmd_key and cmd_key not in commands:
                errors.append(
                    f"Missing command for mandatory step '{step_name}': "
                    f"no '{cmd_key}' command configured")
        startup = commands.get("startup", {})
        if startup.get("service"):
            readiness = startup.get("readiness", {})
            if not any(readiness.get(k) for k in ("http", "file", "port")):
                errors.append(
                    "Service startup has no readiness check configured "
                    "(requires http, file or port)")
    return errors


def approve_plan(plan: dict) -> dict:
    plan["approved"] = True
    plan["approved_at"] = datetime.now(timezone.utc).isoformat()
    plan["approved_by"] = "command"
    plan["approved_plan_sha256"] = plan_digest(plan)
    recs_path = plan.get("recommendations_path")
    if recs_path and Path(recs_path).exists():
        plan["_approved_recommendations_sha256"] = sha256_file(Path(recs_path))
    return plan

# ---------------------------------------------------------------------------
# Run directory management
# ---------------------------------------------------------------------------

def create_run_dir(workspace: Path, run_id: str | None = None) -> tuple[Path, str]:
    if not run_id:
        run_id = f"run-{uuid.uuid4().hex[:8]}"
    if os.path.isabs(run_id):
        raise ValueError(f"Absolute run ID not allowed: {run_id}")
    if ".." in Path(run_id).parts or run_id == ".":
        raise ValueError(f"Invalid run ID: {run_id}")
    base = workspace / ".legacyleap" / "modernization" / "runs" / run_id
    if not _is_within(base, workspace):
        raise ValueError(f"Run ID escapes workspace: {run_id}")
    for subdir in ["tasks", "prompts", "results", "logs", "changes", "evidence"]:
        (base / subdir).mkdir(parents=True, exist_ok=True)
    return base, run_id


def save_plan(run_dir: Path, plan: dict) -> None:
    atomic_write_json(run_dir / "plan.json", plan)


def load_state(run_dir: Path) -> dict | None:
    state_path = run_dir / "state.json"
    if state_path.exists():
        with open(state_path) as f:
            return json.load(f)
    return None


def save_state(run_dir: Path, state: dict) -> None:
    state["_checkpoint_generation"] = state.get("_checkpoint_generation", 0) + 1
    state["_checkpoint_time"] = datetime.now(timezone.utc).isoformat()
    atomic_write_json(run_dir / "state.json", state)


class _TerminationRequest(SystemExit):
    """Raised by SIGTERM handler to trigger durable shutdown."""
    pass


def _install_sigterm_handler(run_dir: Path, state_ref: list[dict],
                             plan_ref: list[dict],
                             logger: logging.Logger) -> None:
    """Install a SIGTERM handler that saves state and raises for cleanup."""
    def _on_sigterm(signum, frame):
        try:
            st = state_ref[0] if state_ref else {}
            st["status"] = "interrupted"
            st["_interrupted_by"] = "SIGTERM"
            save_state(run_dir, st)
            if plan_ref:
                generate_summary(run_dir, st, plan_ref[0])
            log_event(logger, "Interrupted by SIGTERM", event="run.sigterm")
        except Exception:
            pass
        raise _TerminationRequest(143)
    signal.signal(signal.SIGTERM, _on_sigterm)


def initial_state(run_id: str, plan_sha: str) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "approved_plan_sha256": plan_sha,
        "status": "running",
        "next_step": "modernize",
        "source_sha256": None,
        "candidate_sha256": None,
        "repair_calls_used": 0,
        "elapsed_active_seconds": 0,
        "steps": {},
        "open_findings": [],
        "active_process": None,
        "_checkpoint_generation": 0,
        "_initial_fingerprints": None,
        "_timeout_budget": {},
    }


def _capture_initial_fingerprints(
    plan: dict, run_dir: Path,
) -> dict:
    """Snapshot controller, agent and input identities before pipeline work."""
    fp: dict[str, Any] = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }
    controller_path = Path(__file__).resolve()
    if controller_path.exists():
        try:
            fp["controller_sha256"] = sha256_file(controller_path)
        except OSError:
            fp["controller_sha256"] = "unavailable"
    agent_dir = Path(plan["workspace"]) / ".legacyleap" / "agent" / "leap-os"
    if agent_dir.is_dir():
        fp["agent_hashes"] = {}
        for name in [AGENT_MODERNIZER, AGENT_BEHAVIOR_TESTS, AGENT_PARITY]:
            af = agent_dir / f"{name}.md"
            if af.exists():
                try:
                    fp["agent_hashes"][name] = sha256_file(af)
                except OSError:
                    fp["agent_hashes"][name] = "unavailable"
    recs_path = plan.get("recommendations_path")
    if recs_path and Path(recs_path).exists():
        try:
            fp["recommendations_sha256"] = sha256_file(Path(recs_path))
        except OSError:
            pass
    plan_path = run_dir / "plan.json"
    if plan_path.exists():
        try:
            fp["plan_sha256"] = sha256_file(plan_path)
        except OSError:
            pass
    workspace_controller = Path(plan["workspace"]) / ".legacyleap" / "profiles" / "default" / "scripts" / "modernization" / "modernize.py"
    if workspace_controller.exists():
        try:
            fp["workspace_controller_sha256"] = sha256_file(workspace_controller)
        except OSError:
            pass
    home_base = Path.home() / ".legacyleap" / "profiles" / "default" / "scripts" / "modernization" / "modernize.py"
    if home_base.exists():
        try:
            fp["home_controller_sha256"] = sha256_file(home_base)
        except OSError:
            pass
    return fp

def _detect_installed_drift(state: dict, plan: dict) -> dict:
    """Compare current installed fingerprints against initial capture."""
    initial = state.get("_initial_fingerprints") or {}
    if not initial:
        return {}
    drift: dict[str, dict] = {}
    controller_path = Path(__file__).resolve()
    if controller_path.exists() and initial.get("controller_sha256"):
        try:
            current = sha256_file(controller_path)
            if current != initial["controller_sha256"]:
                drift["controller"] = {
                    "initial": initial["controller_sha256"],
                    "current": current,
                }
        except OSError:
            pass
    for key, label in [("workspace_controller_sha256", "workspace_controller"),
                       ("home_controller_sha256", "home_controller")]:
        if initial.get(key) and initial.get("controller_sha256"):
            if initial[key] != initial["controller_sha256"]:
                drift[label] = {
                    "differs_from_source": True,
                    "installed": initial[key],
                    "source": initial["controller_sha256"],
                }
    for agent_name, expected_hash in initial.get("agent_hashes", {}).items():
        af = (Path(plan["workspace"]) / ".legacyleap" / "agent"
              / "leap-os" / f"{agent_name}.md")
        if af.exists():
            try:
                current = sha256_file(af)
                if current != expected_hash:
                    drift[f"agent:{agent_name}"] = {
                        "initial": expected_hash,
                        "current": current,
                    }
            except OSError:
                pass
    return drift


# ---------------------------------------------------------------------------
# Artifact index
# ---------------------------------------------------------------------------

def update_artifact_index(run_dir: Path, path: str, producer: str,
                          digest: str, status: str = "valid") -> None:
    idx_path = run_dir / "artifacts.json"
    index: dict = {}
    if idx_path.exists():
        with open(idx_path) as f:
            index = json.load(f)
    index[path] = {
        "producer": producer,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "content_sha256": digest,
        "status": status,
    }
    atomic_write_json(idx_path, index)

# ---------------------------------------------------------------------------
# Secret redaction
# ---------------------------------------------------------------------------

def _collect_secrets() -> list[str]:
    secrets: list[str] = []
    for key in os.environ:
        for pattern in SECRET_ENV_PATTERNS:
            if pattern in key.upper():
                val = os.environ[key]
                if val and len(val) > 4:
                    secrets.append(val)
                break
    return secrets


def _redact_file(path: Path, secrets: list[str]) -> None:
    if not path.exists() or not secrets:
        return
    text = path.read_text()
    for secret in secrets:
        text = text.replace(secret, "[REDACTED]")
    path.write_text(text)

# ---------------------------------------------------------------------------
# Worker result validation
# ---------------------------------------------------------------------------

def _validate_worker_result(
    worker_result: Any, task: dict, run_dir: Path,
    workspace: Path | None = None,
) -> tuple[bool, str]:
    if not isinstance(worker_result, dict):
        return False, f"Worker result is not a JSON object: {type(worker_result).__name__}"
    if not worker_result:
        return False, "Worker result is empty"
    if worker_result.get("schema_version") != task.get("schema_version", SCHEMA_VERSION):
        return False, "Schema version mismatch"
    if worker_result.get("run_id") != task.get("run_id"):
        return False, "Run ID mismatch"
    if worker_result.get("task_id") != task.get("task_id"):
        return False, "Task ID mismatch"
    if worker_result.get("approved_plan_sha256") != task.get("approved_plan_sha256"):
        return False, "Approval digest mismatch"
    status = worker_result.get("status")
    if status not in VALID_WORKER_STATUSES:
        return False, f"Unknown worker status: {status}"
    findings = worker_result.get("findings", [])
    if not isinstance(findings, list):
        return False, f"findings is not a list: {type(findings).__name__}"
    changed_files = worker_result.get("changed_files", [])
    if not isinstance(changed_files, list):
        return False, f"changed_files is not a list: {type(changed_files).__name__}"
    output_root = (Path(task["output_root"]).resolve()
                   if task.get("output_root") else None)
    for cf in changed_files:
        if output_root:
            resolved = (output_root / cf).resolve()
            if not _is_within(resolved, output_root):
                return False, f"Changed file escapes output root: {cf}"
    version_root = None
    if task.get("output_version") and output_root:
        version_root = output_root.parent

    for artifact in worker_result.get("artifacts", []):
        if isinstance(artifact, dict):
            artifact_path = artifact.get("path")
            if not artifact_path:
                artifact_path = artifact.get("file")
            if not artifact_path:
                return False, "Artifact object missing 'path' key"
            if not isinstance(artifact_path, str):
                return False, f"Artifact path is not a string: {type(artifact_path).__name__}"
        elif isinstance(artifact, str):
            artifact_path = artifact
        else:
            return False, f"Artifact must be a string or object, got {type(artifact).__name__}"
        if not artifact_path:
            return False, "Empty artifact path"
        resolved = _resolve_evidence_in_roots(
            artifact_path, run_dir, output_root, workspace,
            version_root=version_root)
        if resolved is None:
            return False, f"Missing or unreachable artifact: {artifact_path}"
    return True, ""

# ---------------------------------------------------------------------------
# Activity-aware deadline monitoring
# ---------------------------------------------------------------------------

def _wait_with_activity_monitor(
    proc: subprocess.Popen,
    soft_timeout: float,
    hard_timeout: float,
    log_files: list[Path],
    logger: logging.Logger,
    *,
    poll_interval: float = 5.0,
    quiet_grace: float = 30.0,
    startup_grace: float = 60.0,
    label: str = "worker",
) -> dict:
    """Wait for proc with activity-aware soft deadline extension.

    Polls log file sizes at poll_interval. Fresh output extends the soft
    deadline within the absolute hard_timeout. A startup_grace period
    allows initial silence. After startup, quiet_grace allows buffered
    output gaps.

    Returns {"timed_out": bool, "extensions": [...], "final_reason": str,
             "elapsed": float, "last_output_offset": dict}.
    """
    start = time.monotonic()
    soft_deadline = start + soft_timeout
    hard_deadline = start + hard_timeout
    last_sizes: dict[str, int] = {}
    for lf in log_files:
        try:
            last_sizes[str(lf)] = lf.stat().st_size if lf.exists() else 0
        except OSError:
            last_sizes[str(lf)] = 0
    last_activity = start
    extensions: list[dict] = []
    in_startup = True

    while True:
        now = time.monotonic()
        elapsed = now - start

        if proc.poll() is not None:
            return {
                "timed_out": False, "extensions": extensions,
                "final_reason": f"exited:{proc.returncode}",
                "elapsed": elapsed, "last_output_offset": last_sizes,
            }

        if now >= hard_deadline:
            logger.warning(
                f"[{label}] hard deadline reached ({hard_timeout:.0f}s)")
            return {
                "timed_out": True, "extensions": extensions,
                "final_reason": f"hard_deadline:{hard_timeout:.0f}s",
                "elapsed": elapsed, "last_output_offset": last_sizes,
            }

        has_new_output = False
        for lf in log_files:
            try:
                current_size = lf.stat().st_size if lf.exists() else 0
            except OSError:
                current_size = 0
            prev = last_sizes.get(str(lf), 0)
            if current_size > prev:
                has_new_output = True
                last_sizes[str(lf)] = current_size

        if has_new_output:
            last_activity = now
            if in_startup:
                in_startup = False
            old_soft = soft_deadline
            proposed = min(now + soft_timeout * 0.5, hard_deadline)
            soft_deadline = max(soft_deadline, proposed)
            if soft_deadline > old_soft:
                ext_info = {
                    "at_elapsed": round(elapsed, 1),
                    "old_deadline": round(old_soft - start, 1),
                    "new_deadline": round(soft_deadline - start, 1),
                    "reason": "fresh_output",
                }
                extensions.append(ext_info)
                logger.info(
                    f"[{label}] soft deadline extended to "
                    f"{soft_deadline - start:.0f}s (output activity)")

        grace = startup_grace if in_startup else quiet_grace
        effective_soft = max(soft_deadline, last_activity + grace)
        effective_soft = min(effective_soft, hard_deadline)

        if now >= effective_soft and not has_new_output:
            logger.warning(
                f"[{label}] soft deadline expired at {elapsed:.0f}s "
                f"(quiet for {now - last_activity:.0f}s)")
            return {
                "timed_out": True, "extensions": extensions,
                "final_reason": (
                    f"soft_deadline:{elapsed:.0f}s"
                    f":quiet={now - last_activity:.0f}s"),
                "elapsed": elapsed, "last_output_offset": last_sizes,
            }

        sleep_until = min(
            now + poll_interval, effective_soft, hard_deadline)
        sleep_dur = max(0, sleep_until - time.monotonic())
        if sleep_dur > 0:
            try:
                proc.wait(timeout=sleep_dur)
                final_elapsed = time.monotonic() - start
                return {
                    "timed_out": False, "extensions": extensions,
                    "final_reason": f"exited:{proc.returncode}",
                    "elapsed": final_elapsed,
                    "last_output_offset": last_sizes,
                }
            except subprocess.TimeoutExpired:
                pass


# ---------------------------------------------------------------------------
# TUI worker invocation
# ---------------------------------------------------------------------------

def build_tui_argv(agent: str, task_prompt: str,
                   model: str | None = None) -> list[str]:
    argv = ["legacyleap-tui", "run", "--agent", agent]
    if model:
        argv.extend(["-m", model])
    argv.append(task_prompt)
    return argv


def invoke_worker(
    run_dir: Path,
    task_id: str,
    agent: str,
    task: dict,
    workspace: Path,
    model: str | None = None,
    logger: logging.Logger | None = None,
    state: dict | None = None,
) -> dict:
    """Invoke a TUI worker agent and collect results."""
    logger = logger or logging.getLogger("modernize")

    tasks_dir = run_dir / "tasks"
    prompts_dir = run_dir / "prompts"
    results_dir = run_dir / "results"
    logs_dir = run_dir / "logs"

    result_file_path = task.get("result_path")
    if result_file_path:
        rp = Path(result_file_path).resolve()
        if not _is_within(rp, run_dir.resolve()):
            raise ValueError(f"Result path escapes run directory: {result_file_path}")
        if Path(result_file_path).exists():
            Path(result_file_path).unlink()

    task_file = tasks_dir / f"{task_id}.json"
    if task_file.exists():
        raise ValueError(f"Task {task_id} already has artifacts; use a new task ID")

    atomic_write_json(task_file, task)

    prompt = f"Read the task file at {task_file} and perform only that task."
    prompt_file = prompts_dir / f"{task_id}.txt"
    prompt_file.write_text(prompt + "\n")

    argv = build_tui_argv(agent, prompt, model)

    stdout_log = logs_dir / f"{task_id}.stdout.log"
    stderr_log = logs_dir / f"{task_id}.stderr.log"

    attempt = task.get("attempt", 1)
    log_event(logger, f"Starting worker: {agent}", event="worker.start",
              task_id=task_id, agent=agent, stage=task.get("mode", "unknown"),
              run_id=task.get("run_id", ""), attempt=attempt)

    start_mono = time.monotonic()
    start_time = datetime.now(timezone.utc)

    result: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "run_id": task.get("run_id", ""),
        "task_id": task_id,
        "agent": agent,
        "status": "failed",
        "started_at": start_time.isoformat(),
        "duration_ms": 0,
        "exit_code": None,
        "changed_files": [],
        "findings": [],
        "error": None,
    }

    proc = None
    timed_out = False
    protected_snapshot: dict[str, str] = {}
    try:
        with open(stdout_log, "w") as out_f, open(stderr_log, "w") as err_f:
            protected_snapshot = _snapshot_protected_files(run_dir, logger)

            proc = subprocess.Popen(
                argv, cwd=str(workspace), stdout=out_f, stderr=err_f,
                shell=False, start_new_session=True,
            )
            log_event(logger, f"Worker PID {proc.pid}", event="worker.pid",
                      task_id=task_id, pid=proc.pid,
                      run_id=task.get("run_id", ""),
                      stage=task.get("mode", "unknown"), attempt=attempt)

            if state is not None:
                state["active_process"] = {
                    "pid": proc.pid, "kind": "worker", "identity": task_id}
                save_state(run_dir, state)
                # Derive expected state.json hash from the serialization the
                # controller just wrote, not from a later disk read that a
                # racing child could have already overwritten.
                protected_snapshot["hashes"]["state.json"] = _hash_state_serialization(state)
            # Derive expected events.jsonl hash from snapshot bytes plus
            # controller-appended bytes, not a disk re-read.
            _finalize_events_hash(protected_snapshot, logger)
            soft_timeout = task.get("timeout", 600)
            hard_timeout = task.get("hard_timeout", soft_timeout * 2)
            tp = task.get("timeout_policy", {})
            monitor_result = _wait_with_activity_monitor(
                proc, soft_timeout, hard_timeout,
                [stdout_log, stderr_log], logger,
                poll_interval=tp.get("poll_interval", 5.0),
                quiet_grace=tp.get("quiet_grace", 30.0),
                startup_grace=tp.get("startup_grace", 60.0),
                label=f"worker:{task_id}",
            )
            timed_out = monitor_result["timed_out"]
            if timed_out:
                grace = task.get("termination_grace", 10)
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except (OSError, ProcessLookupError):
                    pass
                try:
                    proc.wait(timeout=grace)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except (OSError, ProcessLookupError):
                        pass
                    proc.wait()
                result["error"] = (
                    f"Timed out: {monitor_result['final_reason']}")
                result["exit_code"] = proc.returncode
                result["_timeout_extensions"] = monitor_result["extensions"]
                log_event(logger, f"Worker timed out: {task_id}",
                          event="worker.timeout", task_id=task_id,
                          run_id=task.get("run_id", ""),
                          stage=task.get("mode", "unknown"), attempt=attempt,
                          timeout_reason=monitor_result["final_reason"],
                          extensions=len(monitor_result["extensions"]))
                _finalize_events_hash(protected_snapshot, logger)
            elif monitor_result["extensions"]:
                result["_timeout_extensions"] = monitor_result["extensions"]

        elapsed_ms = int((time.monotonic() - start_mono) * 1000)
        result["duration_ms"] = elapsed_ms
        result["exit_code"] = proc.returncode
        result["finished_at"] = datetime.now(timezone.utc).isoformat()

        _finalize_events_hash(protected_snapshot, logger)

        worker_allowed: set[str] = set()
        if result_file_path:
            try:
                worker_allowed.add(
                    str(Path(result_file_path).resolve().relative_to(
                        run_dir.resolve())))
            except ValueError:
                pass
        if not _check_protected_files(
                run_dir, protected_snapshot, logger,
                allowed_new=worker_allowed):
            result["status"] = "failed"
            result["error"] = "Worker modified protected controller files"
            result["_tampered"] = True
        elif timed_out:
            result["status"] = "failed"
            result["error"] = result.get("error") or f"Timed out after {timeout}s"
        elif proc.returncode != 0:
            result["status"] = "failed"
            result["error"] = f"Exit code {proc.returncode}"
        elif result_file_path and Path(result_file_path).exists():
            try:
                with open(result_file_path) as f:
                    worker_result = json.load(f)
                valid, error_msg = _validate_worker_result(
                    worker_result, task, run_dir, workspace)
                if valid:
                    if worker_result.get("status") in ("blocked", "failed"):
                        result["status"] = worker_result["status"]
                        result["error"] = (
                            f"Worker reported: {worker_result['status']}")
                    else:
                        result["status"] = "completed"
                    result["worker_result"] = worker_result
                else:
                    result["status"] = "failed"
                    result["error"] = error_msg
            except (json.JSONDecodeError, OSError) as e:
                result["error"] = f"Invalid result file: {e}"
                result["status"] = "failed"
        else:
            result["status"] = "failed"
            result["error"] = "Worker exited 0 but produced no result file"

    except FileNotFoundError:
        result["error"] = "legacyleap-tui not found on PATH"
        result["status"] = "failed"
    except KeyboardInterrupt:
        if proc is not None and proc.returncode is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except (OSError, ProcessLookupError):
                try:
                    proc.terminate()
                except OSError:
                    pass
        raise
    except OSError as e:
        result["error"] = str(e)
        result["status"] = "failed"

    if state is not None:
        state["active_process"] = None

    secrets = _collect_secrets()
    _redact_file(stdout_log, secrets)
    _redact_file(stderr_log, secrets)

    result_save_path = results_dir / f"{task_id}.json"
    atomic_write_json(result_save_path, result)

    for art_path, producer in [
        (f"tasks/{task_id}.json", "controller"),
        (f"results/{task_id}.json", "controller"),
        (f"logs/{task_id}.stdout.log", agent),
        (f"logs/{task_id}.stderr.log", agent),
    ]:
        full = run_dir / art_path
        if full.exists():
            try:
                d = sha256_file(full)
            except OSError:
                d = "unavailable"
            update_artifact_index(run_dir, art_path, producer, d)

    log_event(logger, f"Worker finished: {task_id} -> {result['status']}",
              event="worker.finish", task_id=task_id, status=result["status"],
              exit_code=result["exit_code"], duration_ms=result["duration_ms"],
              run_id=task.get("run_id", ""),
              stage=task.get("mode", "unknown"), attempt=attempt)

    return result

# ---------------------------------------------------------------------------
# Native command execution
# ---------------------------------------------------------------------------

def run_native_command(
    run_dir: Path,
    command_id: str,
    argv: list[str],
    cwd: str,
    timeout: int = 300,
    logger: logging.Logger | None = None,
) -> dict:
    """Execute a native build/test/startup command and capture output."""
    logger = logger or logging.getLogger("modernize")
    logs_dir = run_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    stdout_log = logs_dir / f"{command_id}.stdout.log"
    stderr_log = logs_dir / f"{command_id}.stderr.log"

    start_time = datetime.now(timezone.utc)
    result: dict[str, Any] = {
        "command_id": command_id,
        "argv": argv,
        "cwd": cwd,
        "receipt_type": "command",
        "status": "failed",
        "exit_code": None,
        "duration_ms": 0,
        "started_at": start_time.isoformat(),
        "finished_at": None,
        "stdout_log": str(stdout_log),
        "stderr_log": str(stderr_log),
    }

    if not argv:
        result["error"] = "Empty command"
        evidence_path = run_dir / "evidence" / f"{command_id}.json"
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(evidence_path, result)
        return result

    log_event(logger, f"Running command: {' '.join(argv)}", event="command.start",
              command_id=command_id, argv=argv, cwd=cwd)

    start_mono = time.monotonic()
    timed_out = False
    proc = None

    cwd_path = Path(cwd)
    if not cwd_path.is_dir():
        result["error"] = f"Working directory does not exist: {cwd}"
        evidence_path = run_dir / "evidence" / f"{command_id}.json"
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(evidence_path, result)
        return result

    try:
        with open(stdout_log, "w") as out_f, open(stderr_log, "w") as err_f:
            proc = subprocess.Popen(
                argv, cwd=cwd, stdout=out_f, stderr=err_f,
                shell=False, start_new_session=True,
            )
            hard_timeout = int(timeout * 2)
            monitor_result = _wait_with_activity_monitor(
                proc, float(timeout), float(hard_timeout),
                [stdout_log, stderr_log], logger,
                poll_interval=5.0, quiet_grace=15.0, startup_grace=30.0,
                label=f"cmd:{command_id}",
            )
            timed_out = monitor_result["timed_out"]
            if timed_out:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except (OSError, ProcessLookupError):
                    pass
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except (OSError, ProcessLookupError):
                        pass
                    proc.wait()
                result["error"] = (
                    f"Timed out: {monitor_result['final_reason']}")
            if monitor_result.get("extensions"):
                result["_timeout_extensions"] = monitor_result["extensions"]

        result["exit_code"] = proc.returncode
        result["duration_ms"] = int((time.monotonic() - start_mono) * 1000)
        if timed_out:
            result["status"] = "failed"
        else:
            result["status"] = "passed" if proc.returncode == 0 else "failed"
            if proc.returncode != 0:
                result["error"] = f"Process exited with code {proc.returncode}"

    except FileNotFoundError:
        result["error"] = f"Command not found: {argv[0]}"
    except KeyboardInterrupt:
        if proc is not None and proc.returncode is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except (OSError, ProcessLookupError):
                try:
                    proc.terminate()
                except OSError:
                    pass
        raise
    except OSError as e:
        result["error"] = str(e)

    result["finished_at"] = datetime.now(timezone.utc).isoformat()

    log_event(logger, f"Command finished: {command_id} -> {result['status']}",
              event="command.finish", command_id=command_id,
              status=result["status"], exit_code=result.get("exit_code"),
              duration_ms=result["duration_ms"])

    evidence_path = run_dir / "evidence" / f"{command_id}.json"
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(evidence_path, result)
    return result


# ---------------------------------------------------------------------------
# Managed service lifecycle
# ---------------------------------------------------------------------------

def _wait_for_service_readiness(
    proc: subprocess.Popen, readiness: dict, timeout: float,
) -> tuple[bool, str]:
    """Wait for a managed service to become ready.

    Returns (ready, reason) where reason classifies the outcome.
    Supports file, port and HTTP readiness checks. When no readiness
    is configured, reports a configuration gap rather than accepting
    PID liveness as readiness.
    """
    deadline = time.monotonic() + timeout
    attempts = 0
    last_error = ""
    probe_timeout = min(5.0, timeout / 2)

    while time.monotonic() < deadline:
        attempts += 1
        if proc.poll() is not None:
            return False, f"process_exited:{proc.returncode}"

        if readiness.get("file"):
            if Path(readiness["file"]).exists():
                return True, f"file_present:{readiness['file']}:attempts={attempts}"
        elif readiness.get("port"):
            import socket
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                    sock.settimeout(min(0.5, max(0.1, deadline - time.monotonic())))
                    sock.connect((readiness.get("host", "localhost"),
                                  readiness["port"]))
                    return True, f"port_open:{readiness['port']}:attempts={attempts}"
            except ConnectionRefusedError:
                last_error = "connection_refused"
            except OSError as e:
                last_error = str(e)
        elif readiness.get("http"):
            http_cfg = readiness["http"]
            url = http_cfg["url"]
            expect_status = http_cfg.get("expect_status", 200)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            per_probe = min(probe_timeout, remaining)
            try:
                import urllib.request
                req = urllib.request.Request(url, method="GET")
                with urllib.request.urlopen(req, timeout=per_probe) as resp:
                    if resp.status == expect_status:
                        return True, f"http_ready:{url}:status={resp.status}:attempts={attempts}"
                    last_error = f"unexpected_status:{resp.status}"
            except urllib.error.URLError as e:
                reason_str = str(e.reason) if hasattr(e, "reason") else str(e)
                if "Connection refused" in reason_str or "Errno 111" in reason_str:
                    last_error = "connection_refused"
                else:
                    last_error = reason_str
            except (OSError, Exception) as e:
                last_error = str(e)
        else:
            return False, f"no_readiness_configured:attempts={attempts}"

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.5, remaining))

    return False, f"timeout:{timeout}s:last_error={last_error}:attempts={attempts}"


def _launch_managed_service(
    run_dir: Path, cmd_id: str, cmd_spec: dict, logger: logging.Logger,
    state: dict | None = None,
) -> tuple[dict, subprocess.Popen | None, list]:
    logs_dir = run_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    stdout_log = logs_dir / f"{cmd_id}.stdout.log"
    stderr_log = logs_dir / f"{cmd_id}.stderr.log"

    argv = cmd_spec["argv"]
    cwd = cmd_spec["cwd"]
    timeout = cmd_spec.get("timeout", 120)
    readiness = cmd_spec.get("readiness", {})

    svc_start_time = datetime.now(timezone.utc)
    result: dict[str, Any] = {
        "command_id": cmd_id, "argv": argv, "cwd": cwd,
        "receipt_type": "managed_service",
        "status": "failed", "exit_code": None, "duration_ms": 0,
        "started_at": svc_start_time.isoformat(),
        "finished_at": None,
        "stdout_log": str(stdout_log), "stderr_log": str(stderr_log),
    }

    log_event(logger, f"Launching managed service: {' '.join(argv)}",
              event="service.start", command_id=cmd_id, argv=argv, cwd=cwd)

    start_mono = time.monotonic()
    out_f = err_f = None
    proc = None

    try:
        out_f = open(stdout_log, "w")
        err_f = open(stderr_log, "w")
        proc = subprocess.Popen(
            argv, cwd=cwd, stdout=out_f, stderr=err_f,
            shell=False, start_new_session=True,
        )
    except (FileNotFoundError, OSError) as e:
        result["error"] = str(e)
        if out_f and not out_f.closed:
            out_f.close()
        if err_f and not err_f.closed:
            err_f.close()
        evidence_path = run_dir / "evidence" / f"{cmd_id}.json"
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(evidence_path, result)
        return result, None, []

    transferred = False
    try:
        if state is not None:
            state["active_process"] = {
                "pid": proc.pid, "type": "managed_service",
                "command_id": cmd_id, "start_time": time.time(),
            }
            save_state(run_dir, state)

        ready, readiness_reason = _wait_for_service_readiness(proc, readiness, timeout)
        result["duration_ms"] = int((time.monotonic() - start_mono) * 1000)
        result["readiness_classification"] = readiness_reason

        if not ready:
            if proc.poll() is not None:
                result["error"] = f"Service exited with code {proc.returncode}"
                result["exit_code"] = proc.returncode
            elif "no_readiness_configured" in readiness_reason:
                result["error"] = (
                    f"No readiness check configured for service "
                    f"(elapsed {result['duration_ms']}ms)")
            else:
                result["error"] = f"Service readiness timeout after {timeout}s"
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except (OSError, ProcessLookupError):
                    pass
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except (OSError, ProcessLookupError):
                        pass
                    proc.wait()
            out_f.close()
            err_f.close()
            if state is not None:
                state.pop("active_process", None)
                try:
                    save_state(run_dir, state)
                except OSError:
                    pass
            evidence_path = run_dir / "evidence" / f"{cmd_id}.json"
            evidence_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(evidence_path, result)
            log_event(logger, f"Service startup failed: {result.get('error')}",
                      event="service.failed", command_id=cmd_id)
            return result, None, []

        result["status"] = "passed"
        log_event(logger, f"Service ready: {cmd_id}",
                  event="service.ready", command_id=cmd_id,
                  duration_ms=result["duration_ms"])

        evidence_path = run_dir / "evidence" / f"{cmd_id}.json"
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(evidence_path, result)

        transferred = True
        return result, proc, [out_f, err_f]

    except BaseException:
        result["duration_ms"] = int((time.monotonic() - start_mono) * 1000)
        if not result.get("error"):
            result["error"] = "Exception during service launch"
        raise
    finally:
        if not transferred:
            _cleanup_managed_service(proc, [out_f, err_f], logger)
            if state is not None:
                state.pop("active_process", None)
                try:
                    save_state(run_dir, state)
                except OSError:
                    pass
            try:
                evidence_path = run_dir / "evidence" / f"{cmd_id}.json"
                evidence_path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_json(evidence_path, result)
            except OSError:
                pass


def _cleanup_managed_service(
    proc: subprocess.Popen, files: list, logger: logging.Logger,
    state: dict | None = None, run_dir: Path | None = None,
) -> None:
    if proc.poll() is None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (OSError, ProcessLookupError):
            try:
                proc.terminate()
            except OSError:
                pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (OSError, ProcessLookupError):
                try:
                    proc.kill()
                except OSError:
                    pass
            proc.wait()
    for f in files:
        try:
            if not f.closed:
                f.close()
        except OSError:
            pass
    if state is not None:
        state.pop("active_process", None)
        if run_dir is not None:
            save_state(run_dir, state)


def run_local_verification(
    run_dir: Path, state: dict, plan: dict, logger: logging.Logger,
    *,
    launch_argv: list[str],
    launch_cwd: str,
    readiness: dict,
    health_checks: list[dict],
    startup_timeout: float = 120,
) -> dict:
    """Bounded local verification: build evidence of startup readiness and
    health without another approval. Preserves original failed receipts."""
    logs_dir = run_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    evidence_dir = run_dir / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(evidence_dir.glob("local-validation-*.json"))
    max_existing = 0
    for ef in existing:
        try:
            num = int(ef.stem.split("-")[-1])
            if num > max_existing:
                max_existing = num
        except (ValueError, IndexError):
            pass
    counter = max(state.get("_local_verification_counter", 0), max_existing) + 1
    state["_local_verification_counter"] = counter
    save_state(run_dir, state)
    cmd_id = f"local-validation-{counter:03d}"

    stdout_log = logs_dir / f"{cmd_id}.stdout.log"
    stderr_log = logs_dir / f"{cmd_id}.stderr.log"
    start_time = datetime.now(timezone.utc)

    result: dict[str, Any] = {
        "type": "local_verification",
        "command_id": cmd_id,
        "launch_argv": launch_argv,
        "launch_cwd": launch_cwd,
        "readiness_config": readiness,
        "startup_timeout": startup_timeout,
        "started_at": start_time.isoformat(),
        "status": "failed",
        "candidate_sha256": state.get("candidate_sha256"),
    }

    log_event(logger, f"Local verification: {' '.join(launch_argv)}",
              event="local_verification.start", command_id=cmd_id)

    out_f = err_f = None
    proc = None
    start_mono = time.monotonic()

    try:
        out_f = open(stdout_log, "w")
        err_f = open(stderr_log, "w")
        proc = subprocess.Popen(
            launch_argv, cwd=launch_cwd,
            stdout=out_f, stderr=err_f,
            shell=False, start_new_session=True,
        )
        result["pid"] = proc.pid
    except (FileNotFoundError, OSError) as e:
        result["status"] = "environment_blocker"
        result["error"] = str(e)
        result["finished_at"] = datetime.now(timezone.utc).isoformat()
        result["duration_ms"] = int((time.monotonic() - start_mono) * 1000)
        if out_f and not out_f.closed:
            out_f.close()
        if err_f and not err_f.closed:
            err_f.close()
        evidence_path = run_dir / "evidence" / f"{cmd_id}.json"
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(evidence_path, result)
        log_event(logger, f"Local verification blocker: {e}",
                  event="local_verification.blocker", command_id=cmd_id)
        return result

    try:
        ready, readiness_reason = _wait_for_service_readiness(
            proc, readiness, startup_timeout)
        result["readiness"] = {
            "ready": ready,
            "reason": readiness_reason,
            "elapsed_ms": int((time.monotonic() - start_mono) * 1000),
        }

        if not ready:
            result["error"] = f"Readiness failed: {readiness_reason}"
            result["finished_at"] = datetime.now(timezone.utc).isoformat()
            result["duration_ms"] = int((time.monotonic() - start_mono) * 1000)
            return result

        check_results = []
        owner_alive = True
        for check in health_checks:
            if proc.poll() is not None:
                owner_alive = False
                result["owner_exit_code"] = proc.returncode
                break
            check_start = time.monotonic()
            check_result: dict[str, Any] = {"name": check.get("name", "unnamed")}
            try:
                cr = subprocess.run(
                    check["argv"],
                    cwd=launch_cwd,
                    timeout=check.get("timeout", 30),
                    capture_output=True, text=True,
                )
                check_result["exit_code"] = cr.returncode
                check_result["stdout"] = cr.stdout[:2000] if cr.stdout else ""
                check_result["stderr"] = cr.stderr[:500] if cr.stderr else ""
                check_result["status"] = "passed" if cr.returncode == 0 else "failed"
            except subprocess.TimeoutExpired:
                check_result["status"] = "timeout"
                check_result["error"] = f"Check timed out after {check.get('timeout', 30)}s"
            except (OSError, Exception) as e:
                check_result["status"] = "error"
                check_result["error"] = str(e)
            check_result["duration_ms"] = int((time.monotonic() - check_start) * 1000)
            check_results.append(check_result)

        if owner_alive and proc.poll() is not None:
            owner_alive = False
            result["owner_exit_code"] = proc.returncode

        result["health_checks"] = check_results
        all_passed = all(c.get("status") == "passed" for c in check_results)
        if not owner_alive:
            result["status"] = "owner_exited"
            result["error"] = (
                f"Owned process exited with code {proc.returncode} "
                f"during health checks")
        elif ready and all_passed and check_results:
            result["status"] = "completed"
        elif ready and not health_checks:
            result["status"] = "completed"
        else:
            result["status"] = "partial"

    finally:
        result["finished_at"] = datetime.now(timezone.utc).isoformat()
        result["duration_ms"] = int((time.monotonic() - start_mono) * 1000)
        if proc is not None:
            _cleanup_managed_service(proc, [f for f in [out_f, err_f] if f], logger)
        else:
            for f in [out_f, err_f]:
                if f and not f.closed:
                    f.close()
        result["stdout_log"] = str(stdout_log)
        result["stderr_log"] = str(stderr_log)
        evidence_path = run_dir / "evidence" / f"{cmd_id}.json"
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(evidence_path, result)
        log_event(logger, f"Local verification {result['status']}",
                  event="local_verification.done", command_id=cmd_id,
                  status=result["status"])

    return result


def _preserve_test_reports(
    run_dir: Path, cmd_id: str, report_path: str,
) -> None:
    rp = Path(report_path)
    evidence_dir = run_dir / "evidence" / f"{cmd_id}-reports"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    if rp.is_file():
        (evidence_dir / rp.name).write_bytes(rp.read_bytes())
    elif rp.is_dir():
        for xml_file in sorted(rp.glob("*.xml")):
            (evidence_dir / xml_file.name).write_bytes(xml_file.read_bytes())


def _build_continuation_context(
    run_dir: Path, state: dict, plan: dict, mode: str,
) -> dict:
    """Build concise context for a worker that may lack conversation history."""
    ctx: dict[str, Any] = {}
    ctx["candidate_sha256"] = state.get("candidate_sha256")
    ctx["capabilities"] = plan.get("capabilities", [])
    ctx["critical_capabilities"] = plan.get("critical_capabilities", [])
    infrastructure_report = run_dir / "infrastructure.json"
    if infrastructure_report.is_file():
        # Pass a reference, not secret-bearing service configuration. Readiness
        # is diagnostic context and never substitutes for validation receipts.
        ctx["infrastructure_report_path"] = str(infrastructure_report)

    for step_name in MANDATORY_STEPS:
        step_data = state["steps"].get(step_name, {})
        if step_data.get("status") in ("failed",) and step_data.get("error"):
            ctx.setdefault("failed_stages", []).append({
                "stage": step_name,
                "error": step_data["error"],
                "command_id": step_data.get("command_id"),
                "evidence": step_data.get("evidence", []),
            })

    prior_attempts: list[dict] = []
    results_dir = run_dir / "results"
    if results_dir.is_dir():
        json_files = sorted(
            f for f in results_dir.iterdir() if f.suffix == ".json")
        for i, result_file in enumerate(json_files):
            try:
                data = json.loads(result_file.read_text())
                if not isinstance(data, dict):
                    continue
                entry: dict[str, Any] = {
                    "task_id": data.get("task_id", result_file.stem),
                    "status": data.get("status"),
                    "result_path": str(result_file.relative_to(run_dir)),
                }
                is_recent = (i >= len(json_files) - 5)
                if data.get("error"):
                    entry["error"] = data["error"]
                if is_recent:
                    if data.get("changed_files"):
                        entry["changed_files"] = data["changed_files"][:20]
                    if data.get("summary"):
                        s = data["summary"]
                        entry["summary"] = (
                            s[:200] + ("..." if len(s) > 200 else ""))
                prior_attempts.append(entry)
            except (json.JSONDecodeError, OSError):
                continue
    if prior_attempts:
        ctx["prior_attempts"] = prior_attempts

    for step_data in state["steps"].values():
        for ev in step_data.get("evidence", []):
            ev_p = run_dir / ev
            if ev_p.exists() and ev_p.suffix == ".json":
                try:
                    receipt = json.loads(ev_p.read_text())
                    if isinstance(receipt, dict) and receipt.get("status") == "failed":
                        entry = {
                            "receipt_path": ev,
                            "error": receipt.get("error"),
                            "argv": receipt.get("argv"),
                            "cwd": receipt.get("cwd"),
                            "exit_code": receipt.get("exit_code"),
                            "report_path": receipt.get("report_path"),
                        }
                        if receipt.get("stderr_log"):
                            entry["stderr_log"] = receipt["stderr_log"]
                        ctx.setdefault("failed_receipts", []).append(entry)
                except (json.JSONDecodeError, OSError):
                    pass

    if state.get("open_findings"):
        ctx["open_findings"] = state["open_findings"]

    return ctx


# ---------------------------------------------------------------------------
# Stage execution
# ---------------------------------------------------------------------------

def run_modernization_stage(
    run_dir: Path, state: dict, plan: dict, logger: logging.Logger,
    mode: str = "modernize",
) -> dict:
    task_id = f"{mode}-{state.get('_task_counter', 1):03d}"
    state["_task_counter"] = state.get("_task_counter", 1) + 1
    attempt = state["steps"].get(mode, {}).get("attempt", 0) + 1

    result_path = str(run_dir / "results" / f"{task_id}.worker.json")

    task = {
        "schema_version": SCHEMA_VERSION,
        "run_id": state["run_id"],
        "task_id": task_id,
        "mode": mode,
        "approved_plan_sha256": state["approved_plan_sha256"],
        "approved_plan_path": str(run_dir / "plan.json"),
        "agent": plan["agents"]["modernizer"],
        "recommendations_path": plan["recommendations_path"],
        "dependency_map_path": plan["dependency_map_path"],
        "legacy_root": plan["legacy_root"],
        "output_root": plan["output_root"],
        "output_version": plan["output_version"],
        "result_path": result_path,
        "timeout": plan.get("timeout_policy", {}).get(
            "worker_soft", DEFAULT_TIMEOUT_POLICY["worker_soft"]),
        "hard_timeout": plan.get("timeout_policy", {}).get(
            "worker_hard", DEFAULT_TIMEOUT_POLICY["worker_hard"]),
        "timeout_policy": plan.get("timeout_policy", {}),
        "attempt": attempt,
    }

    continuation = _build_continuation_context(run_dir, state, plan, mode)
    task["continuation_context"] = continuation
    task["capabilities"] = plan.get("capabilities", [])
    task["candidate_sha256"] = state.get("candidate_sha256")

    if mode == "repair" and state.get("open_findings"):
        task["findings"] = state["open_findings"]
        task["repair_instructions"] = (
            "Fix only the listed findings in the current candidate code. "
            "Do not regenerate the entire codebase. Preserve prior fixes."
        )

    result = invoke_worker(
        run_dir, task_id, plan["agents"]["modernizer"],
        task, Path(plan["workspace"]), plan["model_policy"].get("override"),
        logger, state=state,
    )

    state["steps"][mode] = {
        "status": result["status"],
        "attempt": attempt,
        "task_id": task_id,
        "evidence": [f"results/{task_id}.json", f"logs/{task_id}.stdout.log"],
    }

    return result


def run_test_creation_stage(
    run_dir: Path, state: dict, plan: dict, logger: logging.Logger,
    findings: list[dict] | None = None,
) -> dict:
    task_id = f"test_create-{state.get('_task_counter', 1):03d}"
    state["_task_counter"] = state.get("_task_counter", 1) + 1
    attempt = state["steps"].get("test_create", {}).get("attempt", 0) + 1

    result_path = str(run_dir / "results" / f"{task_id}.worker.json")

    task = {
        "schema_version": SCHEMA_VERSION,
        "run_id": state["run_id"],
        "task_id": task_id,
        "mode": "test_create",
        "approved_plan_sha256": state["approved_plan_sha256"],
        "agent": plan["agents"]["behavior_tests"],
        "legacy_root": plan["legacy_root"],
        "output_root": plan["output_root"],
        "capabilities": plan.get("capabilities", []),
        "result_path": result_path,
        "timeout": plan.get("timeout_policy", {}).get(
            "test_create_soft", DEFAULT_TIMEOUT_POLICY["test_create_soft"]),
        "hard_timeout": plan.get("timeout_policy", {}).get(
            "test_create_hard", DEFAULT_TIMEOUT_POLICY["test_create_hard"]),
        "timeout_policy": plan.get("timeout_policy", {}),
        "attempt": attempt,
        "findings": findings or [],
    }

    continuation = _build_continuation_context(run_dir, state, plan, "test_create")
    task["continuation_context"] = continuation
    task["candidate_sha256"] = state.get("candidate_sha256")

    result = invoke_worker(
        run_dir, task_id, plan["agents"]["behavior_tests"],
        task, Path(plan["workspace"]), plan["model_policy"].get("override"),
        logger, state=state,
    )

    state["steps"]["test_create"] = {
        "status": result["status"],
        "attempt": attempt,
        "task_id": task_id,
        "evidence": [f"results/{task_id}.json"],
    }
    return result


def _validate_test_report(report_path: str) -> tuple[bool, str]:
    path = Path(report_path)
    if not path.exists():
        return False, "Test report not found"

    xml_files: list[Path] = []
    if path.is_dir():
        xml_files = sorted(path.glob("*.xml"))
        if not xml_files:
            return False, "Report directory contains no XML files"
    else:
        xml_files = [path]

    total_tests = 0
    total_failures = 0
    total_errors = 0
    total_skipped = 0

    for xml_file in xml_files:
        try:
            text = xml_file.read_text()
        except OSError:
            return False, f"Cannot read report: {xml_file.name}"
        if not text.strip():
            return False, f"Empty report: {xml_file.name}"
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            return False, f"Malformed XML in report: {xml_file.name}"
        suites: list[Any] = []
        if root.tag == "testsuites":
            suites = list(root.findall("testsuite"))
        elif root.tag == "testsuite":
            suites = [root]
        else:
            return False, f"Unsupported XML root '{root.tag}' in {xml_file.name}"
        for suite in suites:
            try:
                total_tests += int(suite.get("tests", "0"))
                total_failures += int(suite.get("failures", "0"))
                total_errors += int(suite.get("errors", "0"))
                total_skipped += int(suite.get("skipped", "0"))
            except (ValueError, TypeError):
                return False, f"Non-numeric test counts in {xml_file.name}"

    if total_tests == 0:
        return False, "Zero tests collected"
    if total_failures > 0:
        return False, f"{total_failures} test failures"
    if total_errors > 0:
        return False, f"{total_errors} test errors"
    if total_skipped >= total_tests:
        return False, "All tests were skipped"
    return True, "OK"


def _structural_precheck(
    output_root: Path, logger: logging.Logger,
) -> list[dict]:
    """Run lightweight structural checks on modernized output before build.

    Returns a list of warning/finding dicts.  These are advisory — the build
    step is the authoritative gate — but they give the repair loop actionable
    signal when the build itself produces only a cryptic error.
    """
    findings: list[dict] = []
    if not output_root.is_dir():
        return findings

    # --- Flyway migration vs JPA entity column-name alignment ---
    migration_dir = output_root / "src/main/resources/db/migration"
    if migration_dir.is_dir():
        entity_dir = output_root / "src/main/java"
        if entity_dir.is_dir():
            sql_columns: dict[str, set[str]] = {}
            for sql_file in sorted(migration_dir.glob("V*__*.sql")):
                try:
                    text = sql_file.read_text()
                    for line in text.splitlines():
                        line_up = line.strip().upper()
                        if line_up.startswith("CREATE TABLE"):
                            parts = line.strip().split()
                            tname = parts[2].strip("(").strip("`").strip('"').lower() if len(parts) > 2 else ""
                            if tname:
                                sql_columns[tname] = set()
                        elif sql_columns:
                            last_table = list(sql_columns.keys())[-1]
                            stripped = line.strip()
                            if stripped and not stripped.upper().startswith(("CREATE", "PRIMARY", "UNIQUE", "INDEX", "CONSTRAINT", ")", "FOREIGN", "--", "/*")):
                                col_name = stripped.split()[0].strip("`").strip('"').lower()
                                if col_name and col_name not in ("if", "not", "exists"):
                                    sql_columns[last_table].add(col_name)
                except Exception:
                    pass

            if sql_columns:
                entity_fields: dict[str, set[str]] = {}
                for java_file in entity_dir.rglob("*.java"):
                    try:
                        text = java_file.read_text()
                        if "@Entity" not in text and "@Table" not in text:
                            continue
                        import re
                        table_match = re.search(r'@Table\s*\(\s*name\s*=\s*["\'](\w+)', text)
                        tname = table_match.group(1).lower() if table_match else java_file.stem.lower()
                        tname = re.sub(r'(?<!^)(?=[A-Z])', '_', tname).lower()
                        fields: set[str] = set()
                        for col_match in re.finditer(r'@Column\s*\(\s*name\s*=\s*["\'](\w+)', text):
                            fields.add(col_match.group(1).lower())
                        entity_fields[tname] = fields
                    except Exception:
                        pass

                for tname, ecols in entity_fields.items():
                    scols = sql_columns.get(tname, set())
                    if scols and ecols:
                        missing_in_sql = ecols - scols
                        if missing_in_sql:
                            findings.append({
                                "category": "flyway_entity_mismatch",
                                "severity": "error",
                                "message": f"Table '{tname}': entity @Column names {missing_in_sql} not found in migration SQL columns {scols}",
                            })

    # --- System.getProperty("spring.profiles.active") usage ---
    src_dir = output_root / "src/main/java"
    if src_dir.is_dir():
        for java_file in src_dir.rglob("*.java"):
            try:
                text = java_file.read_text()
                if 'System.getProperty("spring.profiles.active")' in text:
                    findings.append({
                        "category": "spring_profile_detection",
                        "severity": "warning",
                        "file": str(java_file.relative_to(output_root)),
                        "message": "Uses System.getProperty for Spring profile detection; misses env-var and CLI-activated profiles. Use Environment.getActiveProfiles().",
                    })
            except Exception:
                pass

    # --- WAR/JAR packaging consistency ---
    pom = output_root / "pom.xml"
    if pom.is_file():
        try:
            text = pom.read_text()
            is_war = "<packaging>war</packaging>" in text
            has_servlet_init = False
            if src_dir.is_dir():
                for java_file in src_dir.rglob("*.java"):
                    try:
                        if "SpringBootServletInitializer" in java_file.read_text():
                            has_servlet_init = True
                            break
                    except Exception:
                        pass
            if is_war and not has_servlet_init:
                findings.append({
                    "category": "packaging_consistency",
                    "severity": "warning",
                    "message": "WAR packaging declared but no SpringBootServletInitializer found",
                })
        except Exception:
            pass

    if findings:
        logger.info("Structural pre-check found %d issue(s)", len(findings))
        for f in findings:
            logger.info("  [%s] %s", f.get("severity", "info"), f.get("message", ""))

    return findings


def run_validation_stage(
    run_dir: Path, state: dict, plan: dict, logger: logging.Logger,
) -> dict:
    """Execute native build, test, startup and runtime commands."""
    results: dict[str, Any] = {}
    output_root = Path(plan["output_root"])

    commands = plan.get("commands", {})
    if not commands:
        return {"status": "failed", "error": "No validation commands configured"}

    if not output_root.exists():
        logger.warning(f"Output root does not exist: {output_root}")
        state["steps"]["build"] = {"status": "failed", "attempt": 1,
                                    "error": "output_root missing"}
        return {"status": "failed", "error": "output_root missing"}

    precheck_findings = _structural_precheck(output_root, logger)
    state["_structural_findings"] = precheck_findings
    precheck_path = run_dir / "evidence" / "structural-precheck.json"
    precheck_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(precheck_path, precheck_findings)

    service_proc: subprocess.Popen | None = None
    service_files: list = []

    workspace = Path(plan.get("workspace", ""))

    try:
        for cmd_name in ["build", "test", "startup", "runtime"]:
            cmd_spec = commands.get(cmd_name)
            if not cmd_spec:
                continue

            effective_cwd = cmd_spec["cwd"]
            cwd_p = Path(effective_cwd)
            if not cwd_p.is_absolute():
                effective_cwd = str(workspace / effective_cwd)

            report_path = cmd_spec.get("report_path") if cmd_name == "test" else None

            if cmd_name == "test" and not report_path:
                step_name = COMMAND_STEP_MAP.get(cmd_name, cmd_name)
                state["steps"][step_name] = {
                    "status": "failed",
                    "attempt": state["steps"].get(step_name, {}).get("attempt", 0) + 1,
                    "error": "Test command has no report_path configured",
                }
                return {"status": "failed", "failed_command": cmd_name,
                        "results": results}

            effective_report: Path | None = None
            if report_path:
                rp = Path(report_path)
                if rp.is_absolute():
                    effective_report = rp
                else:
                    effective_report = Path(effective_cwd) / rp
                if effective_report.is_file():
                    effective_report.unlink()
                elif effective_report.is_dir():
                    for xml_file in effective_report.glob("*.xml"):
                        xml_file.unlink()

            cmd_id = f"{cmd_name}-{state.get('_task_counter', 1):03d}"
            state["_task_counter"] = state.get("_task_counter", 1) + 1

            if cmd_name == "startup" and cmd_spec.get("service"):
                resolved_spec = dict(cmd_spec)
                resolved_spec["cwd"] = effective_cwd
                launch_result, proc, files = _launch_managed_service(
                    run_dir, cmd_id, resolved_spec, logger, state=state)
                service_proc = proc
                service_files = files
                results[cmd_name] = launch_result

                step_name = COMMAND_STEP_MAP.get(cmd_name, cmd_name)
                state["steps"][step_name] = {
                    "status": launch_result["status"],
                    "attempt": state["steps"].get(step_name, {}).get("attempt", 0) + 1,
                    "command_id": cmd_id,
                    "evidence": [f"evidence/{cmd_id}.json",
                                 f"logs/{cmd_id}.stdout.log",
                                 f"logs/{cmd_id}.stderr.log"],
                }
                if launch_result["status"] != "passed":
                    ret = {"status": "failed", "failed_command": cmd_name,
                           "error": launch_result.get("error", ""),
                           "results": results}
                    rc = launch_result.get("readiness_classification", "")
                    if "no_readiness_configured" in rc:
                        ret["category"] = "test_harness"
                    return ret
                continue

            if cmd_name == "runtime" and service_proc is not None:
                if service_proc.poll() is not None:
                    step_name = COMMAND_STEP_MAP.get(cmd_name, cmd_name)
                    state["steps"][step_name] = {
                        "status": "failed",
                        "attempt": state["steps"].get(step_name, {}).get("attempt", 0) + 1,
                        "error": "Service process died before runtime checks",
                    }
                    return {"status": "failed", "failed_command": cmd_name,
                            "results": results}

            cmd_result = run_native_command(
                run_dir, cmd_id, cmd_spec["argv"], effective_cwd,
                cmd_spec.get("timeout", 300), logger,
            )
            results[cmd_name] = cmd_result

            step_name = COMMAND_STEP_MAP.get(cmd_name, cmd_name)
            state["steps"][step_name] = {
                "status": cmd_result["status"],
                "attempt": state["steps"].get(step_name, {}).get("attempt", 0) + 1,
                "command_id": cmd_id,
                "evidence": [f"evidence/{cmd_id}.json",
                             f"logs/{cmd_id}.stdout.log",
                             f"logs/{cmd_id}.stderr.log"],
            }

            if cmd_name == "test" and effective_report is not None:
                report_target = str(effective_report)
                valid, reason = _validate_test_report(report_target)
                _preserve_test_reports(run_dir, cmd_id, report_target)
                if not valid:
                    cmd_result["validation"] = {"status": "failed", "reason": reason}
                    cmd_result["report_path"] = report_target
                    if cmd_result["status"] == "passed":
                        cmd_result["status"] = "failed"
                    cmd_result["error"] = reason
                    evidence_path = run_dir / "evidence" / f"{cmd_id}.json"
                    evidence_path.parent.mkdir(parents=True, exist_ok=True)
                    atomic_write_json(evidence_path, cmd_result)
                    state["steps"][step_name]["status"] = "failed"
                    state["steps"][step_name]["error"] = reason
                    is_harness = not (reason.endswith("test failures")
                                       or reason.endswith("test errors"))
                    ret: dict[str, Any] = {
                        "status": "failed", "failed_command": cmd_name,
                        "error": reason, "results": results}
                    if is_harness:
                        ret["category"] = "test_harness"
                    return ret

            if cmd_result["status"] != "passed":
                return {"status": "failed", "failed_command": cmd_name,
                        "results": results}

        if output_root.exists():
            state["candidate_sha256"] = sha256_tree(output_root)

        return {"status": "passed", "results": results}

    finally:
        if service_proc is not None:
            _cleanup_managed_service(service_proc, service_files, logger,
                                     state=state, run_dir=run_dir)


def run_parity_stage(
    run_dir: Path, state: dict, plan: dict, logger: logging.Logger,
) -> dict:
    task_id = f"parity-{state.get('_task_counter', 1):03d}"
    state["_task_counter"] = state.get("_task_counter", 1) + 1
    attempt = state["steps"].get("parity", {}).get("attempt", 0) + 1

    result_path = str(run_dir / "results" / f"{task_id}.worker.json")

    evidence_paths: list[str] = []
    for step_data in state.get("steps", {}).values():
        for ev in step_data.get("evidence", []):
            evidence_paths.append(ev)
    precheck_ev = run_dir / "evidence" / "structural-precheck.json"
    if precheck_ev.exists():
        evidence_paths.append("evidence/structural-precheck.json")

    task = {
        "schema_version": SCHEMA_VERSION,
        "run_id": state["run_id"],
        "task_id": task_id,
        "mode": "parity",
        "approved_plan_sha256": state["approved_plan_sha256"],
        "agent": plan["agents"]["parity"],
        "legacy_root": plan["legacy_root"],
        "output_root": plan["output_root"],
        "capabilities": plan.get("capabilities", []),
        "critical_capabilities": plan.get("critical_capabilities", []),
        "parity_threshold": plan["parity_threshold"],
        "result_path": result_path,
        "timeout": plan.get("timeout_policy", {}).get(
            "parity_soft", DEFAULT_TIMEOUT_POLICY["parity_soft"]),
        "hard_timeout": plan.get("timeout_policy", {}).get(
            "parity_hard", DEFAULT_TIMEOUT_POLICY["parity_hard"]),
        "timeout_policy": plan.get("timeout_policy", {}),
        "attempt": attempt,
        "evidence_paths": evidence_paths,
        "candidate_sha256": state.get("candidate_sha256"),
    }
    infrastructure_report = run_dir / "infrastructure.json"
    if infrastructure_report.is_file():
        task["infrastructure_report_path"] = str(infrastructure_report)

    result = invoke_worker(
        run_dir, task_id, plan["agents"]["parity"],
        task, Path(plan["workspace"]), plan["model_policy"].get("override"),
        logger, state=state,
    )

    state["steps"]["parity"] = {
        "status": result["status"],
        "attempt": attempt,
        "task_id": task_id,
        "evidence": [f"results/{task_id}.json"],
    }
    return result

# ---------------------------------------------------------------------------
# Shared evidence resolution
# ---------------------------------------------------------------------------


def _resolve_evidence_in_roots(
    ev_path: str, run_dir: Path, output_root: Path | None,
    workspace: Path | None = None,
    version_root: Path | None = None,
) -> Path | None:
    """Resolve an evidence path against allowed roots, with containment.

    Returns the resolved Path if the evidence exists within an allowed
    destination root (run_dir, output_root or version_root), or None.
    Workspace is used only for path normalisation: a workspace-relative
    path is accepted only when the resolved file falls inside an allowed
    root.  version_root is the selected-version directory (parent of
    output_root/modernized_code) for manifest/report artifacts.
    """
    p = Path(ev_path)
    allowed_roots = [run_dir]
    if output_root:
        allowed_roots.append(output_root)
    if version_root:
        allowed_roots.append(version_root)
    if p.is_absolute():
        resolved = p.resolve()
        if resolved.exists() and not resolved.is_symlink():
            for root in allowed_roots:
                if _is_within(resolved, root.resolve()):
                    return resolved
        elif resolved.exists() and resolved.is_symlink():
            real = resolved.resolve()
            for root in allowed_roots:
                if _is_within(real, root.resolve()):
                    return resolved
        return None
    for root in allowed_roots:
        candidate_p = root / ev_path
        if candidate_p.exists():
            resolved = candidate_p.resolve()
            for ar in allowed_roots:
                if _is_within(resolved, ar.resolve()):
                    return resolved
    if workspace:
        candidate = workspace / ev_path
        if candidate.exists():
            resolved = candidate.resolve()
            for root in allowed_roots:
                if _is_within(resolved, root.resolve()):
                    return resolved
    return None


# ---------------------------------------------------------------------------
# Parity validation
# ---------------------------------------------------------------------------

def _validate_parity_result(
    parity_data: dict, plan: dict, run_dir: Path,
    candidate_sha: str | None = None,
) -> tuple[str, str | None]:
    capabilities = plan.get("capabilities", [])
    critical_caps = set(plan.get("critical_capabilities", []))
    threshold = plan["parity_threshold"]

    if not capabilities:
        return "failed", "Empty capability inventory cannot prove parity"

    if parity_data.get("status") in ("blocked", "failed"):
        return "failed", f"Parity agent reported: {parity_data['status']}"

    assessments = parity_data.get("assessments", [])
    cap_ids = {c["id"] for c in capabilities}

    assessed_ids: set[str] = set()
    for a in assessments:
        cap_id = a.get("capability_id")
        if cap_id in assessed_ids:
            return "failed", f"Duplicate assessment for {cap_id}"
        assessed_ids.add(cap_id)

    if assessed_ids != cap_ids:
        extra = assessed_ids - cap_ids
        if extra:
            return "failed", f"Unapproved capability IDs in assessments: {extra}"
        missing = cap_ids - assessed_ids
        if missing:
            return "failed", f"Missing assessments for: {missing}"

    approved_assessments = [a for a in assessments if a.get("capability_id") in cap_ids]
    verified_count = sum(1 for a in approved_assessments if a.get("status") == "verified")
    computed_score = (verified_count / len(capabilities)) * 100
    if computed_score < threshold:
        return "failed", (
            f"Measured parity {computed_score:.1f}% below threshold {threshold}%"
            f" ({verified_count}/{len(capabilities)} verified)")

    if parity_data.get("critical_all_verified") is False:
        return "failed", "Agent reported critical capabilities not all verified"

    for a in assessments:
        cap_id = a.get("capability_id")
        if cap_id in critical_caps and a.get("status") != "verified":
            return "failed", (
                f"Critical capability {cap_id} not verified: {a.get('status')}")

    output_root = Path(plan.get("output_root", "")) if plan.get("output_root") else None
    workspace = Path(plan.get("workspace", "")) if plan.get("workspace") else None
    version_root = output_root.parent if output_root and plan.get("output_version") else None
    if candidate_sha is None and output_root and output_root.is_dir():
        try:
            candidate_sha = sha256_tree(output_root)
        except (OSError, ValueError):
            pass

    for a in assessments:
        if a.get("status") == "verified":
            evidence = a.get("evidence", [])
            if not evidence:
                return "failed", (
                    f"Verified capability {a.get('capability_id')} has no evidence")
            for ev in evidence:
                resolved = _resolve_evidence_in_roots(
                    ev, run_dir, output_root, workspace,
                    version_root=version_root)
                if resolved is None:
                    return "failed", f"Referenced evidence missing or outside allowed roots: {ev}"
                if resolved.suffix == ".json":
                    try:
                        receipt = json.loads(resolved.read_text())
                        if isinstance(receipt, dict):
                            if receipt.get("status") in ("failed", "error"):
                                return "failed", (
                                    f"Verified capability {a.get('capability_id')} "
                                    f"relies on explicitly failed evidence: {ev}")
                            if receipt.get("status") == "waived" or receipt.get("waived"):
                                return "failed", (
                                    f"Verified capability {a.get('capability_id')} "
                                    f"relies on explicitly waived evidence: {ev}")
                            if receipt.get("executed") is False:
                                return "failed", (
                                    f"Verified capability {a.get('capability_id')} "
                                    f"relies on unexecuted evidence: {ev}")
                            ev_sha = receipt.get("candidate_sha256")
                            if (ev_sha and candidate_sha
                                    and ev_sha != candidate_sha):
                                return "failed", (
                                    f"Verified capability {a.get('capability_id')} "
                                    f"relies on evidence from an older candidate revision: {ev}")
                    except (json.JSONDecodeError, OSError):
                        pass

    all_verified = all(a.get("status") == "verified" for a in assessments)
    has_findings = bool(parity_data.get("findings"))
    has_unknown = any(a.get("status") not in ("verified",) for a in assessments)

    if all_verified and not has_findings:
        return "success", None
    if has_unknown:
        return "success_with_limitations", "Some capabilities not fully verified"
    return "success_with_limitations", "Some capabilities not fully verified"

# ---------------------------------------------------------------------------
# Repair routing
# ---------------------------------------------------------------------------

def classify_findings(findings: list[dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {
        "build_dependency": [], "production_behavior": [], "startup_config": [],
        "test_harness": [], "missing_capability": [], "environment": [],
    }
    for f in findings:
        category = f.get("category", "production_behavior")
        if category in groups:
            groups[category].append(f)
        else:
            groups["production_behavior"].append(f)
    return groups


def route_repair(
    run_dir: Path, state: dict, plan: dict, findings: list[dict],
    logger: logging.Logger,
) -> str:
    if state["repair_calls_used"] >= plan["repair_budget"]:
        logger.warning("Repair budget exhausted")
        state["status"] = "needs_remediation"
        return "budget_exhausted"

    grouped = classify_findings(findings)

    if grouped["environment"]:
        logger.warning(
            f"Environment blockers: {len(grouped['environment'])} findings")
        state["status"] = "blocked"
        state["open_findings"] = findings
        return "blocked"

    production_findings = (grouped["build_dependency"] +
                           grouped["production_behavior"] +
                           grouped["startup_config"] +
                           grouped["missing_capability"])
    test_findings = grouped["test_harness"]

    if production_findings and state["repair_calls_used"] < plan["repair_budget"]:
        state["repair_calls_used"] += 1
        state["open_findings"] = production_findings
        log_event(logger,
                  f"Routing {len(production_findings)} findings to modernizer repair",
                  event="repair.route", target="modernizer",
                  count=len(production_findings),
                  repair_call=state["repair_calls_used"])
        result = run_modernization_stage(
            run_dir, state, plan, logger, mode="repair")
        if result["status"] == "completed":
            for step_name in ["build", "test_run", "startup", "runtime", "parity"]:
                if step_name in state["steps"]:
                    state["steps"][step_name]["status"] = "invalidated"
        else:
            return "repair_failed"

    if test_findings and state["repair_calls_used"] < plan["repair_budget"]:
        state["repair_calls_used"] += 1
        state["open_findings"] = test_findings
        log_event(logger,
                  f"Routing {len(test_findings)} findings to behavior agent",
                  event="repair.route", target="behavior_tests",
                  count=len(test_findings))
        result = run_test_creation_stage(
            run_dir, state, plan, logger, findings=test_findings)
        if result["status"] != "completed":
            return "repair_failed"

    return "repaired"

# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def _earliest_required_step(state: dict) -> str:
    for step in MANDATORY_STEPS:
        step_data = state["steps"].get(step, {})
        if step_data.get("status") not in ("passed", "completed"):
            return step
    return "parity"


PROTECTED_FILES = {"state.json", "plan.json", "events.jsonl", "artifacts.json"}


def _snapshot_protected_files(run_dir: Path, logger: logging.Logger | None = None) -> dict:
    """Snapshot protected controller files and existing receipts before worker invocation.

    Returns a dict with 'hashes' (file → SHA-256) for exact match verification
    and '_events_bytes' holding the raw events.jsonl content at snapshot time
    for controller-owned derivation (not disk re-reads).
    """
    snapshot: dict[str, Any] = {"hashes": {}, "_events_bytes": b"", "_events_handler_start": 0}
    for name in PROTECTED_FILES:
        p = run_dir / name
        if p.exists():
            try:
                if name == "events.jsonl":
                    raw = p.read_bytes()
                    snapshot["_events_bytes"] = raw
                    snapshot["hashes"][name] = hashlib.sha256(raw).hexdigest()
                else:
                    snapshot["hashes"][name] = sha256_file(p)
            except OSError:
                pass
    if logger:
        for handler in logger.handlers:
            if isinstance(handler, JsonlHandler):
                snapshot["_events_handler_start"] = len(handler._written_bytes)
                break
    results_dir = run_dir / "results"
    if results_dir.is_dir():
        for receipt in results_dir.iterdir():
            if receipt.is_file():
                rel = str(receipt.relative_to(run_dir))
                try:
                    snapshot["hashes"][rel] = sha256_file(receipt)
                except OSError:
                    pass
    return snapshot


def _finalize_events_hash(snapshot: dict, logger: logging.Logger) -> None:
    """Derive the expected events.jsonl hash from controller-owned bytes.

    Uses the bytes captured at snapshot time plus any bytes the JsonlHandler
    has written since, avoiding disk re-reads that a worker could poison.
    Only updates the hash if events.jsonl was present at snapshot time or
    the handler has written events since.
    """
    base = snapshot.get("_events_bytes", b"")
    appended: list[bytes] = []
    start_idx = snapshot.get("_events_handler_start", 0)
    for handler in logger.handlers:
        if isinstance(handler, JsonlHandler):
            appended = handler._written_bytes[start_idx:]
            break
    if not base and not appended:
        return
    h = hashlib.sha256()
    h.update(base)
    for chunk in appended:
        h.update(chunk)
    snapshot["hashes"]["events.jsonl"] = h.hexdigest()


def _check_protected_files(
    run_dir: Path, snapshot: dict, logger: logging.Logger,
    allowed_new: set[str] | None = None,
) -> bool:
    """Return True if no protected file was modified during a worker call.

    ``snapshot`` has 'hashes' (exact match for all protected files).
    ``allowed_new`` lists relative paths the worker is expected to create.
    """
    allowed = allowed_new or set()
    hashes = snapshot.get("hashes", {})

    for name, expected_hash in hashes.items():
        p = run_dir / name
        if p.exists():
            try:
                if sha256_file(p) != expected_hash:
                    logger.error(
                        f"Protected file modified during worker execution: {name}")
                    return False
            except OSError:
                logger.error(f"Cannot verify protected file: {name}")
                return False
        else:
            logger.error(f"Protected file deleted during worker execution: {name}")
            return False

    results_dir = run_dir / "results"
    if results_dir.is_dir():
        for receipt in results_dir.iterdir():
            if receipt.is_file():
                rel = str(receipt.relative_to(run_dir))
                if rel not in hashes and rel not in allowed:
                    logger.error(
                        f"Unexpected new file in results: {rel}")
                    return False
    return True


def _verify_final_result(
    run_dir: Path, state: dict, plan: dict, logger: logging.Logger,
) -> dict:
    """Deterministic final verification: recompute gates from current evidence.

    Returns a verification dict with status and per-gate findings.
    This must never be called by worker agents; it is a controller-only
    post-pipeline pass that derives the status from actual receipts.
    """
    result: dict[str, Any] = {
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "gates": {},
        "status": "needs_remediation",
        "error": None,
    }

    # Gate 1: mandatory steps must have nonempty evidence with passing receipts
    for step_name in MANDATORY_STEPS:
        step_data = state["steps"].get(step_name, {})
        checkpoint_ok = step_data.get("status") in ("passed", "completed")
        evidence_list = step_data.get("evidence", [])
        gate_info: dict[str, Any] = {
            "passed": False,
            "status": step_data.get("status", "missing"),
        }
        if checkpoint_ok and evidence_list:
            receipt_ok = True
            has_receipt = False
            for ev in evidence_list:
                ev_p = run_dir / ev
                if not ev_p.exists():
                    receipt_ok = False
                    gate_info["error"] = f"Evidence file missing: {ev}"
                    break
                is_receipt = ev.endswith(".json")
                if not is_receipt:
                    continue
                has_receipt = True
                try:
                    raw_text = ev_p.read_text()
                except OSError:
                    receipt_ok = False
                    gate_info["error"] = f"Cannot read receipt: {ev}"
                    break
                try:
                    receipt = json.loads(raw_text)
                except json.JSONDecodeError:
                    receipt_ok = False
                    gate_info["error"] = f"Malformed receipt JSON: {ev}"
                    break
                try:
                    gate_info["evidence_sha256"] = sha256_file(ev_p)
                except OSError:
                    pass
                ev_status = receipt.get("status")
                if ev_status not in POSITIVE_RECEIPT_STATUSES:
                    receipt_ok = False
                    gate_info["error"] = (
                        f"Receipt status '{ev_status}' not in positive set: {ev}")
                    break
                if receipt.get("executed") is False:
                    receipt_ok = False
                    gate_info["error"] = (
                        f"Receipt explicitly not executed: {ev}")
                    break
                if receipt.get("waived") is True or ev_status == "waived":
                    receipt_ok = False
                    gate_info["error"] = (
                        f"Receipt explicitly waived: {ev}")
                    break
                if step_name in COMMAND_STEPS:
                    rtype = receipt.get("receipt_type", "command")
                    exit_code = receipt.get("exit_code")
                    if rtype == "managed_service":
                        if exit_code is not None and exit_code != 0:
                            receipt_ok = False
                            gate_info["error"] = (
                                f"Managed service exited with code {exit_code}: {ev}")
                            break
                    else:
                        if exit_code is None:
                            receipt_ok = False
                            gate_info["error"] = (
                                f"Command receipt missing exit_code: {ev}")
                            break
                        if exit_code != 0:
                            receipt_ok = False
                            gate_info["error"] = (
                                f"Receipt exit_code {exit_code} != 0: {ev}")
                            break
                receipt_run = receipt.get("run_id")
                if step_name in AGENT_STEPS and not receipt_run:
                    receipt_ok = False
                    gate_info["error"] = (
                        f"Agent receipt missing run_id: {ev}")
                    break
                if receipt_run and receipt_run != state.get("run_id"):
                    receipt_ok = False
                    gate_info["error"] = (
                        f"Receipt run_id mismatch ({receipt_run}): {ev}")
                    break
            if receipt_ok and not has_receipt:
                receipt_ok = False
                gate_info["error"] = (
                    f"No JSON receipt among evidence for {step_name}")
            gate_info["passed"] = receipt_ok
        elif checkpoint_ok and not evidence_list:
            gate_info["error"] = "Checkpoint passed but no evidence recorded"
        result["gates"][step_name] = gate_info

    if not all(result["gates"].get(s, {}).get("passed", False)
               for s in MANDATORY_STEPS):
        result["error"] = "Not all mandatory steps have passing receipts"
        return result

    # Gate 2: legacy source unchanged
    legacy_root = Path(plan["legacy_root"])
    if state.get("source_sha256") and legacy_root.is_dir():
        try:
            current_source = sha256_tree(legacy_root)
            if current_source != state["source_sha256"]:
                result["status"] = "failed"
                result["error"] = "Legacy source was modified during pipeline"
                return result
        except (FileNotFoundError, ValueError, OSError):
            result["status"] = "failed"
            result["error"] = "Cannot verify legacy source integrity"
            return result

    # Gate 3: evidence integrity — every evidence file must exist and
    # its hash must match if previously stored
    stored_ev = state.get("_evidence_hashes", {})
    for step_data in state.get("steps", {}).values():
        for ev in step_data.get("evidence", []):
            ev_p = run_dir / ev
            if not ev_p.exists():
                result["error"] = f"Missing evidence file: {ev}"
                return result
            if ev in stored_ev:
                try:
                    if sha256_file(ev_p) != stored_ev[ev]:
                        result["error"] = f"Evidence file modified: {ev}"
                        return result
                except OSError:
                    result["error"] = f"Cannot read evidence file: {ev}"
                    return result

    # Gate 4: parity evaluation from current receipts
    parity_step = state["steps"].get("parity", {})
    parity_result_path = None
    for ev in parity_step.get("evidence", []):
        p = run_dir / ev
        if p.exists():
            parity_result_path = p
            break

    parity_data = {}
    if parity_result_path:
        try:
            raw = json.loads(parity_result_path.read_text())
            envelope_status = raw.get("status", "")
            if envelope_status in ("failed", "error"):
                result["gates"]["parity"] = {
                    "passed": False,
                    "status": "failed",
                    "detail": f"Parity process envelope: {envelope_status}",
                }
                result["error"] = (
                    f"Parity process failed (envelope status: {envelope_status})")
                return result
            parity_data = raw.get("worker_result", raw)
        except (json.JSONDecodeError, OSError):
            pass

    if parity_data:
        parity_status, parity_msg = _validate_parity_result(
            parity_data, plan, run_dir,
            candidate_sha=state.get("candidate_sha256"))
        result["gates"]["parity"] = {
            "passed": parity_status in ("success", "success_with_limitations"),
            "status": parity_status,
            "detail": parity_msg,
        }
        if parity_status == "success":
            result["status"] = "success"
        elif parity_status == "success_with_limitations":
            result["status"] = "success_with_limitations"
        else:
            result["error"] = parity_msg or "Parity check failed"
            return result
    else:
        result["error"] = "No parity evidence found"
        return result

    # Gate 5: critical open findings block success
    for finding in state.get("open_findings", []):
        if finding.get("is_critical"):
            result["status"] = "needs_remediation"
            result["error"] = (
                f"Critical finding still open: {finding.get('finding_id', 'unknown')}")
            return result

    # Gate 6: candidate must match the validated revision
    if state.get("candidate_sha256"):
        candidate_root = Path(plan.get("output_root", ""))
        if not candidate_root.is_dir():
            result["status"] = "needs_remediation"
            result["error"] = "Validated candidate directory missing"
            return result
        try:
            current_candidate = sha256_tree(candidate_root)
            if current_candidate != state["candidate_sha256"]:
                result["status"] = "needs_remediation"
                result["error"] = "Candidate changed after validation"
                return result
        except (FileNotFoundError, ValueError, OSError):
            result["status"] = "needs_remediation"
            result["error"] = "Cannot verify candidate integrity"
            return result

    # Gate 7: controller/agent drift since initial fingerprints
    initial_fp = state.get("_initial_fingerprints") or {}
    if initial_fp.get("controller_sha256"):
        controller_path = Path(__file__).resolve()
        if controller_path.exists():
            try:
                current = sha256_file(controller_path)
                if current != initial_fp["controller_sha256"]:
                    result["_controller_drift"] = True
                    result["status"] = "needs_remediation"
                    result["error"] = "Controller changed since initial capture"
                    return result
            except OSError:
                pass

    initial_agents = initial_fp.get("agent_hashes", {})
    if initial_agents:
        agent_dir = Path(plan.get("workspace", "")) / ".legacyleap" / "agent" / "leap-os"
        for agent_name, expected_hash in initial_agents.items():
            af = agent_dir / f"{agent_name}.md"
            if not af.exists():
                result["status"] = "needs_remediation"
                result["error"] = f"Initially captured agent missing: {agent_name}"
                return result
            try:
                if sha256_file(af) != expected_hash:
                    result["status"] = "needs_remediation"
                    result["error"] = f"Agent {agent_name} changed since initial capture"
                    return result
            except OSError:
                result["status"] = "needs_remediation"
                result["error"] = f"Cannot verify agent {agent_name}"
                return result

    return result


def attempt_automatic_local_verification(
    run_dir: Path, state: dict, plan: dict, logger: logging.Logger,
) -> dict | None:
    """Try automatic local verification using the plan's startup config.

    Returns the local-verification result dict, or None if the plan lacks
    enough configuration to attempt one.
    """
    commands = plan.get("commands", {})
    startup = commands.get("startup", {})
    if not startup.get("service"):
        return None
    readiness = startup.get("readiness", {})
    if not any(readiness.get(k) for k in ("http", "file", "port")):
        return None

    launch_argv = startup.get("argv", [])
    launch_cwd = startup.get("cwd", plan.get("output_root", "."))
    timeout = startup.get("timeout", 120)

    health_checks: list[dict] = []
    runtime = commands.get("runtime")
    if runtime:
        health_checks.append({
            "name": "runtime_health",
            "argv": runtime["argv"],
            "timeout": runtime.get("timeout", 30),
        })

    log_event(logger, "Attempting automatic local verification",
              event="local_verification.auto", run_id=state.get("run_id"))

    return run_local_verification(
        run_dir, state, plan, logger,
        launch_argv=launch_argv,
        launch_cwd=launch_cwd,
        readiness=readiness,
        health_checks=health_checks,
        startup_timeout=timeout,
    )


def run_pipeline(
    workspace: Path, run_dir: Path, run_id: str,
    plan: dict, state: dict, logger: logging.Logger,
) -> dict:
    total_start = time.monotonic()

    def _update_elapsed():
        elapsed = time.monotonic() - total_start
        state["elapsed_active_seconds"] = (
            state.get("elapsed_active_seconds", 0) + int(elapsed))

    start_step = state.get("next_step", "modernize")

    retry_limit = plan.get("worker_retry_limit", 0)

    # Phase 1: Modernize
    if start_step == "modernize":
        state["next_step"] = "modernize"
        save_state(run_dir, state)
        log_event(logger, "=== Stage: modernize ===", event="stage.start",
                  stage="modernize", run_id=run_id)
        result = run_modernization_stage(run_dir, state, plan, logger)
        retries = 0
        while (result["status"] not in ("completed", "blocked")
               and retries < retry_limit
               and result.get("exit_code") == 0):
            retries += 1
            log_event(logger, f"Contract retry {retries}/{retry_limit}",
                      event="modernize.retry", run_id=run_id)
            result = run_modernization_stage(run_dir, state, plan, logger)
        if result["status"] != "completed":
            state["status"] = "needs_remediation"
            state["next_step"] = "modernize"
            _update_elapsed()
            save_state(run_dir, state)
            return state
        log_event(logger, "Stage complete: modernize", event="stage.finish",
                  stage="modernize", run_id=run_id)
        start_step = "test_create"

    # Phase 2: Test creation
    if start_step == "test_create":
        state["next_step"] = "test_create"
        save_state(run_dir, state)
        log_event(logger, "=== Stage: test_create ===", event="stage.start",
                  stage="test_create", run_id=run_id)
        result = run_test_creation_stage(run_dir, state, plan, logger)
        if result["status"] != "completed":
            state["status"] = "needs_remediation"
            state["next_step"] = "test_create"
            _update_elapsed()
            save_state(run_dir, state)
            return state
        log_event(logger, "Stage complete: test_create", event="stage.finish",
                  stage="test_create", run_id=run_id)
        start_step = "validate"

    # Phase 3: Validation (build, test, startup, runtime) — once
    if start_step in ("validate", "build", "test_run", "startup", "runtime"):
        state["next_step"] = "validate"
        save_state(run_dir, state)

        last_candidate_sha = state.get("candidate_sha256")
        last_error_key: str | None = None
        noop_count = 0

        while True:
            log_event(logger, "=== Stage: validate ===", event="stage.start",
                      stage="validate", run_id=run_id)
            val_result = run_validation_stage(run_dir, state, plan, logger)

            if val_result["status"] == "passed":
                log_event(logger, "Validation passed", event="stage.finish",
                          stage="validate", run_id=run_id)
                break

            failed_cmd = val_result.get("failed_command", "build")
            category = val_result.get("category")
            if not category:
                category = ("build_dependency" if "build" in failed_cmd
                            else "production_behavior")

            if (failed_cmd in ("startup", "runtime")
                    and not state.get("_auto_local_verify_attempted")):
                lv = attempt_automatic_local_verification(
                    run_dir, state, plan, logger)
                if lv is not None:
                    state["_auto_local_verify_attempted"] = True
                    state["_auto_local_verify_result"] = {
                        "command_id": lv.get("command_id"),
                        "status": lv.get("status"),
                    }
                    save_state(run_dir, state)
                    if lv.get("status") == "completed":
                        log_event(
                            logger,
                            "Automatic local verification succeeded",
                            event="local_verification.auto.passed",
                            command_id=lv.get("command_id"))
                        continue

            error_text = val_result.get("error", "")
            step_key = COMMAND_STEP_MAP.get(failed_cmd, failed_cmd)
            findings = [{
                "finding_id": f"{failed_cmd}-finding",
                "category": category,
                "stage": failed_cmd,
                "error": error_text,
                "evidence": state["steps"].get(step_key, {}).get("evidence", []),
            }]
            state["open_findings"] = findings

            current_candidate_sha = sha256_tree(Path(plan["output_root"])) if Path(plan["output_root"]).is_dir() else state.get("candidate_sha256")
            current_error_key = error_text or json.dumps(
                [f.get("error", "") for f in findings], sort_keys=True)
            if (current_candidate_sha == last_candidate_sha
                    and current_error_key == last_error_key):
                noop_count += 1
                if noop_count >= 2:
                    logger.warning("No progress after repeated repair attempts")
                    state["status"] = "needs_remediation"
                    _update_elapsed()
                    save_state(run_dir, state)
                    return state
            else:
                noop_count = 0
            last_candidate_sha = current_candidate_sha
            last_error_key = current_error_key

            if state["repair_calls_used"] < plan["repair_budget"]:
                repair_outcome = route_repair(
                    run_dir, state, plan, findings, logger)
                if repair_outcome == "repaired":
                    state["candidate_sha256"] = sha256_tree(Path(plan["output_root"])) if Path(plan["output_root"]).is_dir() else state.get("candidate_sha256")
                    continue
                state["status"] = "needs_remediation"
                _update_elapsed()
                save_state(run_dir, state)
                return state
            else:
                state["status"] = "needs_remediation"
                _update_elapsed()
                save_state(run_dir, state)
                return state

        start_step = "parity"

    # Phase 4: Parity
    if start_step == "parity":
        state["next_step"] = "parity"
        save_state(run_dir, state)
        log_event(logger, "=== Stage: parity ===", event="stage.start",
                  stage="parity", run_id=run_id)
        result = run_parity_stage(run_dir, state, plan, logger)
        parity_data = result.get("worker_result", {})
        log_event(logger, "Stage complete: parity", event="stage.finish",
                  stage="parity", run_id=run_id)

        parity_findings = parity_data.get("findings", [])
        parity_status, _ = _validate_parity_result(
            parity_data, plan, run_dir,
            candidate_sha=state.get("candidate_sha256"))
        while (parity_status not in ("success", "success_with_limitations")
               and parity_findings
               and state["repair_calls_used"] < plan["repair_budget"]):
            repair_outcome = route_repair(
                run_dir, state, plan, parity_findings, logger)
            if repair_outcome != "repaired":
                state["status"] = "needs_remediation"
                _update_elapsed()
                save_state(run_dir, state)
                return state
            state["next_step"] = "validate"
            save_state(run_dir, state)
            log_event(logger, "=== Stage: validate (post-parity-repair) ===",
                      event="stage.start", stage="validate", run_id=run_id)
            val_result = run_validation_stage(run_dir, state, plan, logger)
            if val_result["status"] != "passed":
                state["status"] = "needs_remediation"
                state["next_step"] = _earliest_required_step(state)
                _update_elapsed()
                save_state(run_dir, state)
                return state
            log_event(logger, "Post-repair validation passed",
                      event="stage.finish", stage="validate", run_id=run_id)
            state["next_step"] = "parity"
            save_state(run_dir, state)
            log_event(logger, "=== Stage: parity (post-repair) ===",
                      event="stage.start", stage="parity", run_id=run_id)
            result = run_parity_stage(run_dir, state, plan, logger)
            parity_data = result.get("worker_result", {})
            log_event(logger, "Stage complete: parity (post-repair)",
                      event="stage.finish", stage="parity", run_id=run_id)
            parity_findings = parity_data.get("findings", [])
            parity_status, _ = _validate_parity_result(
                parity_data, plan, run_dir,
                candidate_sha=state.get("candidate_sha256"))

    # --- Final status determination (deterministic verification) ---
    _update_elapsed()

    drift = _detect_installed_drift(state, plan)
    if drift:
        state["_installed_drift"] = drift
        log_event(logger, f"Installed-source drift detected: {list(drift.keys())}",
                  event="drift.detected", drift=drift)

    verification = _verify_final_result(run_dir, state, plan, logger)
    state["_verification"] = verification
    state["status"] = verification["status"]
    if verification.get("error"):
        state["error"] = verification["error"]
    elif verification["status"] in ("success", "success_with_limitations"):
        state.pop("error", None)
    if verification["status"] in ("needs_remediation",):
        state["next_step"] = _earliest_required_step(state)
    else:
        state["next_step"] = None

    # Store verification hashes for resume
    state["_evidence_hashes"] = {}
    for step_data in state.get("steps", {}).values():
        for ev in step_data.get("evidence", []):
            ev_p = run_dir / ev
            if ev_p.exists():
                try:
                    state["_evidence_hashes"][ev] = sha256_file(ev_p)
                except OSError:
                    pass
    agent_dir = Path(plan["workspace"]) / ".legacyleap" / "agent" / "leap-os"
    if agent_dir.is_dir():
        state["_agent_hashes"] = {}
        for name in [AGENT_MODERNIZER, AGENT_BEHAVIOR_TESTS, AGENT_PARITY]:
            af = agent_dir / f"{name}.md"
            if af.exists():
                try:
                    state["_agent_hashes"][name] = sha256_file(af)
                except OSError:
                    pass

    save_state(run_dir, state)
    return state

# ---------------------------------------------------------------------------
# Summary generation
# ---------------------------------------------------------------------------

def generate_summary(run_dir: Path, state: dict, plan: dict) -> None:
    lines = [
        f"# Modernization Run Summary: {state.get('run_id', 'unknown')}",
        "",
        f"**Status:** {state.get('status', 'unknown')}",
        f"**Workspace:** {plan.get('workspace', 'unknown')}",
        f"**Output:** {plan.get('output_root', 'unknown')}",
        f"**Elapsed:** {state.get('elapsed_active_seconds', 0)}s active",
        f"**Repair calls used:** "
        f"{state.get('repair_calls_used', 0)}/{plan.get('repair_budget', 0)}",
        "",
    ]
    if state.get("error"):
        lines.append(f"**Error:** {state['error']}")
        lines.append("")

    lines.extend(["## Steps", ""])
    for step_name, step_data in state.get("steps", {}).items():
        lines.append(f"- **{step_name}:** {step_data.get('status', 'unknown')}")
        if step_data.get("evidence"):
            for ev in step_data["evidence"]:
                lines.append(f"  - Evidence: `{ev}`")
    lines.append("")

    if state.get("open_findings"):
        lines.append("## Open Findings")
        lines.append("")
        for f in state["open_findings"]:
            lines.append(
                f"- {f.get('finding_id', 'unknown')}: {f.get('category', '')}")
        lines.append("")

    lines.append("## Resume")
    lines.append("")
    if state.get("status") in ("needs_remediation", "interrupted"):
        lines.append("```bash")
        lines.append(
            f"python3 modernize.py resume "
            f"{plan.get('workspace', '')} {state.get('run_id', '')}")
        lines.append("```")
    else:
        lines.append("No resume needed.")

    (run_dir / "summary.md").write_text("\n".join(lines) + "\n")

# ---------------------------------------------------------------------------
# CLI actions
# ---------------------------------------------------------------------------

def _validate_run_id_for_action(workspace: Path, run_id: str) -> Path:
    if os.path.isabs(run_id):
        raise ValueError(f"Absolute run ID not allowed: {run_id}")
    if ".." in Path(run_id).parts or run_id == ".":
        raise ValueError(f"Invalid run ID: {run_id}")
    run_dir = workspace / ".legacyleap" / "modernization" / "runs" / run_id
    if not _is_within(run_dir, workspace):
        raise ValueError(f"Run ID escapes workspace: {run_id}")
    return run_dir


def action_prepare(workspace_path: str) -> int:
    logger = setup_logging()
    workspace = Path(workspace_path).resolve()
    logger.info(f"Discovering workspace: {workspace}")

    try:
        discovery = discover_workspace(workspace)
    except (FileNotFoundError, ValueError) as e:
        logger.error(str(e))
        return 1

    print(json.dumps(discovery, indent=2))

    if not discovery["recommendations_path"]:
        logger.error(
            "MODERNIZATION_RECOMMENDATIONS.md not found — cannot proceed")
        return 1
    if not discovery["legacy_root_exists"]:
        logger.error(f"Legacy code not found at: {discovery['legacy_root']}")
        return 1
    if discovery["missing_agents"]:
        logger.warning(
            f"Missing required agents: {discovery['missing_agents']}")

    plan = create_plan(discovery)
    run_dir, run_id = create_run_dir(workspace)

    logger.info(f"Run ID: {run_id}")
    logger.info(f"Run directory: {run_dir}")
    save_plan(run_dir, plan)
    logger.info("Plan saved. Approval needed before execution.")
    logger.info(f"Plan digest: {plan_digest(plan)}")
    return 0


def action_approve(workspace_path: str, run_id: str) -> int:
    workspace = Path(workspace_path).resolve()
    try:
        run_dir = _validate_run_id_for_action(workspace, run_id)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1

    if not run_dir.exists():
        print(f"Run directory not found: {run_dir}", file=sys.stderr)
        return 1
    plan_path = run_dir / "plan.json"
    if not plan_path.exists():
        print(f"No plan.json in {run_dir}", file=sys.stderr)
        return 1

    with open(plan_path) as f:
        plan = json.load(f)

    if plan.get("approved"):
        print(f"Plan already approved at {plan['approved_at']}")
        return 0

    errors = validate_plan_for_approval(plan)
    if errors:
        for error in errors:
            print(f"Validation error: {error}", file=sys.stderr)
        return 1

    plan = approve_plan(plan)
    save_plan(run_dir, plan)
    print(f"Plan approved. Digest: {plan_digest(plan)}")
    return 0


def action_enrich(workspace_path: str, run_id: str,
                  enrichment_path: str) -> int:
    """Apply discovered capabilities and command overrides to an unapproved plan."""
    workspace = Path(workspace_path).resolve()
    try:
        run_dir = _validate_run_id_for_action(workspace, run_id)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1

    plan_path = run_dir / "plan.json"
    if not plan_path.exists():
        print(f"No plan.json in {run_dir}", file=sys.stderr)
        return 1
    with open(plan_path) as f:
        plan = json.load(f)

    if plan.get("approved"):
        print("Plan already approved; enrich before approval", file=sys.stderr)
        return 1

    ep = Path(enrichment_path)
    if not ep.exists():
        print(f"Enrichment file not found: {enrichment_path}", file=sys.stderr)
        return 1
    try:
        with open(ep) as f:
            enrichment = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        print(f"Invalid enrichment file: {e}", file=sys.stderr)
        return 1

    if "capabilities" in enrichment:
        caps = enrichment["capabilities"]
        if not isinstance(caps, list):
            print("capabilities must be a list", file=sys.stderr)
            return 1
        for cap in caps:
            if not isinstance(cap, dict) or "id" not in cap:
                print(f"Each capability needs an 'id': {cap}", file=sys.stderr)
                return 1
        plan["capabilities"] = caps

    if "critical_capabilities" in enrichment:
        plan["critical_capabilities"] = enrichment["critical_capabilities"]

    if "commands" in enrichment:
        cmds = enrichment["commands"]
        if not isinstance(cmds, dict):
            print("commands must be an object", file=sys.stderr)
            return 1
        for key, spec in cmds.items():
            if not isinstance(spec, dict) or "argv" not in spec:
                print(f"Command '{key}' needs 'argv'", file=sys.stderr)
                return 1
            plan["commands"][key] = spec

    if "parity_threshold" in enrichment:
        plan["parity_threshold"] = enrichment["parity_threshold"]

    if "repair_budget" in enrichment:
        plan["repair_budget"] = enrichment["repair_budget"]

    if "timeout_policy" in enrichment:
        tp = enrichment["timeout_policy"]
        if not isinstance(tp, dict):
            print("timeout_policy must be an object", file=sys.stderr)
            return 1
        for key, value in tp.items():
            if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
                print(f"timeout_policy.{key} must be a positive number",
                      file=sys.stderr)
                return 1
        current = plan.setdefault("timeout_policy", dict(DEFAULT_TIMEOUT_POLICY))
        current.update(tp)
        if current.get("worker_soft", 0) >= current.get("worker_hard", float("inf")):
            print("worker_soft must be less than worker_hard", file=sys.stderr)
            return 1

    save_plan(run_dir, plan)
    errors = validate_plan_for_approval(plan)
    if errors:
        print("Plan enriched but not yet approval-ready:")
        for e in errors:
            print(f"  - {e}")
    else:
        print("Plan enriched and ready for approval.")
    return 0


def action_run(workspace_path: str, run_id: str) -> int:
    workspace = Path(workspace_path).resolve()
    try:
        run_dir = _validate_run_id_for_action(workspace, run_id)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1

    if not run_dir.exists():
        print(f"Run directory not found: {run_dir}", file=sys.stderr)
        return 1

    logger = setup_logging(run_dir)

    plan_path = run_dir / "plan.json"
    if not plan_path.exists():
        logger.error(f"No plan.json in {run_dir}")
        return 1
    with open(plan_path) as f:
        plan = json.load(f)

    if not plan.get("approved"):
        logger.error("Plan not approved. Run 'approve' first.")
        return 1

    current_digest = plan_digest(plan)
    if (plan.get("approved_plan_sha256")
            and plan["approved_plan_sha256"] != current_digest):
        logger.error("Plan modified after approval. Re-approve required.")
        return 1

    recs_path = plan.get("recommendations_path")
    approved_recs_sha = plan.get("_approved_recommendations_sha256")
    if recs_path and approved_recs_sha and Path(recs_path).exists():
        if sha256_file(Path(recs_path)) != approved_recs_sha:
            logger.error("Recommendation contents changed since approval")
            return 1

    output_root = Path(plan["output_root"]).resolve()
    legacy_root = Path(plan["legacy_root"]).resolve()
    if output_root == legacy_root:
        logger.error("Output root overlaps with legacy root")
        return 1

    try:
        discovery = discover_workspace(workspace)
    except (FileNotFoundError, ValueError) as e:
        logger.error(f"Discovery failed: {e}")
        return 1
    if discovery["missing_agents"]:
        logger.error(f"Missing required agents: {discovery['missing_agents']}")
        return 1

    lock = RunLock(run_dir / ".lock")
    if not lock.acquire():
        logger.error("Another run is active for this directory")
        return 1

    output_lock_dir = Path(plan["output_root"])
    output_lock_dir.mkdir(parents=True, exist_ok=True)
    output_lock = RunLock(output_lock_dir / ".modernization-lock")
    if not output_lock.acquire():
        logger.error("Another run is writing to the same output directory")
        lock.release()
        return 1

    state_ref: list[dict] = [{}]
    _install_sigterm_handler(run_dir, state_ref, [plan], logger)

    try:
        plan_sha = plan_digest(plan)
        existing_state = load_state(run_dir)
        if existing_state and existing_state.get("status") is not None:
            state = existing_state
            active = state.get("active_process")
            if active and active.get("pid"):
                try:
                    os.kill(active["pid"], 0)
                    logger.error(
                        f"Previous worker (PID {active['pid']}) is still "
                        f"running")
                    lock.release()
                    output_lock.release()
                    return 1
                except OSError:
                    state["active_process"] = None
            if state.get("steps"):
                if not _verify_evidence_integrity(run_dir, state, plan):
                    logger.warning(
                        "Evidence integrity check failed on existing "
                        "checkpoint; invalidating stale steps")
                    _invalidate_stale_steps(state)
                state["next_step"] = _earliest_required_step(state)
            state["status"] = "running"
        else:
            state = initial_state(run_id, plan_sha)

        lr = Path(plan["legacy_root"])
        if lr.is_dir():
            state["source_sha256"] = sha256_tree(lr)

        if not state.get("_initial_fingerprints"):
            state["_initial_fingerprints"] = _capture_initial_fingerprints(
                plan, run_dir)

        log_event(logger, "Pipeline starting", event="run.start",
                  run_id=run_id, plan_sha=plan_sha)
        logger.info(f"Run {run_id} starting")
        save_state(run_dir, state)
        state_ref[0] = state

        final_state = run_pipeline(
            workspace, run_dir, run_id, plan, state, logger)
        generate_summary(run_dir, final_state, plan)

        final_seal = {
            "controller_status": final_state["status"],
            "controller_error": final_state.get("error"),
            "verification_status": final_state.get("_verification", {}).get("status"),
            "sealed_at": datetime.now(timezone.utc).isoformat(),
            "state_sha256": sha256_str(json.dumps(
                final_state, sort_keys=True, default=str)),
        }
        atomic_write_json(run_dir / "final-seal.json", final_seal)

        log_event(logger, f"Pipeline finished: {final_state['status']}",
                  event="run.finish", status=final_state["status"],
                  sealed=True)
        logger.info(f"Final status: {final_state['status']}")
        return 0 if final_state["status"] in (
            "success", "success_with_limitations") else 1

    except _TerminationRequest:
        return 143
    except KeyboardInterrupt:
        logger.warning("Interrupted by user")
        state = load_state(run_dir) or {}
        state["status"] = "interrupted"
        save_state(run_dir, state)
        generate_summary(run_dir, state, plan)
        return 130
    except Exception as e:
        logger.exception(f"Controller failure: {e}")
        state = load_state(run_dir) or {}
        state["status"] = "failed"
        state["error"] = str(e)
        save_state(run_dir, state)
        generate_summary(run_dir, state, plan)
        return 1
    finally:
        output_lock.release()
        lock.release()


def _verify_evidence_integrity(
    run_dir: Path, state: dict, plan: dict,
) -> bool:
    stored_ev = state.get("_evidence_hashes", {})
    if stored_ev:
        for ev_path, expected_hash in stored_ev.items():
            full = run_dir / ev_path
            if not full.exists():
                return False
            try:
                if sha256_file(full) != expected_hash:
                    return False
            except OSError:
                return False
    else:
        for step_data in state.get("steps", {}).values():
            for ev in step_data.get("evidence", []):
                if not (run_dir / ev).exists():
                    return False

    output_root = Path(plan["output_root"])
    if output_root.is_dir() and state.get("candidate_sha256"):
        try:
            if sha256_tree(output_root) != state["candidate_sha256"]:
                return False
        except (FileNotFoundError, ValueError, OSError):
            return False

    lr = Path(plan["legacy_root"])
    if lr.is_dir() and state.get("source_sha256"):
        try:
            if sha256_tree(lr) != state["source_sha256"]:
                return False
        except (FileNotFoundError, ValueError, OSError):
            return False

    stored_agent = state.get("_agent_hashes", {})
    if stored_agent:
        for agent_name, expected_hash in stored_agent.items():
            af = (Path(plan["workspace"]) / ".legacyleap" / "agent"
                  / "leap-os" / f"{agent_name}.md")
            if not af.exists():
                return False
            try:
                if sha256_file(af) != expected_hash:
                    return False
            except OSError:
                return False
    else:
        initial_fp = state.get("_initial_fingerprints") or {}
        initial_agent = initial_fp.get("agent_hashes", {})
        if initial_agent:
            for agent_name, expected_hash in initial_agent.items():
                af = (Path(plan["workspace"]) / ".legacyleap" / "agent"
                      / "leap-os" / f"{agent_name}.md")
                if not af.exists():
                    return False
                try:
                    if sha256_file(af) != expected_hash:
                        return False
                except OSError:
                    return False
        elif (Path(plan["workspace"]) / ".legacyleap" / "agent" / "leap-os").is_dir():
            return False

    return True


def _invalidate_stale_steps(state: dict) -> None:
    """Mark validation and parity steps as invalidated when evidence integrity fails."""
    for step_name in ["build", "test_run", "startup", "runtime", "parity"]:
        if step_name in state.get("steps", {}):
            state["steps"][step_name]["status"] = "invalidated"


def _validate_state_for_resume(state: dict, run_id: str) -> list[str]:
    errors: list[str] = []
    if state.get("run_id") != run_id:
        errors.append(f"State run_id mismatch: {state.get('run_id')} != {run_id}")
    if state.get("schema_version", 0) > SCHEMA_VERSION:
        errors.append(f"Unsupported state schema: {state.get('schema_version')}")
    ns = state.get("next_step")
    if ns is not None and ns not in VALID_PIPELINE_STEPS:
        errors.append(f"Unknown next_step: {ns}")
    if state.get("repair_calls_used", 0) < 0:
        errors.append("Negative repair_calls_used")
    if state.get("elapsed_active_seconds", 0) < 0:
        errors.append("Negative elapsed_active_seconds")
    return errors


def action_resume(workspace_path: str, run_id: str) -> int:
    workspace = Path(workspace_path).resolve()
    try:
        run_dir = _validate_run_id_for_action(workspace, run_id)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1

    logger = setup_logging(run_dir)

    plan_path = run_dir / "plan.json"
    state_path = run_dir / "state.json"
    if not plan_path.exists() or not state_path.exists():
        logger.error("Missing plan.json or state.json for resume")
        return 1

    with open(plan_path) as f:
        plan = json.load(f)
    with open(state_path) as f:
        state = json.load(f)

    if not plan.get("approved"):
        logger.error("Plan not approved")
        return 1

    current_plan_sha = plan_digest(plan)
    if state.get("approved_plan_sha256") != current_plan_sha:
        logger.error("Plan changed since last run. Approval digest mismatch.")
        return 1

    state_errors = _validate_state_for_resume(state, run_id)
    if state_errors:
        for err in state_errors:
            logger.error(f"Invalid state: {err}")
        return 1

    active = state.get("active_process")
    if active and active.get("pid"):
        try:
            os.kill(active["pid"], 0)
            logger.error(
                f"Previous worker (PID {active['pid']}) is still running")
            return 1
        except OSError:
            state["active_process"] = None

    if state["status"] in ("success", "success_with_limitations"):
        if _verify_evidence_integrity(run_dir, state, plan):
            logger.info(
                f"Run already completed with verified evidence: "
                f"{state['status']}")
            return 0
        logger.warning(
            "Evidence integrity check failed for completed run; re-validating")
        _invalidate_stale_steps(state)
        state["status"] = "running"
    elif state.get("steps"):
        if not _verify_evidence_integrity(run_dir, state, plan):
            logger.warning(
                "Evidence integrity check failed; invalidating stale steps")
            _invalidate_stale_steps(state)

    saved_next = state.get("next_step")
    earliest = _earliest_required_step(state)
    ordered = MANDATORY_STEPS + ["parity"]
    earliest_idx = ordered.index(earliest) if earliest in ordered else len(ordered)
    saved_idx = ordered.index(saved_next) if saved_next in ordered else len(ordered)
    if earliest_idx < saved_idx:
        state["next_step"] = earliest

    lock = RunLock(run_dir / ".lock")
    if not lock.acquire():
        logger.error("Another run is active for this directory")
        return 1

    output_lock_dir = Path(plan["output_root"])
    output_lock_dir.mkdir(parents=True, exist_ok=True)
    output_lock = RunLock(output_lock_dir / ".modernization-lock")
    if not output_lock.acquire():
        logger.error("Another run is writing to the same output directory")
        lock.release()
        return 1

    _install_sigterm_handler(run_dir, [state], [plan], logger)

    try:
        state["status"] = "running"
        log_event(logger, "Pipeline resuming", event="run.resume",
                  run_id=run_id, from_step=state.get("next_step"))
        logger.info(
            f"Resuming run {run_id} from step: {state.get('next_step')}")

        final_state = run_pipeline(
            workspace, run_dir, run_id, plan, state, logger)
        generate_summary(run_dir, final_state, plan)

        final_seal = {
            "controller_status": final_state["status"],
            "controller_error": final_state.get("error"),
            "verification_status": final_state.get(
                "_verification", {}).get("status"),
            "sealed_at": datetime.now(timezone.utc).isoformat(),
            "state_sha256": sha256_str(json.dumps(
                final_state, sort_keys=True, default=str)),
        }
        atomic_write_json(run_dir / "final-seal.json", final_seal)

        log_event(logger, f"Pipeline finished: {final_state['status']}",
                  event="run.finish", status=final_state["status"],
                  sealed=True)
        return 0 if final_state["status"] in (
            "success", "success_with_limitations") else 1

    except _TerminationRequest:
        return 143
    except KeyboardInterrupt:
        state["status"] = "interrupted"
        save_state(run_dir, state)
        return 130
    except Exception as e:
        logger.exception(f"Controller failure: {e}")
        state["status"] = "failed"
        state["error"] = str(e)
        save_state(run_dir, state)
        generate_summary(run_dir, state, plan)
        return 1
    finally:
        output_lock.release()
        lock.release()


def action_status(workspace_path: str, run_id: str) -> int:
    workspace = Path(workspace_path).resolve()
    run_dir = workspace / ".legacyleap" / "modernization" / "runs" / run_id
    state_path = run_dir / "state.json"
    if not state_path.exists():
        print(f"No state found for run {run_id}", file=sys.stderr)
        return 1
    with open(state_path) as f:
        state = json.load(f)
    seal_path = run_dir / "final-seal.json"
    if seal_path.exists():
        try:
            with open(seal_path) as f:
                seal = json.load(f)
            current_hash = sha256_str(json.dumps(
                state, sort_keys=True, default=str))
            if current_hash != seal.get("state_sha256"):
                state["_seal_integrity"] = "TAMPERED"
                state["_sealed_status"] = seal.get("controller_status")
            else:
                state["_seal_integrity"] = "intact"
        except (json.JSONDecodeError, OSError):
            state["_seal_integrity"] = "unreadable"
    print(json.dumps(state, indent=2))
    return 0

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Modernization pipeline controller",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="action", required=True)

    p_prepare = sub.add_parser("prepare",
                               help="Discover workspace and create plan")
    p_prepare.add_argument("workspace", help="Path to application workspace")

    p_approve = sub.add_parser("approve", help="Approve plan for execution")
    p_approve.add_argument("workspace")
    p_approve.add_argument("run_id")

    p_enrich = sub.add_parser(
        "enrich", help="Populate capabilities and commands from discovery")
    p_enrich.add_argument("workspace")
    p_enrich.add_argument("run_id")
    p_enrich.add_argument("enrichment_file",
                          help="JSON file with capabilities, commands, etc.")

    p_run = sub.add_parser("run", help="Execute the pipeline")
    p_run.add_argument("workspace")
    p_run.add_argument("run_id")

    p_resume = sub.add_parser("resume", help="Resume from checkpoint")
    p_resume.add_argument("workspace")
    p_resume.add_argument("run_id")

    p_status = sub.add_parser("status", help="Show run status")
    p_status.add_argument("workspace")
    p_status.add_argument("run_id")

    args = parser.parse_args()

    actions = {
        "prepare": lambda: action_prepare(args.workspace),
        "approve": lambda: action_approve(args.workspace, args.run_id),
        "enrich": lambda: action_enrich(
            args.workspace, args.run_id, args.enrichment_file),
        "run": lambda: action_run(args.workspace, args.run_id),
        "resume": lambda: action_resume(args.workspace, args.run_id),
        "status": lambda: action_status(args.workspace, args.run_id),
    }

    return actions[args.action]()


if __name__ == "__main__":
    sys.exit(main())
