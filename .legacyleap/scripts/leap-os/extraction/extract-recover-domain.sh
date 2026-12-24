#!/usr/bin/env bash
# Recover one unpublished domain into a new generation. The source checkpoint is read-only.
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 - "$script_dir" "$@" <<'RECOVERY_PYTHON'
"""Explicit domain recovery. Does not resume or rewrite a completed extraction generation."""
import argparse, fcntl, hashlib, json, os, sys, uuid
from pathlib import Path
BASE = Path(sys.argv.pop(1))
def load_script(name, marker):
    import types
    saved = sys.argv[:]
    sys.argv = [sys.argv[0] if sys.argv else 'recover', str(BASE)]
    try:
        module = types.ModuleType('recover_' + marker.lower())
        text = (BASE / name).read_text()
        body = text.split("<<'" + marker + "'\n", 1)[1].rsplit('\n' + marker, 1)[0]
        exec(compile(body, str(BASE / name), 'exec'), module.__dict__)
    finally:
        sys.argv = saved
    return module
orc = load_script('extract-orchestrate.sh', 'ORCHESTRATION_PYTHON')
project = load_script('extract-project.sh', 'PROJECT_PYTHON')

def read(path):
    return json.loads(Path(path).read_text())
def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def emit(payload, code=0):
    print(json.dumps(payload, sort_keys=True))
    return code
def domain_root(from_run):
    path = Path(from_run).resolve()
    orc.require(path.name == 'run.json' and path.parent.name == '.orchestration', 'from-run must be a domain checkpoint run.json')
    return path.parent.parent
def generation_paths(generation):
    root = Path(generation).resolve()
    return root, root / 'recovery.json', root / 'plan.json', root / 'review-workspace'
def installed_workspace(args):
    path = Path(args.workspace).resolve()
    orc.require((path / '.legacyleap').is_dir() and (path / 'legacyleap.json').is_file(), 'Recovery requires an installed Leap workspace')
    return path
def refuse_scanned(generation, source):
    root = domain_root(source)
    gen = Path(generation).resolve()
    banned = [root / 'batches', root / '.orchestration']
    orc.require(all(gen != path and path not in gen.parents for path in banned), 'Recovery generation must not be inside the source domain output')
def lock(generation):
    path = Path(generation).resolve() / '.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open('a')
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise orc.GateError('Another recovery holds the generation lock')
    return handle
def load_state(path):
    orc.require(path.is_file(), 'Recovery generation is not prepared')
    return read(path)
def save_state(path, state):
    orc.d.atomic_write(path, state)
def checkpoint_ok(state, args):
    path = Path(args.from_run).resolve()
    orc.require(digest(path) == state['from_run_sha256'], 'Source checkpoint changed after recovery prepare')
    body = read(path)
    orc.require(body.get('project_id') == args.project_id and body.get('domain_key') == args.domain, 'Source checkpoint scope does not match this recovery')
    return body
def bound_checkpoint(state):
    bound = state.get('bound')
    checkpoint = bound.get('checkpoint') if isinstance(bound, dict) else None
    if not isinstance(checkpoint, dict) or not checkpoint.get('path') or not checkpoint.get('sha256'):
        raise orc.GateError('Project checkpoint was not bound at prepare')
    return checkpoint
def check_bound(state, args):
    bound = state.get('bound')
    orc.require(isinstance(bound, dict), 'Project checkpoint was not bound at prepare')
    orc.require(Path(args.workspace).resolve() == Path(bound['workspace']), 'Recovery workspace changed')
    orc.require(args.mcp_url == bound['mcp_url'], 'Recovery endpoint changed')
    if args.model and bound.get('model'):
        orc.require(args.model == bound['model'], 'Recovery model changed')
    checkpoint = bound_checkpoint(state)
    orc.require(args.project_checkpoint, 'Supply the project checkpoint bound at prepare')
    path = Path(args.project_checkpoint).resolve()
    orc.require(str(path) == checkpoint['path'] and digest(path) == checkpoint['sha256'], 'Project checkpoint changed')
    for row in bound['drafts']:
        source = domain_root(state['from_run']) / 'batches' / row['name']
        orc.require(source.is_file() and digest(source) == row['sha256'], 'Source draft changed after recovery prepare')
    for row in bound.get('prior_ledgers', []):
        source = Path(row['path'])
        orc.require(source.is_file() and digest(source) == row['sha256'], 'Consumed source ledger changed after recovery prepare')
    config = Path(bound['workspace']) / 'legacyleap.json'
    orc.require(digest(config) == bound['config_sha256'], 'Installed workspace configuration changed')
    link = Path(state['generation']) / 'review-workspace' / 'legacyleap.json'
    orc.require(link.is_symlink() and link.resolve() == config.resolve(), 'Recovery workspace provisioning changed')
    return bound
