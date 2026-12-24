#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 - "$script_dir" "$@" <<'PARALLEL_PYTHON'
"""
Simplified parallel extraction — phase-grouped domains, no review gate.

Phases run sequentially; domains within each phase run in parallel (bounded).
Each domain pipeline: plan -> extract -> consolidate -> publish.
After all phases, a final relink consolidates+extends domain=all.

Usage:
    extract-parallel.sh project_id=UUID --model MODEL
    extract-parallel.sh application_id=ID --model MODEL
    extract-parallel.sh --project-id UUID --model MODEL [--workspace DIR]
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import types
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

BASE = Path(sys.argv.pop(1))

# ---------------------------------------------------------------------------
# Phase definitions — derived from registry.json phases and dependencies
# ---------------------------------------------------------------------------
# Phase 1: technical foundations (no prerequisites)
# Phase 2: business domains  (need technical context from Phase 1)
# Phase 3: dependent domains (process_flow needs actor keys from Phase 2)
# Phase 4: final relink      (consolidate+extend domain=all)

PHASE_GROUPS = [
    {
        'name': 'Phase 1 - Technical foundations',
        'domains': [
            'architecture_element', 'technology_dependency', 'interface',
            'integration',             'non_functional_control', 'data_entity',
        ],
        'max_parallel': 3,
    },
    {
        'name': 'Phase 2 - Business domains',
        'domains': ['capability', 'actor', 'business_rule'],
        'max_parallel': 3,
    },
    {
        'name': 'Phase 3 - Dependent domains',
        'domains': ['process_flow', 'constraint'],
        'max_parallel': 2,
    },
]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_LOCK = __import__('threading').Lock()


def progress(msg):
    line = time.strftime('[%H:%M:%S] ') + msg
    with _LOCK:
        print(line, file=sys.stderr, flush=True)


def read_json(path):
    return json.loads(Path(path).read_text())


def atomic_write(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj, indent=2))
    tmp.rename(path)


def require(cond, msg):
    if not cond:
        raise RuntimeError(msg)


# Eight-Part batches are killed at the registry wall clock (15 minutes).
# scan_consolidate, scan_extend, and domain=all relink keep two hours.
LINK_AGENT_TIMEOUT = 2 * 60 * 60
DOMAIN_RETRIES = 3
RELINK_LOCK = threading.Lock()
RELINK_BACKOFF_MIN = 120   # 2 minutes — outside nginx instability window
RELINK_BACKOFF_MAX = 480   # 8 minutes cap
DOMAIN_BACKOFF_MIN = 120   # 2 minutes — clear transient nginx 403 window
DOMAIN_BACKOFF_MAX = 480   # 8 minutes cap

REQUIRED_BATCH_TOOLS = (
    'mcm_get_symbol_details',
    'mcm_read_source_file',
    'mcm_grep_source_code',
)


def load_discover():
    text = (BASE / 'extract-discover.sh').read_text()
    module = types.ModuleType('discover')
    exec(text.split("<<'DISCOVERY_PYTHON'\n", 1)[1]
         .rsplit('\nDISCOVERY_PYTHON', 1)[0], module.__dict__)
    return module


def batch_output_ok(path):
    """A reusable batch file has an id and an items or rejected list."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    return (isinstance(data, dict) and isinstance(data.get('batch_id'), str)
            and (isinstance(data.get('items'), list)
                 or isinstance(data.get('rejected'), list)))