def prior_ledgers(root):
    work = root / '.orchestration'
    rows = []
    for path in sorted(work.glob('*.review-ledger.json')):
        body = read(path)
        reads = body.get('source_reads_attempted', 0)
        models = body.get('model_invocations_attempted', 0)
        orc.require(type(reads) is int and reads >= 0 and type(models) is int and models >= 0, 'Review ledger count is invalid')
        rows.append({'path': str(path), 'sha256': digest(path), 'kind': 'review', 'source_reads_attempted': reads, 'model_invocations_attempted': models, 'model_calls': 0})
    for path in sorted(work.glob('*.correction-ledger.json')):
        body = read(path)
        models = body.get('model_calls', 0)
        orc.require(type(models) is int and models >= 0, 'Correction ledger count is invalid')
        rows.append({'path': str(path), 'sha256': digest(path), 'kind': 'correction', 'source_reads_attempted': 0, 'model_invocations_attempted': 0, 'model_calls': models})
    return rows
def prior_totals(rows):
    return sum(row['source_reads_attempted'] for row in rows), sum(row['model_invocations_attempted'] + row['model_calls'] for row in rows)
def cumulative(state):
    prior = state['prior']
    recovery = state['recovery']
    return {'prior_source_reads': prior['source_reads'], 'recovery_source_reads': recovery['source_reads'], 'prior_model_calls': prior['model_calls'], 'recovery_model_calls': recovery['model_calls'], 'source_reads': prior['source_reads'] + recovery['source_reads'], 'model_calls': prior['model_calls'] + recovery['model_calls']}
def summary(state, stage, next_action, backend_writes):
    payload = {'stage': stage, 'project_id': state['project_id'], 'domain': state['domain'], 'accepted_count': state.get('accepted_count', 0), 'unpublished_count': state.get('unpublished_count', 0), 'cumulative_calls': cumulative(state), 'next_action': next_action, 'backend_writes': backend_writes, 'generation': state['generation']}
    if state.get('blocked_batches'):
        payload['blocked_batches'] = state['blocked_batches']
    return payload
def drafts(root):
    folder = root / 'batches'
    return [path for path in sorted(folder.glob('*.json')) if path.is_file()] if folder.is_dir() else []
def candidate_rows(data):
    parts = {}
    for item in data.get('items', []):
        for ev in item.get('evidence', []):
            parts[ev['part_id']] = {'id': ev['part_id'], 'name': ev['part_name'], 'file_path': ev['file_path']}
    for row in data.get('rejected', []):
        parts.setdefault(row['candidate_id'], {'id': row['candidate_id'], 'name': '', 'file_path': ''})
    return list(parts.values())
def duplicate_keys(paths):
    seen = {}
    for path in paths:
        for item in read(path).get('items', []):
            key = item.get('item_key')
            orc.require(key not in seen, 'Duplicate draft item key: ' + str(key))
            seen[key] = str(path)
    return len(seen)
def fetch_roster(project_id, mcp_url, timeout):
    key = os.getenv('MCP_API_KEY') or os.getenv('AI_GATEWAY_API_KEY') or 'local-dev-key'
    client = orc.d.Client(mcp_url, key, timeout)
    names = client.connect()
    result = client.call(orc.d.resolve_tool(names, 'mcm_list_application_domains'), {'project_id': project_id})
    orc.require(isinstance(result.get('domains'), list), 'Domain roster is not a list')
    return result
def roster_count(roster, domain):
    for row in roster.get('domains', []):
        if row.get('domain_key') == domain:
            count = row.get('record_count', row.get('item_count', 0))
            orc.require(type(count) is int and count >= 0, 'Domain roster count is invalid')
            return count
    return 0
def workspace_for(generation, project_id, domain):
    return generation_paths(generation)[3] / '.legacyleap' / 'extraction' / 'output' / project_id / domain
def runner_for(args, generation):
    ws = generation_paths(generation)[3]
    ns = argparse.Namespace(project_id=args.project_id, domain=args.domain, workspace=str(ws), model=args.model, mcp_url=args.mcp_url, timeout=args.timeout, tui_bin='legacyleap-tui', resume=False, retry_failed=False, allow_partial=True, stop_after='plan')
    runner = orc.Runner(ns)
    root = workspace_for(generation, args.project_id, args.domain)
    runner.root = root
    runner.work = root / '.orchestration'
    runner.state_path = runner.work / 'run.json'
    runner.state = read(runner.state_path)
    return runner
def generation_spend(runner):
    reads = models = 0
    for path in runner.work.glob('*.review-ledger.json'):
        body = read(path)
        reads += body.get('source_reads_attempted', 0)
        models += body.get('model_invocations_attempted', 0)
    for path in runner.work.glob('*.correction-ledger.json'):
        models += read(path).get('model_calls', 0)
    return reads, models
def snapshot_spend(state, state_path, runner, batches):
    reads, models = generation_spend(runner)
    accepted = unpublished = 0
    seen = set()
    for batch in batches:
        bid = batch['batch_id']
        seen.add(bid)
        current = runner.root / 'batches' / (bid + '.json')
        original = runner.work / (bid + '.original.json')
        archived = runner.work / 'unreviewed' / (bid + '.json')
        if original.is_file() and current.is_file():
            kept = len(read(current).get('items', []))
            total = len(read(original).get('items', []))
            accepted += kept
            unpublished += total - kept
        elif archived.is_file():
            unpublished += len(read(archived).get('items', []))
        elif current.is_file():
            unpublished += len(read(current).get('items', []))
    folder = runner.work / 'unreviewed'
    if folder.is_dir():
        for path in folder.glob('*.json'):
            if path.stem not in seen:
                unpublished += len(read(path).get('items', []))
    state['recovery'].update(source_reads=reads, model_calls=models)
    state.update(accepted_count=accepted, unpublished_count=unpublished)
    save_state(state_path, state)
def batch_selected(runner, batch_id):
    work = runner.work
    return (work / (batch_id + '.review.json')).is_file() and (work / (batch_id + '.original.json')).is_file() and (work / (batch_id + '.accepted.json')).is_file()
def publication_dataset(runner):
    items = []
    for batch in read(runner.work / 'batches.json'):
        if not (runner.work / (batch['batch_id'] + '.accepted.json')).is_file():
            continue
        items.extend(read(runner.root / 'batches' / (batch['batch_id'] + '.json')).get('items', []))
    return {'project_id': runner.a.project_id, 'domain_key': runner.a.domain, 'items': items}
def archive_blocked(runner, state):
    blocked = {row['batch_id'] for row in state.get('blocked_batches', [])}
    if not blocked:
        return
    specs = read(runner.work / 'batches.json')
    kept = []
    folder = runner.work / 'unreviewed'
    for spec in specs:
        bid = spec['batch_id']
        path = runner.root / 'batches' / (bid + '.json')
        if bid not in blocked:
            kept.append(spec)
            continue
        if path.is_file():
            folder.mkdir(parents=True, exist_ok=True)
            dest = folder / (bid + '.json')
            if not dest.exists():
                dest.write_bytes(path.read_bytes())
            path.unlink()
    orc.d.atomic_write(runner.work / 'batches.json', kept)
def mark_published(runner):
    runner.state.setdefault('stages', {}).setdefault('publish', {})['status'] = 'complete'
    runner.save()