def load_json_object(path):
    """Return a JSON object, or None when the file is missing or unusable."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        return None
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def discard_file(path):
    path = Path(path)
    if path.is_file():
        path.unlink()


def items_reusable(items_path, receipt_path):
    """Reuse items after a validated consolidate wrote a valid item list."""
    data = load_json_object(items_path)
    items = data.get('items') if data else None
    if (not isinstance(items, list)
            or any(not isinstance(item, dict) for item in items)):
        return None
    receipt = load_json_object(receipt_path)
    if not receipt or receipt.get('success') is not True:
        return None
    return data


def publication_reusable(path, domain):
    """Reuse a publish file only when it records a finished publish for this domain."""
    data = load_json_object(path)
    if not data or data.get('success') is not True:
        return False
    rows = data.get('domains')
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        return False
    row = rows[0]
    upserted = row.get('items_upserted')
    vectors = row.get('vectors_upserted')
    return (row.get('domain_key') == domain
            and type(upserted) is int and upserted > 0
            and type(vectors) is int and vectors == upserted
            and row.get('items_skipped') == 0
            and not row.get('vectors_error'))


def require_model(tui_bin, model, runner=None):
    """Reject a model the TUI will not run, before any domain agent starts."""
    if not shutil.which(tui_bin) and not Path(tui_bin).is_file():
        raise RuntimeError(f'{tui_bin} is not on PATH')
    command = [tui_bin, 'run', '--format', 'json', '-m', model, 'reply with OK']
    run = runner or subprocess.run
    try:
        result = run(command, check=False, capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f'Model check for {model} did not answer within 90s'
        ) from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or '').strip().replace('\n', ' ')
        raise RuntimeError(
            f'Model {model} was rejected by {tui_bin}'
            + (f': {detail[:400]}' if detail else '')
        )


def require_project_ready(mcp_url, api_key, project_id, client_factory=None):
    """Confirm this project answers a statistics call before agents start."""
    factory = client_factory or load_discover().Client
    try:
        client = factory(mcp_url, api_key, timeout=20)
        names = client.connect()
    except Exception as exc:
        raise RuntimeError(
            f'MCP project probe failed for {project_id} at {mcp_url}: {exc}'
        ) from exc
    tool = next((name for name in names
                 if str(name).endswith('mcm_get_project_statistics')), None)
    if not tool:
        raise RuntimeError('MCP session has no mcm_get_project_statistics tool')
    try:
        result = client.call(tool, {'project_id': project_id})
    except Exception as exc:
        raise RuntimeError(
            f'Project {project_id} statistics call failed: {exc}'
        ) from exc
    count = result.get('overview', {}).get('total_parts') if isinstance(result, dict) else None
    if type(count) is not int or count <= 0:
        raise RuntimeError(
            f'Project {project_id} has no confirmed Parts (total_parts={count!r}). '
            'Stop before spawning extraction agents.'
        )
    return count


def require_mcp_ready(mcp_url, api_key, client_factory=None):
    """Fail closed before any TUI agent if batch mcm_* tools are missing."""
    factory = client_factory or load_discover().Client
    try:
        names = factory(mcp_url, api_key, timeout=15).connect()
    except Exception as exc:
        raise RuntimeError(
            f'MCP is not reachable at {mcp_url}: {exc}. '
            'Stop before spawning extraction agents.'
        ) from exc
    missing = [suffix for suffix in REQUIRED_BATCH_TOOLS
               if not any(name.endswith(suffix) for name in names)]
    if missing:
        raise RuntimeError(
            'MCP session is missing required tools: '
            + ', '.join(missing)
            + '. Stop before spawning agents; do not fall back to bash or curl.'
        )
    return names


def validate_tool_call(events, tool, project_id, domain):
    """Basic validation that the agent called the expected tool successfully."""
    calls = [e['part'] for e in events
             if e.get('type') == 'tool_use']
    require(len(calls) == 1,
            f'Expected exactly one {tool} invocation, got {len(calls)}')
    part = calls[0]
    state = part.get('state', {})
    args = state.get('input', {})
    require(state.get('status') == 'completed',
            f'{tool} invocation did not complete')
    require(args.get('project_id') == project_id,
            f'{tool} project scope mismatch')
    require(args.get('domain') == domain,
            f'{tool} domain scope mismatch')
    raw = state.get('output')
    try:
        body = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, TypeError):
        raise RuntimeError(f'{tool} output is not structured JSON')
    require(isinstance(body, dict) and body.get('success') is True,
            f'{tool} reported failure')
    return body


# ---------------------------------------------------------------------------
# Agent runner
# ---------------------------------------------------------------------------

def run_agent(agent, prompt, label, workspace, model, tui_bin, log_dir,
              timeout=300):
    """Call a TUI agent subprocess and return parsed JSON events."""
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / (label + '.jsonl')
    err = log_dir / (label + '.stderr')
    cmd = [tui_bin, 'run', '--format', 'json',
           '--agent', agent, '-m', model, prompt]
    with log.open('w') as stdout, err.open('w') as stderr:
        proc = subprocess.Popen(
            cmd, cwd=str(workspace),
            env={**os.environ, 'PWD': str(workspace)},
            stdout=stdout, stderr=stderr, start_new_session=True,
        )
        progress(f'  AGENT START {label} agent={agent} pid={proc.pid}')
        started = time.monotonic()
        try:
            while True:
                remaining = timeout - (time.monotonic() - started)
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(cmd, timeout)
                try:
                    code = proc.wait(timeout=min(30, remaining))
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() - started >= timeout:
                        raise
                    elapsed = int(time.monotonic() - started)
                    progress(f'  AGENT RUNNING {label} pid={proc.pid}'
                             f' elapsed={elapsed}s')
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            raise RuntimeError(
                f'Agent {agent} timed out after {timeout}s ({label})')
    progress(f'  AGENT END {label} exit={code}')
    require(code == 0,
            f'Agent {agent} failed ({label}); inspect {err}')
    events = []
    for line in log.read_text().splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    require(events, f'Agent {agent} produced no events ({label})')
    return events


# ---------------------------------------------------------------------------
# Per-domain pipeline
# ---------------------------------------------------------------------------

class DomainPipeline:
    """Simplified single-domain extraction without the review gate.

    Stages: plan -> extract -> consolidate -> publish.
    Raw extraction output goes directly to consolidation — no claim-reviewer,
    no correction loop, no multi-round review.
    """

    def __init__(self, project_id, domain, workspace, model, mcp_url,
                 tui_bin, unavailable_domains, cost_script, part_count=None):
        self.project_id = project_id
        self.domain = domain
        self.workspace = Path(workspace).resolve()
        self.model = model
        self.mcp_url = mcp_url
        self.tui_bin = tui_bin
        self.unavailable = list(unavailable_domains)
        self.cost_script = cost_script
        self.part_count = part_count
        self.root = (self.workspace / '.legacyleap/extraction/output'
                     / project_id / domain)
        self.work = self.root / '.orchestration'
        self.status = 'pending'
        self.error = None
        self.items_count = 0
        self.sessions = []

    # --- Stage checks -------------------------------------------------------

    def _stage_done(self, stage_name):
        state_path = self.work / 'run.json'
        if not state_path.is_file():
            return False
        state = read_json(state_path)
        return (state.get('stages', {})
                .get(stage_name, {})
                .get('status') == 'complete')

    def _all_batches_extracted(self):
        batches_path = self.work / 'batches.json'
        if not batches_path.is_file():
            return False
        for batch in read_json(batches_path):
            path = (self.root / 'batches' / (batch['batch_id'] + '.json'))
            if not batch_output_ok(path):
                return False
        return True

    # --- Stages -------------------------------------------------------------

    def plan(self):
        """Discovery through batch planning via extract-orchestrate.sh."""
        if self._stage_done('planning'):
            progress(f'  PLAN REUSE {self.domain}')
            return

        cmd = [
            'bash', str(BASE / 'extract-orchestrate.sh'),
            '--workspace', str(self.workspace),
            '--project-id', self.project_id,
            '--domain', self.domain,
            '--model', self.model,
            '--mcp-url', self.mcp_url,
            '--allow-partial',
            '--stop-after', 'plan',
        ]

        if (self.work / 'run.json').is_file():
            cmd += ['--resume', '--retry-failed']
        if type(self.part_count) is int and self.part_count > 0:
            cmd += ['--part-count', str(self.part_count)]

        for d in self.unavailable:
            cmd += ['--unavailable-domain', d]

        result = subprocess.run(cmd, check=False)
        require(result.returncode in (0, 2),
                f'Planning failed for {self.domain}'
                f' (exit {result.returncode})')

    def extract(self):
        """Run batch extraction using batch-runner agent. No review gate."""
        if self._all_batches_extracted():
            progress(f'  EXTRACT REUSE {self.domain}')
            return

        registry = read_json(BASE / 'registry.json')
        timeout = registry['execution']['batch_max_wall_clock_minutes'] * 60
        batches = read_json(self.work / 'batches.json')

        for batch in batches:
            bid = batch['batch_id']
            path = self.root / 'batches' / (bid + '.json')
            if path.is_file() and not batch_output_ok(path):
                progress(f'  BATCH REPLACE {self.domain}/{bid}:'
                         f' incomplete output removed')
                path.unlink()
            if path.is_file():
                progress(f'  BATCH REUSE {self.domain}/{bid}')
                continue
            prompt = (self.work / (bid + '.prompt.json')).read_text()
            events = run_agent(
                'extraction-batch-runner', prompt, bid,
                self.workspace, self.model, self.tui_bin,
                self.work, timeout=timeout,
            )
            require(path.is_file(),
                    f'Batch {bid} did not write output for {self.domain}')
            self._collect_sessions(events)

    def consolidate(self):
        """Merge batches into items.json via consolidate-domain agent."""
        items_path = self.root / 'items.json'
        receipt_path = self.work / 'consolidation.json'
        dataset = items_reusable(items_path, receipt_path)
        if dataset is not None:
            progress(f'  CONSOLIDATE REUSE {self.domain}')
            self.items_count = len(dataset['items'])
            return
        discard_file(items_path)
        discard_file(receipt_path)

        prompt = (
            f'project_id={self.project_id} domain={self.domain}. '
            f'Call scan_consolidate exactly once with these arguments. '
            f'Return its output unchanged.'
        )
        events = run_agent(
            'consolidate-domain', prompt, 'consolidate',
            self.workspace, self.model, self.tui_bin,
            self.work, timeout=LINK_AGENT_TIMEOUT,
        )
        require(items_path.is_file(),
                f'Consolidation did not create items.json for {self.domain}')

        result = validate_tool_call(
            events, 'scan_consolidate', self.project_id, self.domain)
        self._collect_sessions(events)

        dataset = read_json(items_path)
        items = dataset.get('items') if isinstance(dataset, dict) else None
        self.items_count = len(items) if isinstance(items, list) else 0
        if self.items_count == 0:
            progress(f'  WARN: consolidation produced zero items for {self.domain}')
        atomic_write(receipt_path, result)

    def publish(self):
        """Publish to graph + vectors via extend-meta-model agent."""
        marker = self.work / 'publication.json'
        if publication_reusable(marker, self.domain):
            progress(f'  PUBLISH REUSE {self.domain}')
            return
        discard_file(marker)

        prompt = (
            f'project_id={self.project_id} domain={self.domain}. '
            f'Call scan_extend exactly once with these arguments. '
            f'Return its output unchanged.'
        )
        events = run_agent(
            'extend-meta-model', prompt, 'publish',
            self.workspace, self.model, self.tui_bin,
            self.work, timeout=LINK_AGENT_TIMEOUT,
        )
        result = validate_tool_call(
            events, 'scan_extend', self.project_id, self.domain)
        rows = result.get('domains', [])
        require(len(rows) == 1 and rows[0].get('domain_key') == self.domain,
                f'Publication returned unexpected domain scope for {self.domain}')
        row = rows[0]
        require(row.get('items_upserted') == self.items_count
                and row.get('items_skipped') == 0,
                f'Graph publication incomplete for {self.domain}')
        require(not row.get('vectors_error')
                and row.get('vectors_upserted') == self.items_count,
                f'Vector publication incomplete for {self.domain}')
        atomic_write(marker, result)
        self._collect_sessions(events)

    # --- Helpers ------------------------------------------------------------

    def _collect_sessions(self, events):
        for e in events:
            sid = e.get('sessionID')
            if sid and sid not in self.sessions:
                self.sessions.append(sid)

    def _collect_costs(self):
        if not self.cost_script or not self.sessions:
            return
        cost_dir = self.work / 'cost'
        cost_dir.mkdir(parents=True, exist_ok=True)
        for sid in self.sessions:
            out = cost_dir / sid
            if out.is_dir():
                continue
            try:
                subprocess.run(
                    [sys.executable, self.cost_script,
                     '--session', sid, '-o', str(out)],
                    env={**os.environ, 'TZ': 'Asia/Kolkata'},
                    check=True, stdout=subprocess.DEVNULL, timeout=60,
                )
            except Exception as exc:
                progress(f'  COST WARNING {self.domain}/{sid}: {exc}')

    # --- Run ----------------------------------------------------------------

    def _already_published(self):
        """Skip all stages when consolidation and publication are reusable."""
        items_path = self.root / 'items.json'
        receipt_path = self.work / 'consolidation.json'
        pub_marker = self.work / 'publication.json'
        dataset = items_reusable(items_path, receipt_path)
        if dataset is None:
            return False
        if not publication_reusable(pub_marker, self.domain):
            return False
        self.items_count = len(dataset['items'])
        return True

    def run(self):
        """Full pipeline: plan -> extract -> consolidate -> publish."""
        progress(f'DOMAIN START {self.domain}')
        try:
            if self._already_published():
                progress(f'  ALL STAGES REUSE {self.domain}')
            else:
                self.plan()
                self.extract()
                self.consolidate()
                self.publish()
            self._collect_costs()
            self.status = 'completed'
            progress(f'DOMAIN COMPLETED {self.domain}'
                     f' ({self.items_count} items)')
        except Exception as exc:
            self.status = 'failed'
            self.error = str(exc)
            progress(f'DOMAIN FAILED {self.domain}: {exc} (logs {self.work})')


# ---------------------------------------------------------------------------
# Phase runner
# ---------------------------------------------------------------------------

def run_phase(phase, project_id, workspace, model, mcp_url, tui_bin,
              unavailable, cost_script, part_count=None):
    """Run all domains in a phase with bounded parallelism."""
    domains = [d for d in phase['domains'] if d not in unavailable]
    progress(f'\n{"=" * 60}')
    progress(f'{phase["name"]}: '
             + (', '.join(domains) if domains else '(all unavailable)'))
    progress('=' * 60)

    if not domains:
        return {}

    pipelines = {}
    for d in domains:
        pipelines[d] = DomainPipeline(
            project_id, d, workspace, model, mcp_url, tui_bin,
            unavailable, cost_script, part_count=part_count,
        )

    with ThreadPoolExecutor(max_workers=phase['max_parallel']) as pool:
        futures = {pool.submit(p.run): d for d, p in pipelines.items()}
        for future in as_completed(futures):
            domain = futures[future]
            exc = future.exception()
            if exc:
                progress(f'PHASE ERROR {domain}: {exc}')

    for retry in range(1, DOMAIN_RETRIES + 1):
        failed = [d for d, p in pipelines.items() if p.status == 'failed']
        if not failed:
            break
        delay = min(DOMAIN_BACKOFF_MIN * (2 ** (retry - 1)),
                    DOMAIN_BACKOFF_MAX)
        progress(f'DOMAIN backoff {delay}s before retry '
                 f'{retry}/{DOMAIN_RETRIES}: {", ".join(failed)}')
        time.sleep(delay)
        progress(f'RETRY {retry}/{DOMAIN_RETRIES}, reusing completed stages: '
                 + ', '.join(failed))
        for domain in failed:
            pipelines[domain].status = 'pending'
            pipelines[domain].error = None
            pipelines[domain].run()

    results = {}
    for d, p in pipelines.items():
        results[d] = {
            'status': p.status,
            'error': p.error,
            'items': p.items_count,
            'sessions': p.sessions,
        }
        if p.status == 'failed':
            unavailable.add(d)

    completed = [d for d in domains if pipelines[d].status == 'completed']
    failed = [d for d in domains if pipelines[d].status == 'failed']
    progress(f'{phase["name"]} result: '
             f'{len(completed)} completed, {len(failed)} failed')
    return results


# ---------------------------------------------------------------------------
# Final relink
# ---------------------------------------------------------------------------

def relink(project_id, workspace, model, tui_bin, cost_script):
    """Phase 4: consolidate + extend domain=all."""
    progress(f'\n{"=" * 60}')
    progress('Phase 4 - Final relink (domain=all)')
    progress('=' * 60)

    log_dir = (Path(workspace) / '.legacyleap/extraction/output'
               / project_id / '.relink')

    sessions = []
    for label, agent, tool in [
        ('relink-consolidate', 'consolidate-domain', 'scan_consolidate'),
        ('relink-publish', 'extend-meta-model', 'scan_extend'),
    ]:
        progress(f'RELINK {label}')
        events = run_agent(
            agent,
            f'project_id={project_id} domain=all. '
            f'Call {tool} exactly once. Return its output.',
            label, workspace, model, tui_bin, log_dir,
            timeout=LINK_AGENT_TIMEOUT,
        )
        result = validate_tool_call(events, tool, project_id, 'all')
        atomic_write(log_dir / (label + '.json'), result)
        for e in events:
            sid = e.get('sessionID')
            if sid and sid not in sessions:
                sessions.append(sid)

    if cost_script and sessions:
        cost_dir = log_dir / 'cost'
        cost_dir.mkdir(parents=True, exist_ok=True)
        for sid in sessions:
            out = cost_dir / sid
            if out.is_dir():
                continue
            try:
                subprocess.run(
                    [sys.executable, cost_script,
                     '--session', sid, '-o', str(out)],
                    env={**os.environ, 'TZ': 'Asia/Kolkata'},
                    check=True, stdout=subprocess.DEVNULL, timeout=60,
                )
            except Exception as exc:
                progress(f'RELINK COST WARNING {sid}: {exc}')

    progress('RELINK DONE')


def relink_or_continue(project_id, workspace, model, tui_bin, cost_script):
    """Link the graph. Two failures are not allowed to stop the run."""
    last = None
    for attempt in range(DOMAIN_RETRIES + 1):
        if attempt:
            delay = min(RELINK_BACKOFF_MIN * (2 ** (attempt - 1)),
                        RELINK_BACKOFF_MAX)
            progress(f'RELINK backoff {delay}s before retry '
                     f'{attempt}/{DOMAIN_RETRIES}')
            time.sleep(delay)
            progress(f'RELINK retry {attempt}/{DOMAIN_RETRIES}')
        try:
            with RELINK_LOCK:
                relink(project_id, workspace, model, tui_bin, cost_script)
            return True
        except Exception as exc:
            last = exc
            progress(f'RELINK FAILED: {exc}')
    progress(f'RELINK GAVE UP after {DOMAIN_RETRIES} retries: {last}')
    return False


# ---------------------------------------------------------------------------
# One application, one project at a time
# ---------------------------------------------------------------------------

def resolve_invocation(project_id, application_id):
    """Choose one scope. An application run never also takes a project id."""
    project_id = (project_id or '').strip()
    application_id = (application_id or '').strip()
    if project_id and application_id:
        raise RuntimeError('Pass project_id or application_id, not both.')
    if application_id:
        return {'kind': 'application', 'application_id': application_id}
    if project_id:
        return {'kind': 'project', 'project_id': project_id}
    raise RuntimeError(
        'project_id or application_id is required '
        '(--project-id UUID, project_id=UUID, or application_id=ID)'
    )


def parse_application_projects(result):
    """Normalize mcm_list_application_projects. Invalid rows stay in order.

    A duplicate project id is ignored after the first row. The returned
    error is set only when the whole response cannot be run.
    """
    if not isinstance(result, dict):
        return [], 'Application project list was not a JSON object'
    if result.get('error'):
        return [], str(result.get('error'))
    rows = result.get('projects', [])
    if not isinstance(rows, list):
        return [], 'Application project list is missing a projects array'
    if not rows:
        return [], 'application has no indexed projects'
    seen = set()
    projects = []
    for row in rows:
        if not isinstance(row, dict):
            projects.append({
                'project_id': None,
                'parts': None,
                'error': 'project row is not an object',
            })
            continue
        raw_id = row.get('project_id')
        if not isinstance(raw_id, str) or not raw_id.strip():
            projects.append({
                'project_id': None,
                'parts': None,
                'error': 'project_id is missing',
            })
            continue
        project_id = raw_id.strip()
        if project_id in seen:
            continue
        seen.add(project_id)
        try:
            uuid.UUID(project_id)
        except ValueError:
            projects.append({
                'project_id': project_id,
                'parts': None,
                'error': f'project_id {project_id} is not a UUID',
            })
            continue
        parts = row.get('parts')
        if type(parts) is not int or parts <= 0:
            projects.append({
                'project_id': project_id,
                'parts': parts,
                'error': (
                    f'Project {project_id} has no confirmed Parts '
                    f'(parts={parts!r})'
                ),
            })
            continue
        projects.append({'project_id': project_id, 'parts': parts})
    return projects, None


def project_publication_path(workspace, project_id):
    return (Path(workspace) / '.legacyleap/extraction/output'
            / project_id / 'project-publication.json')


def read_project_publication(workspace, project_id):
    """A finished project has its own id and a non-empty published list."""
    path = project_publication_path(workspace, project_id)
    if not path.is_file() or path.stat().st_size == 0:
        return None
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    published = data.get('published') if isinstance(data, dict) else None
    if (isinstance(data, dict)
            and data.get('status') == 'complete'
            and data.get('project_id') == project_id
            and isinstance(published, list)
            and published
            and all(isinstance(item, str) and item for item in published)):
        return data
    return None


def list_application_projects(mcp_url, api_key, application_id, client_factory=None):
    """Call the list tool once. The application id is not sent as a project id."""
    factory = client_factory or load_discover().Client
    try:
        client = factory(mcp_url, api_key, timeout=20)
        names = client.connect()
    except Exception as exc:
        raise RuntimeError(
            f'MCP project list failed for application {application_id} '
            f'at {mcp_url}: {exc}'
        ) from exc
    tool = next((name for name in names
                 if str(name).endswith('mcm_list_application_projects')), None)
    if not tool:
        raise RuntimeError(
            'MCP session has no mcm_list_application_projects tool'
        )
    try:
        result = client.call(tool, {'application_id': application_id})
    except Exception as exc:
        raise RuntimeError(
            f'Application {application_id} project list failed: {exc}'
        ) from exc
    projects, error = parse_application_projects(result)
    if error:
        raise RuntimeError(
            f'Application {application_id} has no runnable projects: {error}'
        )
    return projects


ALL_DOMAIN_KEYS = [d for ph in PHASE_GROUPS for d in ph['domains']]


def fetch_project_roster(mcp_url, api_key, project_id, client_factory=None):
    """Query Neo4j for which domains are already published for this project."""
    factory = client_factory or load_discover().Client
    try:
        client = factory(mcp_url, api_key, timeout=20)
        names = client.connect()
    except Exception as exc:
        progress(f'  ROSTER WARN: MCP connect failed: {exc}')
        return {}
    tool = next((n for n in names
                 if str(n).endswith('mcm_list_application_domains')), None)
    if not tool:
        progress('  ROSTER WARN: mcm_list_application_domains not available')
        return {}
    try:
        result = client.call(tool, {'project_id': project_id})
    except Exception as exc:
        progress(f'  ROSTER WARN: domain list failed: {exc}')
        return {}
    if not isinstance(result, dict):
        return {}
    domains = result.get('domains', [])
    if not isinstance(domains, list):
        return {}
    roster = {}
    for entry in domains:
        if not isinstance(entry, dict):
            continue
        key = entry.get('domain_key')
        count = entry.get('record_count', 0)
        if key and isinstance(count, int) and count > 0:
            roster[key] = entry
    return roster


def fetch_domain_bundle(client, names, project_id, domain_key):
    """Fetch a full domain bundle from Neo4j, handling pagination."""
    tool = next((n for n in names
                 if str(n).endswith('mcm_get_domain_bundle')), None)
    if not tool:
        return None
    all_records = []
    categories = []
    relationships = []
    domain_meta = {}
    offset = 0
    page_size = 300
    while True:
        try:
            bundle = client.call(tool, {
                'project_id': project_id,
                'domain_key': domain_key,
                'max_records': page_size,
                'offset': offset,
                'detail': 'full',
                'evidence_per_record': 10,
            })
        except Exception as exc:
            progress(f'    BUNDLE WARN {domain_key}: fetch failed at offset {offset}: {exc}')
            return None
        if not isinstance(bundle, dict):
            return None
        if offset == 0:
            domain_meta = bundle.get('domain', {}) if isinstance(bundle.get('domain'), dict) else {}
            categories = bundle.get('categories', [])
            relationships = bundle.get('relationship_summary', [])
        for group in bundle.get('records_by_category', []):
            if isinstance(group, dict):
                all_records.extend(group.get('records', []))
        pagination = bundle.get('_pagination', {})
        if not isinstance(pagination, dict) or not pagination.get('has_more'):
            break
        offset += page_size
    return {
        'records': all_records,
        'categories': categories,
        'relationship_summary': relationships,
        'domain': domain_meta,
    }


def reconstruct_items_json(bundle, project_id, domain_key):
    """Build an items.json dict from a Neo4j bundle."""
    domain_meta = bundle.get('domain', {})
    rel_by_source = {}
    for rel in bundle.get('relationship_summary', []):
        if not isinstance(rel, dict):
            continue
        src = rel.get('source_key')
        if src:
            rel_by_source.setdefault(src, []).append({
                'kind': rel.get('kind', ''),
                'target_domain': rel.get('target_domain', ''),
                'target_key': rel.get('target_key', ''),
                'shared_part_ids': rel.get('shared_part_ids', []),
            })
    items = []
    for record in bundle.get('records', []):
        if not isinstance(record, dict):
            continue
        evidence = []
        for ev in record.get('evidence', []):
            if not isinstance(ev, dict):
                continue
            evidence.append({
                'part_id': ev.get('part_id', ''),
                'part_name': ev.get('part_name', ''),
                'role': ev.get('role', ''),
                'quote': ev.get('quote', ''),
                'file_path': ev.get('file_path', ''),
                'line_number': ev.get('line_number', 0),
                'enclosing_symbol': ev.get('enclosing_symbol', ''),
            })
        item_key = record.get('item_key', '')
        items.append({
            'item_key': item_key,
            'item_name': record.get('item_name', ''),
            'statement': record.get('statement', ''),
            'category_key': record.get('category_key', ''),
            'confidence': record.get('confidence', 'observed'),
            'fields': record.get('fields', {}),
            'evidence': evidence,
            'relationships': rel_by_source.get(item_key, []),
        })
    categories = []
    for cat in bundle.get('categories', []):
        if not isinstance(cat, dict):
            continue
        categories.append({
            'category_key': cat.get('category_key', ''),
            'category_name': cat.get('category_name', ''),
            'item_count': cat.get('item_count', 0),
            'item_keys': cat.get('item_keys', []),
        })
    return {
        'schema_version': '1.0',
        'project_id': project_id,
        'domain_key': domain_key,
        'dataset_key': domain_meta.get('dataset_key', domain_key),
        'item_type': domain_meta.get('item_type', domain_key),
        'categories': categories,
        'items': items,
        'rejected': [],
    }


def restore_published_domains(mcp_url, api_key, project_id, workspace,
                              roster, client_factory=None):
    """Reconstruct local items.json + receipts for domains already in Neo4j.

    Returns the list of domain keys that were successfully restored.
    """
    factory = client_factory or load_discover().Client
    try:
        client = factory(mcp_url, api_key, timeout=60)
        names = client.connect()
    except Exception as exc:
        progress(f'  RESTORE WARN: MCP connect failed: {exc}')
        return []
    output_root = (Path(workspace) / '.legacyleap/extraction/output' / project_id)
    restored = []
    for domain_key, entry in roster.items():
        if domain_key not in ALL_DOMAIN_KEYS:
            continue
        items_path = output_root / domain_key / 'items.json'
        receipt_path = output_root / domain_key / '.orchestration' / 'consolidation.json'
        pub_marker = output_root / domain_key / '.orchestration' / 'publication.json'
        if items_path.is_file() and receipt_path.is_file() and pub_marker.is_file():
            progress(f'    RESTORE SKIP {domain_key} (local files exist)')
            restored.append(domain_key)
            continue
        progress(f'    RESTORE FETCH {domain_key}')
        bundle = fetch_domain_bundle(client, names, project_id, domain_key)
        if not bundle or not bundle.get('records'):
            progress(f'    RESTORE WARN {domain_key}: empty bundle')
            continue
        dataset = reconstruct_items_json(bundle, project_id, domain_key)
        items_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(items_path, dataset)
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(receipt_path, {
            'success': True,
            'project_id': project_id,
            'domains': [{'domain_key': domain_key,
                         'items_written': len(dataset['items']),
                         'categories': len(dataset['categories']),
                         'rejected': 0,
                         'batches_read': 0}],
            'restored_from': 'neo4j',
        })
        record_count = entry.get('record_count', len(dataset['items']))
        atomic_write(pub_marker, {
            'success': True,
            'project_id': project_id,
            'domains': [{'domain_key': domain_key,
                         'items_upserted': record_count,
                         'items_skipped': 0,
                         'vectors_upserted': record_count,
                         'vectors_error': None}],
            'restored_from': 'neo4j',
        })
        progress(f'    RESTORE OK {domain_key} ({len(dataset["items"])} items)')
        restored.append(domain_key)
    return restored


def project_outcome_ok(outcome):
    """A project marker is written only after a full publication."""
    if not isinstance(outcome, dict):
        return None, 'project runner did not return a result'
    published = outcome.get('published')
    if (outcome.get('status') == 'completed'
            and outcome.get('full_run') is True
            and outcome.get('relink') in ('done', 'skipped')
            and isinstance(published, list)
            and published
            and all(isinstance(item, str) and item for item in published)):
        return list(published), None
    return None, outcome.get('error') or 'project did not finish a full publication'


def run_project(project_id, *, parts, workspace, model, mcp_url, tui_bin,
                api_key, cost_script=None, skip_relink=False, phases=None,
                include_glossary=False):
    """Run one project's phases. Callers already checked the model and MCP."""
    del api_key
    workspace = str(Path(workspace).resolve())
    progress(f'PROJECT   {project_id}')
    progress(f'PARTS     {parts}')
    phase_groups = [dict(ph, domains=list(ph['domains'])) for ph in PHASE_GROUPS]
    if include_glossary:
        phase_groups[1]['domains'].append('glossary_term')
    selected_phases = {int(n) for n in phases} if phases else None
    total_domains = sum(len(ph['domains']) for ph in phase_groups)
    progress(f'DOMAINS   {total_domains} across {len(phase_groups)} phases')
    if selected_phases:
        progress(f'SELECTED  phases {sorted(selected_phases)}')

    unavailable = set()
    all_results = {}
    started_at = time.time()
    for index, phase in enumerate(phase_groups, 1):
        if selected_phases and index not in selected_phases:
            progress(f'\nSKIP {phase["name"]} (not in --phases)')
            continue
        results = run_phase(
            phase, project_id, workspace, model, mcp_url,
            tui_bin, unavailable, cost_script, parts,
        )
        all_results.update(results)

    full_run = selected_phases is None or selected_phases == {1, 2, 3}
    run_relink = not skip_relink and full_run
    published = [d for d, row in all_results.items()
                 if row.get('status') == 'completed']
    relink_state = 'skipped'
    if run_relink and published:
        if relink_or_continue(
                project_id, workspace, model, tui_bin, cost_script):
            relink_state = 'done'
        else:
            relink_state = 'failed'
            all_results['_relink'] = {
                'status': 'failed',
                'error': f'relink failed after {DOMAIN_RETRIES} retries',
            }
    elif skip_relink:
        progress('\nSKIP RELINK (--skip-relink)')
    elif not published:
        progress('SKIP RELINK: no published domains')
    else:
        progress('\nSKIP RELINK (--phases subset)')

    elapsed = int(time.time() - started_at)
    completed = [d for d, row in all_results.items()
                 if row.get('status') == 'completed']
    failed = [d for d, row in all_results.items()
              if row.get('status') == 'failed']
    progress(f'\n{"=" * 60}')
    progress(f'SUMMARY: {len(completed)} completed, {len(failed)} failed,'
             f' {elapsed}s elapsed')
    for domain in completed:
        items = all_results[domain].get('items', '?')
        progress(f'  OK   {domain} ({items} items)')
    for domain in failed:
        progress(f'  FAIL {domain}: {all_results[domain].get("error", "unknown")}')
    progress('=' * 60)
    return {
        'project_id': project_id,
        'status': 'completed' if not failed else 'completed_with_gaps',
        'elapsed_seconds': elapsed,
        'domains': {k: v for k, v in all_results.items()
                    if not str(k).startswith('_')},
        'completed': completed,
        'failed': failed,
        'unavailable': sorted(unavailable),
        'published': published,
        'relink': relink_state,
        'full_run': full_run,
    }