def prepare(args):
    source = Path(args.from_run).resolve()
    refuse_scanned(args.generation, source)
    body = read(source)
    orc.require(body.get('project_id') == args.project_id, 'Source checkpoint project does not match --project-id')
    orc.require(body.get('domain_key') == args.domain, 'Source checkpoint domain does not match --domain')
    orc.require(body.get('status') != 'running', 'Source run is still running; recovery will not attach to it')
    orc.require(body.get('stages', {}).get('publish', {}).get('status') != 'complete', 'Source domain publication is already complete')
    orc.require(args.project_checkpoint, 'Prepare requires --project-checkpoint')
    checkpoint_path = Path(args.project_checkpoint).resolve()
    orc.require(checkpoint_path.is_file(), 'Project checkpoint does not exist')
    orc.require(read(checkpoint_path).get('project_id') == args.project_id, 'Project checkpoint scope mismatch')
    installed = installed_workspace(args)
    root = domain_root(source)
    files = drafts(root)
    orc.require(files, 'Recovery requires saved drafts')
    total = duplicate_keys(files)
    held = lock(args.generation)
    try:
        gen, state_path, plan_path, review_ws = generation_paths(args.generation)
        if state_path.is_file():
            state = load_state(state_path)
            orc.require(state['from_run_sha256'] == digest(source) and state['project_id'] == args.project_id and state['domain'] == args.domain, 'Existing generation belongs to a different recovery')
            check_bound(state, args)
            return emit(summary(state, 'prepare', state['next_action'], False))
        roster = fetch_roster(args.project_id, args.mcp_url, args.timeout)
        existing = roster_count(roster, args.domain)
        ledgers = prior_ledgers(root)
        prior_reads, prior_models = prior_totals(ledgers)
        previous = os.getcwd()
        os.chdir(installed)
        try:
            prepared = argparse.Namespace(manifest=None, output=str(gen), include_glossary=False)
            project.prepare_workspace(prepared)
        finally:
            os.chdir(previous)
        project.provision_linked_workspace(installed, review_ws)
        manifest = read(gen / 'manifest.json')
        orc.require(args.domain in manifest['domains'], 'Recovery domain is not in the prepared project manifest')
        manifest['domains'][args.domain]['workspace'] = str(review_ws)
        orc.d.atomic_write(gen / 'manifest.json', manifest)
        target = workspace_for(gen, args.project_id, args.domain)
        (target / 'batches').mkdir(parents=True)
        (target / '.orchestration').mkdir(parents=True)
        copied = []
        for path in files:
            dest = target / 'batches' / path.name
            dest.write_bytes(path.read_bytes())
            orc.require(dest.read_bytes() == path.read_bytes(), 'Draft copy changed bytes')
            copied.append({'name': path.name, 'sha256': digest(path)})
        prior_dir = gen / 'prior-ledgers'
        prior_dir.mkdir()
        for row in ledgers:
            dest = prior_dir / Path(row['path']).name
            dest.write_bytes(Path(row['path']).read_bytes())
        preflight = root / '.orchestration' / 'preflight.json'
        if preflight.is_file():
            (target / '.orchestration' / 'preflight.json').write_bytes(preflight.read_bytes())
        else:
            orc.d.atomic_write(target / '.orchestration' / 'preflight.json', {'actor_keys': [], 'prerequisites': {}, 'technical_context': []})
        batches = []
        for path in files:
            data = read(path)
            batches.append({'batch_id': data['batch_id'], 'candidates': candidate_rows(data)})
        orc.d.atomic_write(target / '.orchestration' / 'batches.json', batches)
        orc.d.atomic_write(target / '.orchestration' / 'run.json', {'run_id': str(uuid.uuid4()), 'project_id': args.project_id, 'domain_key': args.domain, 'model': args.model or '', 'mcp_url': args.mcp_url, 'stages': {}, 'status': 'prepared'})
        checkpoint = {'path': str(checkpoint_path), 'sha256': digest(checkpoint_path)}
        bound = {'workspace': str(installed), 'review_workspace': str(review_ws), 'link_workspace': str(Path(manifest['link_workspace']).resolve()), 'mcp_url': args.mcp_url, 'model': args.model or None, 'config_sha256': digest(installed / 'legacyleap.json'), 'checkpoint': checkpoint, 'drafts': copied, 'prior_ledgers': ledgers}
        plan = {'version': 1, 'project_id': args.project_id, 'domain': args.domain, 'from_run': str(source), 'from_run_sha256': digest(source), 'drafts': copied, 'draft_items': total, 'prior_ledgers': ledgers, 'target_record_count': existing, 'publish_requires_reconcile': existing > 0, 'source_cache_present': any((root / '.orchestration' / 'review').glob('**/source-cache/*.json')), 'checkpoint': checkpoint, 'bound': bound}
        state = {'version': 1, 'project_id': args.project_id, 'domain': args.domain, 'generation': str(gen), 'from_run': str(source), 'from_run_sha256': digest(source), 'stage': 'prepared', 'next_action': 'review', 'accepted_count': 0, 'unpublished_count': total, 'prior': {'source_reads': prior_reads, 'model_calls': prior_models}, 'recovery': {'source_reads': 0, 'model_calls': 0, 'source_allowance': None, 'model_allowance': None, 'batch_caps': {}}, 'backend_writes': False, 'publish_requires_reconcile': existing > 0, 'blocked_batches': [], 'bound': bound}
        orc.d.atomic_write(plan_path, plan)
        save_state(state_path, state)
        return emit(summary(state, 'prepare', 'review', False))
    finally:
        held.close()
def review(args):
    orc.require(type(args.recovery_source_reads) is int and args.recovery_source_reads >= 0, 'Review requires --recovery-source-reads')
    orc.require(type(args.recovery_model_calls) is int and args.recovery_model_calls >= 0, 'Review requires --recovery-model-calls')
    orc.require(args.model, 'Review requires --model')
    gen, state_path, _plan, _ws = generation_paths(args.generation)
    held = lock(gen)
    try:
        state = load_state(state_path)
        checkpoint_ok(state, args)
        check_bound(state, args)
        if not state['bound'].get('model'):
            state['bound']['model'] = args.model
            save_state(state_path, state)
        orc.require(args.model == state['bound']['model'], 'Recovery model changed')
        if state['stage'] in ('reviewed', 'published', 'relinked', 'empty'):
            return emit(summary(state, 'review', state['next_action'], False))
        runner = runner_for(args, gen)
        allowance = state['recovery']
        if allowance['source_allowance'] is None:
            allowance.update(source_allowance=args.recovery_source_reads, model_allowance=args.recovery_model_calls)
        else:
            orc.require(allowance['source_allowance'] == args.recovery_source_reads and allowance['model_allowance'] == args.recovery_model_calls, 'Recovery allowance changed')
        base_groups = read(BASE / 'registry.json')['execution']['claim_review']['max_review_groups_per_batch']
        state['stage'] = 'review_started'
        save_state(state_path, state)
        batches = read(runner.work / 'batches.json')
        runner.state.setdefault('stages', {})
        blocked = {row['batch_id'] for row in state.get('blocked_batches', [])}
        try:
            for batch in batches:
                bid = batch['batch_id']
                if batch_selected(runner, bid) or bid in blocked:
                    continue
                caps = allowance.setdefault('batch_caps', {})
                if bid not in caps:
                    spent_reads, spent_models = generation_spend(runner)
                    caps[bid] = {'reads': max(0, allowance['source_allowance'] - spent_reads), 'models': max(0, allowance['model_allowance'] - spent_models)}
                    save_state(state_path, state)
                claim = runner.registry['execution']['claim_review']
                claim['max_source_reads_per_batch'] = caps[bid]['reads']
                claim['max_review_model_calls_per_batch'] = caps[bid]['models']
                claim['max_review_groups_per_batch'] = min(base_groups, caps[bid]['models'])
                runner.state['stages'].setdefault(bid, {'status': 'complete', 'artifacts': {}})
                before = digest(domain_root(args.from_run) / 'batches' / (bid + '.json'))
                try:
                    runner.review(batch)
                    runner.select_reviewed(batch)
                    orc.require(digest(domain_root(args.from_run) / 'batches' / (bid + '.json')) == before, 'Recovery changed a source draft')
                except orc.ReviewCapacityError as exc:
                    if bid not in blocked:
                        state.setdefault('blocked_batches', []).append({'batch_id': bid, 'reason': str(exc)})
                        blocked.add(bid)
                finally:
                    snapshot_spend(state, state_path, runner, batches)
            archive_blocked(runner, state)
            runner.reconcile_domain_dependencies()
            snapshot_spend(state, state_path, runner, batches)
        except Exception:
            snapshot_spend(state, state_path, runner, batches)
            raise
        accepted = state['accepted_count']
        state.update(stage='empty' if accepted == 0 else 'reviewed', next_action='stop' if accepted == 0 else 'publish')
        save_state(state_path, state)
        for copied in (gen / 'prior-ledgers').glob('*.json'):
            source_name = domain_root(args.from_run) / '.orchestration' / copied.name
            orc.require(source_name.read_bytes() == copied.read_bytes(), 'Recovery changed a consumed source ledger')
        return emit(summary(state, 'review', state['next_action'], False), 2 if accepted == 0 else 0)
    finally:
        held.close()