def run_application(application_id, *, workspace, model, mcp_url, tui_bin,
                    api_key, cost_script=None, skip_relink=False, phases=None,
                    include_glossary=False, runner=None, client_factory=None,
                    model_check=None, mcp_check=None):
    """Extract each project once. This does not start the FSD script.

    Projects run one after another. A failure is recorded and the next
    project still runs. The same project is not started again in this run.
    """
    application_id = (application_id or '').strip()
    if not application_id:
        raise RuntimeError('application_id is required')
    check_model = model_check or require_model
    check_mcp = mcp_check or require_mcp_ready
    run_one = runner or run_project
    progress(f'APPLICATION {application_id}')
    progress('MODEL CHECK  asking the TUI to accept the model')
    check_model(tui_bin, model)
    progress('MODEL CHECK  accepted')
    progress('MCP PROBE  checking required mcm_* tools')
    check_mcp(mcp_url, api_key, client_factory=client_factory)
    projects = list_application_projects(
        mcp_url, api_key, application_id, client_factory=client_factory)
    progress(f'PROJECTS  {len(projects)}')

    started_at = time.time()
    completed = []
    skipped = []
    failed = []
    for project in projects:
        project_id = project.get('project_id')
        problem = project.get('error')
        if problem:
            progress(f'PROJECT FAIL {project_id}: {problem}')
            failed.append({'project_id': project_id, 'error': problem})
            continue
        if read_project_publication(workspace, project_id):
            progress(f'PROJECT REUSE {project_id}')
            skipped.append(project_id)
            continue
        roster = fetch_project_roster(
            mcp_url, api_key, project_id, client_factory=client_factory)
        if roster:
            progress(f'  REMOTE CHECK {project_id}: '
                     f'{len(roster)}/{len(ALL_DOMAIN_KEYS)} domains in Neo4j')
            restored = restore_published_domains(
                mcp_url, api_key, project_id, workspace, roster,
                client_factory=client_factory)
            if len(restored) == len(ALL_DOMAIN_KEYS):
                prior = read_project_publication(workspace, project_id)
                if prior and prior.get('relink') == 'done':
                    progress(f'PROJECT REMOTE REUSE {project_id} '
                             f'(all domains published, relink done)')
                    atomic_write(
                        project_publication_path(workspace, project_id), {
                            'status': 'complete',
                            'project_id': project_id,
                            'published': restored,
                            'restored_from': 'neo4j',
                        })
                    completed.append(project_id)
                    continue
                progress(f'  ALL RESTORED {project_id} but relink '
                         f'unconfirmed — running project for relink')
            elif restored:
                progress(f'  PARTIAL RESTORE {project_id}: '
                         f'{len(restored)} domains restored, '
                         f'running remaining')
        try:
            outcome = run_one(
                project_id,
                parts=project['parts'],
                workspace=workspace,
                model=model,
                mcp_url=mcp_url,
                tui_bin=tui_bin,
                api_key=api_key,
                cost_script=cost_script,
                skip_relink=skip_relink,
                phases=phases,
                include_glossary=include_glossary,
            )
        except Exception as exc:
            progress(f'PROJECT FAIL {project_id}: {exc}')
            failed.append({'project_id': project_id, 'error': str(exc)})
            continue
        published, problem = project_outcome_ok(outcome)
        if published:
            atomic_write(project_publication_path(workspace, project_id), {
                'status': 'complete',
                'project_id': project_id,
                'published': published,
                'relink': outcome.get('relink', 'unknown'),
            })
            completed.append(project_id)
            continue
        # A requested phase slice can finish without marking the project done.
        if (isinstance(outcome, dict)
                and outcome.get('status') == 'completed'
                and outcome.get('full_run') is False
                and isinstance(outcome.get('published'), list)
                and outcome.get('published')):
            progress(f'PROJECT SLICE {project_id}')
            completed.append(project_id)
            continue
        progress(f'PROJECT FAIL {project_id}: {problem}')
        failed.append({'project_id': project_id, 'error': problem})

    result = {
        'application_id': application_id,
        'status': 'completed' if not failed else 'completed_with_gaps',
        'elapsed_seconds': int(time.time() - started_at),
        'completed': completed,
        'skipped': skipped,
        'failed': failed,
    }
    progress(f'APPLICATION DONE {result["status"]}: '
             f'{len(completed)} completed, {len(skipped)} reused, '
             f'{len(failed)} failed')
    return result, (1 if failed else 0)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser(
        description='Parallel domain extraction - '
                    'phase-grouped domains, no review gate',
    )
    p.add_argument('assignments', nargs='*',
                   help='project_id=UUID or application_id=ID')
    p.add_argument('--project-id')
    p.add_argument('--application-id')
    p.add_argument('--model',
                   default=os.getenv('EXTRACT_MODEL')
                   or os.getenv('FSD_MODEL'))
    p.add_argument('--workspace', default=str(Path.cwd()))
    p.add_argument('--mcp-url',
                   default=(os.getenv('MCP_URL')
                            or os.getenv('AI_GATEWAY_URL')
                            or 'http://127.0.0.1:8000'))
    p.add_argument('--tui-bin', default='legacyleap-tui')
    p.add_argument('--include-glossary', action='store_true',
                   help='Include glossary_term in Phase 2')
    p.add_argument('--skip-relink', action='store_true',
                   help='Skip Phase 4 final domain=all relink')
    p.add_argument('--phases', type=str, default=None,
                   help='Comma-separated phase numbers to run (e.g. 1,2)')
    p.add_argument('--cost-script',
                   default=os.getenv('EXTRACT_COST_SCRIPT'))

    a = p.parse_args()

    for val in a.assignments:
        key, sep, v = val.partition('=')
        if key == 'project_id' and sep and not a.project_id:
            a.project_id = v
        elif key == 'application_id' and sep and not a.application_id:
            a.application_id = v

    if not a.model:
        p.error('model is required (--model MODEL or set EXTRACT_MODEL)')
    try:
        scope = resolve_invocation(a.project_id, a.application_id)
    except RuntimeError as exc:
        p.error(str(exc))
    if scope['kind'] == 'project':
        try:
            uuid.UUID(scope['project_id'])
        except ValueError:
            p.error('project_id must be a valid UUID')

    a.mcp_url = a.mcp_url.rstrip('/')
    if not a.mcp_url.endswith('/mcp'):
        a.mcp_url += '/mcp'
    a.mcp_url += '/'

    workspace = Path(a.workspace).resolve()
    require(
        (workspace / '.legacyleap').is_dir()
        and (workspace / 'legacyleap.json').is_file(),
        'Run from an installed Leap workspace '
        'with .legacyleap/ and legacyleap.json',
    )

    require(
        (BASE / 'extract-orchestrate.sh').is_file(),
        f'extract-orchestrate.sh not found in {BASE}',
    )
    require(
        (BASE / 'registry.json').is_file(),
        f'registry.json not found in {BASE}',
    )

    if a.cost_script:
        require(Path(a.cost_script).is_file(),
                f'Cost script not found: {a.cost_script}')

    selected_phases = None
    if a.phases:
        try:
            selected_phases = {int(x) for x in a.phases.split(',')}
            require(all(1 <= n <= 3 for n in selected_phases),
                    'Phase numbers must be 1, 2, or 3')
        except ValueError:
            p.error('--phases must be comma-separated integers (e.g. 1,2)')

    api_key = (os.getenv('MCP_API_KEY')
               or os.getenv('AI_GATEWAY_API_KEY')
               or 'local-dev-key')
    phase_numbers = sorted(selected_phases) if selected_phases else None
    progress(f'MODEL     {a.model}')
    progress(f'WORKSPACE {workspace}')
    progress(f'MCP       {a.mcp_url}')

    if scope['kind'] == 'application':
        result, code = run_application(
            scope['application_id'],
            workspace=str(workspace),
            model=a.model,
            mcp_url=a.mcp_url,
            tui_bin=a.tui_bin,
            api_key=api_key,
            cost_script=a.cost_script,
            skip_relink=a.skip_relink,
            phases=phase_numbers,
            include_glossary=a.include_glossary,
        )
        print(json.dumps(result, indent=2))
        return code

    progress('MODEL CHECK  asking the TUI to accept the model')
    require_model(a.tui_bin, a.model)
    progress('MODEL CHECK  accepted')
    progress('MCP PROBE  checking required mcm_* tools')
    require_mcp_ready(a.mcp_url, api_key)
    parts = require_project_ready(a.mcp_url, api_key, scope['project_id'])
    progress(f'MCP PROBE  ready ({parts} Parts)')
    outcome = run_project(
        scope['project_id'],
        parts=parts,
        workspace=str(workspace),
        model=a.model,
        mcp_url=a.mcp_url,
        tui_bin=a.tui_bin,
        api_key=api_key,
        cost_script=a.cost_script,
        skip_relink=a.skip_relink,
        phases=phase_numbers,
        include_glossary=a.include_glossary,
    )
    print(json.dumps(outcome, indent=2))
    return 1 if outcome['failed'] else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        sys.exit(1)
PARALLEL_PYTHON