def publish(args):
    orc.require(args.model, 'Publish requires --model')
    gen, state_path, _plan, _ws = generation_paths(args.generation)
    held = lock(gen)
    try:
        state = load_state(state_path)
        checkpoint_ok(state, args)
        check_bound(state, args)
        orc.require(args.model == state['bound'].get('model'), 'Recovery model changed')
        if state['stage'] == 'empty' or (state.get('accepted_count', 0) == 0 and state['stage'] != 'published'):
            orc.require(not (gen / 'publication-receipt.json').exists(), 'Empty recovery must not record a published domain')
            state['next_action'] = 'stop'
            save_state(state_path, state)
            return emit(summary(state, 'publish', 'stop', False), 2)
        orc.require(state['stage'] in ('reviewed', 'published', 'vector_unverified', 'publish_vector_incomplete', 'publish_incomplete'), 'Publish requires a finished recovery review')
        receipt_path = gen / 'publication-receipt.json'
        intent_path = gen / 'publish-intent.json'
        if receipt_path.is_file():
            receipt = read(receipt_path)
            if receipt.get('status') == 'complete' and state['stage'] == 'published':
                return emit(summary(state, 'publish', state['next_action'], False))
            if receipt.get('status') == 'vector_incomplete':
                state['next_action'] = 'vector_repair_not_available_through_scan_extend'
                save_state(state_path, state)
                return emit(summary(state, 'publish', state['next_action'], False), 2)
            if receipt.get('status') == 'vector_unverified':
                state['next_action'] = 'vector_readback_unverified'
                save_state(state_path, state)
                return emit(summary(state, 'publish', state['next_action'], False), 2)
            raise orc.GateError('Publication result is incomplete; scan_extend will not be repeated')
        if intent_path.is_file() and read(intent_path).get('status') == 'calling':
            raise orc.GateError('Publication result is unknown; scan_extend will not be repeated')
        roster = fetch_roster(args.project_id, args.mcp_url, args.timeout)
        existing = roster_count(roster, args.domain)
        runner = runner_for(args, gen)
        if existing and not args.reconcile:
            raise orc.GateError('Target domain already has records; refusing implicit overwrite')
        if existing and args.reconcile:
            found = fetch_readback(args.project_id, [args.domain], args.mcp_url, args.timeout)[args.domain]
            if not isinstance(found, dict) or not isinstance(found.get('records'), list):
                raise orc.GateError('Existing target readback is not a supported record set; refusing overwrite')
            orc.require(found.get('has_more') is not True, 'Readback exceeds supported page bound; refusing overwrite')
            expected = publication_dataset(runner)
            bundle = {'records_by_category': [{'records': found['records']}]}
            try:
                project.exact_records(expected, bundle)
            except project.m.GateError as exc:
                raise orc.GateError('Existing target records differ from this generation; refusing overwrite') from exc
            verified = found.get('vector_verified') is True
            receipt = {'status': 'complete' if verified else 'vector_unverified', 'graph': {'matched': True, 'items': len(expected['items'])}, 'vector': {'verified': verified, 'reason': found.get('vector_reason')}, 'scan_extend_calls': 0, 'already_present': True, 'backend_writes': False}
            orc.d.atomic_write(receipt_path, receipt)
            if not verified:
                state.update(stage='vector_unverified', next_action='vector_readback_unverified', backend_writes=False)
                save_state(state_path, state)
                return emit(summary(state, 'publish', state['next_action'], False), 2)
            mark_published(runner)
            state.update(stage='published', next_action='relink', backend_writes=False)
            save_state(state_path, state)
            return emit(summary(state, 'publish', 'relink', False))
        runner.state.setdefault('stages', {})
        freshness = {'source_reads': 0}
        for batch in read(runner.work / 'batches.json'):
            if not (runner.work / (batch['batch_id'] + '.accepted.json')).is_file():
                continue
            runner.require_review(batch)
            packet = read(runner.work / (batch['batch_id'] + '.review-input.json'))
            for context in packet.get('source_context', {}).values():
                current = runner.review_source(context['file_path'], context['start_line'], context['end_line'])
                orc.require(current.splitlines() == str(context['content']).splitlines(), 'Reviewed source changed before recovery publication')
                freshness['source_reads'] += 1
        orc.d.atomic_write(gen / 'publication-freshness-ledger.json', freshness)
        expected = publication_dataset(runner)['items']
        orc.require(len(expected) == len({item['item_key'] for item in expected}) == state['accepted_count'], 'Accepted recovery keys changed before publication')
        orc.d.atomic_write(intent_path, {'status': 'intended', 'item_keys': [item['item_key'] for item in expected], 'backend_writes': False})
        if not (runner.root / 'items.json').is_file():
            runner.consolidate()
        intent = read(intent_path)
        intent['status'] = 'calling'
        orc.d.atomic_write(intent_path, intent)
        events = runner.ask('extend-meta-model', f'project_id={args.project_id} domain={args.domain}. Call scan_extend exactly once with these arguments. Return its output unchanged.', 'recover-publish', 600)
        row = orc.tool_result(events, 'scan_extend', args.project_id, args.domain)
        orc.d.atomic_write(gen / 'publication-response.json', row)
        try:
            orc.publication_result(row, len(expected))
        except orc.GateError as exc:
            status = 'vector_incomplete' if row.get('items_upserted') == len(expected) and (row.get('vectors_error') or row.get('vectors_upserted') != len(expected)) else 'incomplete'
            orc.d.atomic_write(receipt_path, {'status': status, 'graph': {'items_upserted': row.get('items_upserted'), 'items_skipped': row.get('items_skipped')}, 'vector': {'vectors_upserted': row.get('vectors_upserted'), 'vectors_error': row.get('vectors_error')}, 'scan_extend_calls': 1, 'error': str(exc)})
            state.update(stage='publish_' + status, next_action='vector_repair_not_available_through_scan_extend' if status == 'vector_incomplete' else 'stop', backend_writes=True)
            save_state(state_path, state)
            return emit(summary(state, 'publish', state['next_action'], True), 2)
        orc.d.atomic_write(receipt_path, {'status': 'complete', 'graph': {'items_upserted': row.get('items_upserted'), 'items_skipped': row.get('items_skipped')}, 'vector': {'vectors_upserted': row.get('vectors_upserted'), 'vectors_error': row.get('vectors_error')}, 'scan_extend_calls': 1})
        mark_published(runner)
        state.update(stage='published', next_action='relink', backend_writes=True)
        save_state(state_path, state)
        return emit(summary(state, 'publish', 'relink', True))
    finally:
        held.close()
def previously_published(args):
    root = domain_root(args.from_run).parent
    rows = []
    for child in sorted(root.iterdir()) if root.is_dir() else []:
        items = child / 'items.json'
        if child.name == args.domain or not items.is_file():
            continue
        rows.append({'domain': child.name, 'items': items, 'sha256': digest(items)})
    return rows
def relink_project(args, gen, active):
    manifest = read(gen / 'manifest.json')
    output = gen / 'relink-run'
    output.mkdir(parents=True, exist_ok=True)
    ns = argparse.Namespace(project_id=args.project_id, model=args.model, manifest=str(gen / 'manifest.json'), output=str(output), mcp_url=args.mcp_url, include_glossary=False, cost_script=None)
    existing = output / 'project-run.json'
    if not existing.is_file():
        order = project.ordered_domains(read(BASE / 'registry.json'), False)
        domains = {domain: {'status': 'unavailable'} for domain in order if domain not in active}
        orc.d.atomic_write(existing, {'project_id': args.project_id, 'model': args.model, 'domains': domains, 'status': 'running', 'sessions_costed': []})
    proj = project.Project(ns)
    if not proj.state.get('link'):
        for domain in active:
            workspace = manifest['domains'][domain]['workspace']
            proj.state['domains'][domain] = {'status': 'verified', 'workspace': workspace, 'verification': proj.verify(domain, workspace)}
        proj.save()
    proj.link()
    return proj
def relink(args):
    orc.require(args.model, 'Relink requires --model')
    gen, state_path, _plan, _ws = generation_paths(args.generation)
    held = lock(gen)
    try:
        state = load_state(state_path)
        checkpoint_ok(state, args)
        check_bound(state, args)
        orc.require(args.model == state['bound'].get('model'), 'Recovery model changed')
        receipt_path = gen / 'link-receipt.json'
        if receipt_path.is_file() and read(receipt_path).get('status') != 'complete':
            raise orc.GateError('Relink outcome requires reconciliation; it will not be replayed')
        if state['stage'] == 'relinked':
            orc.require(receipt_path.is_file() and read(receipt_path).get('status') == 'complete', 'Relink receipt is missing')
        else:
            orc.require(state['stage'] == 'published', 'Relink requires a completed recovery publication')
        manifest = read(gen / 'manifest.json')
        link_output = Path(manifest['link_workspace']).resolve()
        orc.require(link_output == Path(state['bound']['link_workspace']).resolve(), 'Link workspace changed after prepare')
        if args.link_output:
            orc.require(Path(args.link_output).resolve() == link_output, 'Relink uses the prepared link workspace')
        source_root = domain_root(args.from_run)
        orc.require(source_root not in link_output.parents and link_output != source_root, 'Relink output must not replace the source domain')
        recorded = read(bound_checkpoint(state)['path']).get('link', {}).get('workspace')
        orc.require(not recorded or Path(recorded).resolve() != link_output, 'Relink output must not replace the verified link workspace')
        sources = previously_published(args)
        for row in sources:
            orc.require(row['domain'] in manifest['domains'], 'Previously published domain is not in the prepared manifest')
            installed_items = Path(manifest['domains'][row['domain']]['workspace']) / '.legacyleap' / 'extraction' / 'output' / args.project_id / row['domain'] / 'items.json'
            orc.require(installed_items.is_file() and digest(installed_items) == row['sha256'], 'Previously published records are not in the installed workspace')
        recovered_items = workspace_for(gen, args.project_id, args.domain) / 'items.json'
        orc.require(recovered_items.is_file(), 'Recovered domain has no consolidated records')
        fingerprint = [{'domain': row['domain'], 'sha256': row['sha256']} for row in sources]
        fingerprint.append({'domain': args.domain, 'sha256': digest(recovered_items)})
        if receipt_path.is_file():
            prior = read(receipt_path)
            orc.require(prior.get('inputs') == fingerprint and prior.get('status') == 'complete', 'Completed relink inputs changed')
            try:
                relink_project(args, gen, [row['domain'] for row in sources] + [args.domain])
            except project.m.GateError as exc:
                raise orc.GateError(str(exc)) from exc
            for row in sources:
                orc.require(digest(row['items']) == row['sha256'], 'Previously published records changed')
            state['next_action'] = 'none'
            save_state(state_path, state)
            return emit(summary(state, 'relink', 'none', False))
        active = [row['domain'] for row in sources] + [args.domain]
        try:
            proj = relink_project(args, gen, active)
        except project.m.GateError as exc:
            published = (gen / 'relink-run' / 'final-publish.json').is_file()
            orc.d.atomic_write(receipt_path, {'status': 'failed', 'error': str(exc), 'backend_writes': published, 'link_workspace': str(link_output)})
            raise orc.GateError(str(exc)) from exc
        for row in sources:
            orc.require(digest(row['items']) == row['sha256'], 'Relink rewrote previously published files')
        orc.require(proj.state.get('link', {}).get('status') == 'verified', 'Relink did not verify graph and vector readback')
        orc.d.atomic_write(receipt_path, {'status': 'complete', 'inputs': fingerprint, 'backend_writes': True, 'link_workspace': str(link_output), 'verification': proj.state['link']['verification']})
        state.update(stage='relinked', next_action='none', backend_writes=True)
        save_state(state_path, state)
        return emit(summary(state, 'relink', 'none', True))
    finally:
        held.close()
def fetch_readback(project_id, domains, mcp_url, timeout):
    key = os.getenv('MCP_API_KEY') or os.getenv('AI_GATEWAY_API_KEY') or 'local-dev-key'
    client = orc.d.Client(mcp_url, key, timeout)
    names = client.connect()
    found = {}
    for domain in domains:
        bundle = client.call(orc.d.resolve_tool(names, 'mcm_get_domain_bundle'), {'project_id': project_id, 'domain_key': domain, 'max_records': 300, 'offset': 0, 'detail': 'full', 'evidence_per_record': 10})
        has_more = bool(bundle.get('_pagination', {}).get('has_more'))
        records = [item for group in bundle.get('records_by_category', []) for item in group.get('records', [])]
        verified = not has_more
        reason = 'Readback exceeds supported page bound' if has_more else None
        seen = set()
        for item in records:
            if not verified:
                break
            try:
                result = client.call(orc.d.resolve_tool(names, 'mcm_search_application_domains'), {'project_id': project_id, 'domain_key': domain, 'query': item.get('item_name') or item.get('item_key'), 'limit': 20})
            except Exception as exc:
                verified = False
                reason = str(exc)
                break
            if result.get('_source', {}).get('backend') != 'qdrant':
                verified = False
                reason = 'Vector readback unavailable'
                break
            keys = {row.get('item_key') for row in result.get('results', []) if row.get('domain_key') == domain}
            if item.get('item_key') not in keys:
                verified = False
                reason = 'Vector record missing'
                break
            seen |= keys
        if verified and {item.get('item_key') for item in records} - seen:
            verified = False
            reason = 'Vector retrieval incomplete'
        found[domain] = {'records': records, 'vector_verified': verified, 'vector_reason': reason, 'has_more': has_more}
    return found
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-id', required=True)
    parser.add_argument('--domain', required=True)
    parser.add_argument('--workspace', required=True)
    parser.add_argument('--from-run', required=True, help='Read-only domain checkpoint run.json')
    parser.add_argument('--generation', required=True, help='New recovery directory, outside scanned batches')
    parser.add_argument('--stage', required=True, choices=('prepare', 'review', 'publish', 'relink'))
    parser.add_argument('--model', help='Required for review, publish, and relink. Prepare does not call a model.')
    parser.add_argument('--recovery-source-reads', type=int, help='Additional source reads for this generation. Required for review; no spending default.')
    parser.add_argument('--recovery-model-calls', type=int, help='Additional review-model calls for this generation. Required for review; no spending default.')
    parser.add_argument('--reconcile', action='store_true', help='Compare full existing records before any write. Matching keys are not treated as matching content or vectors.')
    parser.add_argument('--project-checkpoint', help='Read-only project-run.json. Required at prepare and checked before review, publish, and relink. It is never rewritten.')
    parser.add_argument('--link-output', help='Must match the prepared generation link-workspace when supplied. Relink does not publish from a separate directory.')
    parser.add_argument('--mcp-url', default=os.getenv('MCP_URL') or os.getenv('AI_GATEWAY_URL') or 'http://127.0.0.1:8000')
    parser.add_argument('--timeout', type=int, default=120)
    args = parser.parse_args(argv)
    try:
        uuid.UUID(args.project_id)
        orc.require(orc.re.fullmatch(r'[a-z][a-z0-9_]*', args.domain) is not None, 'Invalid domain')
        orc.require((BASE / 'domains' / f'{args.domain}.json').is_file(), 'Unknown domain')
        return {'prepare': prepare, 'review': review, 'publish': publish, 'relink': relink}[args.stage](args)
    except (orc.GateError, orc.d.DiscoveryError, OSError, ValueError, KeyError, TypeError) as exc:
        print('ERROR: ' + str(exc), file=sys.stderr)
        return 1
if __name__ == '__main__':
    sys.exit(main())
RECOVERY_PYTHON
