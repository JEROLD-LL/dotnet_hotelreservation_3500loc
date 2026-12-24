#!/usr/bin/env bash
set -euo pipefail

# Confirm Part identities from a discovery report. Python is inline.
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 - "$script_dir" "$@" <<'RESOLVE_PYTHON'
"""Confirm authoritative Part IDs from a discovery report. Does not select candidates."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import types
import uuid

SCRIPT_DIR = None
d = None


def bind(script_dir):
    """Load the discovery client from the adjacent bash script."""
    global SCRIPT_DIR, d
    SCRIPT_DIR = Path(script_dir)
    discovery = SCRIPT_DIR / 'extract-discover.sh'
    source = discovery.read_text().split("<<'DISCOVERY_PYTHON'\n", 1)[1].rsplit('\nDISCOVERY_PYTHON', 1)[0]
    module = types.ModuleType('discovery')
    module.__file__ = str(discovery)
    exec(compile(source, str(discovery), 'exec'), module.__dict__)
    d = module

SYMBOL_TOOL = 'mcm_get_symbol_details'


def positive(value):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError('must be a positive integer')
    if number <= 0:
        raise argparse.ArgumentTypeError('must be a positive integer')
    return number


def norm_path(path):
    text = path.replace('\\', '/').strip()
    while text.startswith('./'):
        text = text[2:]
    return text


def paths_agree(requested, returned):
    """Exact normalized path only. A shared filename suffix is not identity."""
    left, right = norm_path(requested), norm_path(returned)
    return bool(left) and left == right


SOURCE_EXTENSIONS = frozenset((
    '.java', '.cs', '.vb', '.py', '.js', '.ts', '.tsx', '.jsx',
    '.go', '.rs', '.kt', '.scala', '.rb', '.php', '.cpp', '.c', '.h',
    '.cc', '.cxx', '.hh', '.hpp', '.m', '.swift', '.groovy', '.lua',
))


def hint_fields(hit):
    raw_id = hit.get('id') if isinstance(hit.get('id'), str) and hit.get('id').strip() else hit.get('part_id')
    part_id = raw_id if isinstance(raw_id, str) else ''
    name = hit.get('name') if isinstance(hit.get('name'), str) else ''
    file_path = hit.get('file_path') if isinstance(hit.get('file_path'), str) else ''
    identity = hit.get('identity')
    if not file_path and isinstance(identity, dict) and isinstance(identity.get('file_path'), str):
        file_path = identity['file_path']
    normalized = norm_path(file_path)
    if name and normalized and not part_id:
        basename = os.path.basename(normalized)
        if name == basename:
            stem, ext = os.path.splitext(name)
            if ext.lower() in SOURCE_EXTENSIONS and stem:
                name = stem
    return part_id.strip(), name.strip(), normalized


def minimal_hint(hit):
    part_id, name, file_path = hint_fields(hit)
    return {'part_id': part_id, 'name': name, 'file_path': file_path}


def load_discovery(path, project_id, domain):
    report = json.loads(Path(path).read_text())
    if not isinstance(report, dict) or report.get('schema_version') != 2:
        raise d.DiscoveryError('Discovery report schema_version must be 2')
    if report.get('project_id') != project_id or report.get('domain_key') != domain:
        raise d.DiscoveryError('Discovery report project or domain does not match')
    stats = report.get('stats')
    if not isinstance(stats, dict) or any(type(stats.get(key)) is not int or stats[key] < 0
            for key in ('budget', 'mcp_calls', 'budget_remaining')):
        raise d.DiscoveryError('Discovery budget ledger requires nonnegative integer budget, mcp_calls and budget_remaining')
    if stats['mcp_calls'] > stats['budget']:
        raise d.DiscoveryError('Discovery spending exceeds budget')
    return report


def collect(report):
    """Part hints are the only resolution inputs. Context is counted and ignored."""
    queue = []
    seen = set()
    excluded = {'assembly_context_records': 0, 'domain_record_hints': 0,
                'context_records': 0, 'unknown_result_kinds': 0}
    rejections = []
    known_buckets = {tool.removeprefix('mcm_') for tool in d.SUPPORTED_TOOLS}
    for bucket, rows in report.items():
        if bucket in known_buckets and (not isinstance(rows, list) or
                any(not isinstance(row, dict) or 'result_kind' not in row for row in rows)):
            raise d.DiscoveryError('Discovery bucket must contain classified result rows')
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict) or 'result_kind' not in row:
                continue
            kind = row['result_kind']
            assemblies = row.get('assembly_context') or []
            if isinstance(assemblies, list):
                excluded['assembly_context_records'] += sum(isinstance(item, dict) for item in assemblies)
            context = row.get('context') or {}
            if isinstance(context, dict):
                excluded['context_records'] += sum(len(value) for value in context.values() if isinstance(value, list))
            results = row.get('results')
            if not isinstance(results, list):
                raise d.DiscoveryError('Discovery results must be an array')
            if kind == 'domain_record_hint':
                excluded['domain_record_hints'] += sum(isinstance(item, dict) for item in results)
                continue
            if kind == 'context':
                continue
            if kind != 'part_hint':
                excluded['unknown_result_kinds'] += sum(isinstance(item, dict) for item in results)
                continue
            allowed = {'list_components': 'mcm_list_components',
                       'search_code_hybrid': 'mcm_search_code_hybrid',
                       'search_components_fulltext': 'mcm_search_components_fulltext'}
            expected = allowed.get(bucket)
            if not expected or d.resolve_tool({row.get('tool', '')}, expected) != row.get('tool'):
                raise d.DiscoveryError('Part hints have invalid tool provenance')
            for hit in results:
                if not isinstance(hit, dict):
                    rejections.append({'reason': 'insufficient_identity', 'hint': {}, 'bucket': bucket})
                    continue
                if (hit.get('id') and hit.get('part_id') and hit['id'] != hit['part_id']):
                    rejections.append({'reason': 'conflicting_hint_identity', 'hint': minimal_hint(hit)})
                    continue
                part_id, name, file_path = hint_fields(hit)
                provenance = {'bucket': bucket, 'tool': row.get('tool'), 'label': row.get('label')}
                if part_id:
                    key = ('id', part_id)
                    arguments = {'part_id': part_id}
                elif name and file_path:
                    key = ('path', name, file_path)
                    arguments = {'name': name, 'file_path': file_path}
                else:
                    rejections.append({'reason': 'insufficient_identity', 'hint': minimal_hint(hit),
                                       'bucket': bucket, 'provenance': [provenance]})
                    continue
                if key in seen:
                    for item in queue:
                        if item['key'] != key:
                            continue
                        item['provenance'].append(provenance)
                        previous = item['hint']['file_path']
                        if previous and file_path and previous != file_path:
                            item['conflict'] = True
                        elif file_path and not previous:
                            item['hint']['file_path'] = file_path
                        break
                    continue
                seen.add(key)
                queue.append({'key': key, 'hint': minimal_hint(hit), 'arguments': arguments,
                              'provenance': [provenance], 'conflict': False})
    conflicts = [item for item in queue if item['conflict']]
    for item in conflicts:
        rejections.append({'reason': 'conflicting_hint_identity', 'hint': item['hint'],
                           'provenance': item['provenance']})
    queue = [item for item in queue if not item['conflict']]
    queue.sort(key=lambda item: (0 if 'part_id' in item['arguments'] else 1, item['provenance'][0]['bucket'], item['hint']['name']))
    return queue, rejections, excluded


def resolution_failure(result):
    """Classify a symbol-tool failure without copying the server body."""
    if result.get('isError'):
        error = d.tool_error(result)
        return error
    try:
        payload = d.tool_payload(result)
    except d.DiscoveryError as exc:
        error_text = ''
        content = result.get('content')
        if isinstance(content, list):
            error_text = '\n'.join(item.get('text', '') for item in content
                                   if isinstance(item, dict) and isinstance(item.get('text'), str))
        structured = result.get('structuredContent')
        if isinstance(structured, dict) and isinstance(structured.get('error'), str):
            error_text = structured['error']
        # Classify only the tool error text. Do not treat unrelated envelope words as a miss.
        if 'Multiple Parts share this name' in error_text:
            return d.DiscoveryError('Symbol lookup is ambiguous', 'ambiguous_identity')
        if 'Component' in error_text and 'not found' in error_text.lower():
            return d.DiscoveryError('Symbol lookup found no Part', 'not_found')
        return d.DiscoveryError(str(exc), exc.category or 'tool_error')
    return payload


def confirm(project_id, item, payload):
    component = payload.get('component')
    if not isinstance(component, dict) or not isinstance(component.get('id'), str) or not component['id'].strip():
        raise d.DiscoveryError('Symbol lookup did not return a Part id', 'invalid_payload')
    source = payload.get('_source')
    if not isinstance(source, dict) or source.get('project_id') != project_id:
        raise d.DiscoveryError('Symbol lookup project_id does not match request', 'wrong_project')
    part_id = component['id'].strip()
    try:
        uuid.UUID(part_id)
    except ValueError:
        raise d.DiscoveryError('Symbol lookup returned an invalid Part UUID', 'invalid_payload')
    requested = item['arguments'].get('part_id')
    if requested and part_id != requested:
        raise d.DiscoveryError('Symbol lookup returned a different Part id', 'identity_mismatch')
    cluster = payload.get('duplicate_method_cluster_ids')
    if 'duplicate_method_cluster_ids' in payload and (not isinstance(cluster, list) or
            any(not isinstance(value, str) or not value.strip() for value in cluster)):
        raise d.DiscoveryError('Symbol lookup returned malformed ambiguity metadata', 'invalid_payload')
    if isinstance(cluster, list) and len({str(value) for value in cluster if value}) > 1 and part_id not in (requested,):
        raise d.DiscoveryError('Symbol lookup is ambiguous', 'ambiguous_identity')
    returned_path = component.get('file_path') if isinstance(component.get('file_path'), str) else ''
    if not norm_path(returned_path):
        raise d.DiscoveryError('Symbol lookup requires a source path', 'identity_mismatch')
    hint_path = item['hint']['file_path']
    if hint_path and not paths_agree(hint_path, returned_path):
        raise d.DiscoveryError('Symbol lookup file_path does not match the hint', 'identity_mismatch')
    requested_name = item['arguments'].get('name')
    returned_name = component.get('name') if isinstance(component.get('name'), str) else ''
    if not returned_name.strip():
        raise d.DiscoveryError('Symbol lookup requires a name', 'invalid_payload')
    if requested_name and returned_name != requested_name:
        raise d.DiscoveryError('Symbol lookup name does not match the hint', 'identity_mismatch')
    return {'part_id': part_id, 'name': returned_name, 'file_path': norm_path(returned_path),
            'kind': component.get('kind') if isinstance(component.get('kind'), str) else '',
            'project_id': project_id, 'provenance': item['provenance'],
            'resolved_by': SYMBOL_TOOL, 'request': {'project_id': project_id, **item['arguments']}}


def resolve(args, client_factory=None):
    report = {'schema_version': 1, 'project_id': args.project_id, 'domain_key': args.domain,
              'status': 'failed', 'discovery_report': str(Path(args.discovery_report).resolve()),
              'validated_parts': [], 'rejections': [], 'skipped': [], 'errors': [],
              'excluded': {}, 'candidate_selection_performed': False, 'part_ids_resolved': False}
    queue = []
    attempts = successes = 0
    allowance = 0
    try:
        discovery = load_discovery(args.discovery_report, args.project_id, args.domain)
        report['discovery_sha256'] = hashlib.sha256(Path(args.discovery_report).read_bytes()).hexdigest()
        report['discovery_status'] = discovery.get('status')
        remaining = discovery['stats']['budget_remaining']
        budget_total = discovery['stats'].get('budget')
        spent = discovery['stats'].get('mcp_calls')
        if type(budget_total) is int and type(spent) is int:
            remaining = min(remaining, max(0, budget_total - spent))
        if discovery.get('status') not in ('complete', 'partial'):
            raise d.DiscoveryError('Discovery report status must be complete or partial')
        lookup_cap = discovery.get('identity_cap')
        if type(lookup_cap) is not int or lookup_cap <= 0:
            registry = json.loads(Path(args.registry).read_text())
            lookup_cap = registry['execution']['discovery_id_lookups_per_domain']
        if type(lookup_cap) is not int or lookup_cap <= 0:
            raise d.DiscoveryError('discovery_id_lookups_per_domain must be a positive integer')
        allowance = min(remaining, lookup_cap, args.budget if args.budget is not None else remaining)
        report['lookup_budget'] = allowance
        report['discovery_budget_remaining'] = remaining
        report['lookup_cap'] = lookup_cap
        queue, rejections, excluded = collect(discovery)
        report['rejections'].extend(rejections)
        report['excluded'] = excluded
        if allowance and queue:
            client = (client_factory or d.Client)(args.mcp_url, args.api_key, args.timeout)
            names = client.connect()
            tool_name = d.resolve_tool(names, SYMBOL_TOOL)
            conflicted_ids = set()
            for item in queue:
                if attempts >= allowance:
                    report['skipped'].append({**item['hint'], 'reason': 'budget_exhausted',
                                               'provenance': item['provenance']})
                    continue
                arguments = {'project_id': args.project_id, **item['arguments']}
                try:
                    if hasattr(client, 'validate_arguments'):
                        client.validate_arguments(tool_name, arguments)
                    attempts += 1
                    result = client.request('tools/call', {'name': tool_name, 'arguments': arguments})
                    payload = resolution_failure(result)
                    if isinstance(payload, d.DiscoveryError):
                        raise payload
                    confirmed = confirm(args.project_id, item, payload)
                    existing = next((part for part in report['validated_parts']
                                     if part['part_id'] == confirmed['part_id']), None)
                    if confirmed['part_id'] in conflicted_ids:
                        raise d.DiscoveryError('Part has conflicting confirmations', 'identity_mismatch')
                    if existing and any(existing[key] != confirmed[key] for key in ('name', 'file_path', 'project_id')):
                        report['validated_parts'].remove(existing)
                        conflicted_ids.add(confirmed['part_id'])
                        raise d.DiscoveryError('Part has conflicting confirmations', 'identity_mismatch')
                    if existing:
                        existing['provenance'].extend(confirmed['provenance'])
                    else:
                        report['validated_parts'].append(confirmed)
                    successes += 1
                except d.DiscoveryError as exc:
                    report['errors'].append({'hint': item['hint'], 'error': str(exc),
                                              'error_category': exc.category, 'provenance': item['provenance']})
        else:
            report['skipped'].extend({**item['hint'], 'reason': 'budget_exhausted', 'provenance': item['provenance']}
                                     for item in queue)
        if report['errors'] and not successes:
            report['status'] = 'failed'
        elif report['skipped'] and not successes:
            report['status'] = 'failed'
        elif report['rejections'] or report['skipped'] or report['errors']:
            report['status'] = 'partial'
        else:
            report['status'] = 'complete'
        report['part_ids_resolved'] = report['status'] == 'complete' and bool(report['validated_parts'])
    except (d.DiscoveryError, OSError, ValueError, KeyError, TypeError) as exc:
        error = str(exc) if isinstance(exc, d.DiscoveryError) else f'Invalid report or local I/O: {type(exc).__name__}'
        report['errors'].append({'stage': 'setup', 'error': error})
        report['skipped'].extend({**item['hint'], 'reason': 'setup_failed', 'provenance': item['provenance']}
                                 for item in queue)
    report['stats'] = {'mcp_calls': attempts, 'lookup_budget': allowance, 'planned_lookups': len(queue),
                       'validated': len(report['validated_parts']), 'errors': len(report['errors']),
                       'rejections': len(report['rejections']), 'skipped': len(report['skipped'])}
    d.atomic_write(args.output, report)
    print(f"Resolution {report['status']}: {len(report['validated_parts'])} Parts confirmed; {args.output}")
    return {'complete': 0, 'partial': 2, 'failed': 1}[report['status']]


def main(argv=None):
    if SCRIPT_DIR is None:
        bind(Path(sys.argv.pop(1)))
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('project-id', 'domain', 'discovery-report', 'output'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--budget', type=positive)
    parser.add_argument('--registry', default=str(Path(SCRIPT_DIR) / 'registry.json'))
    parser.add_argument('--timeout', type=positive, default=120)
    parser.add_argument('--mcp-url', default=os.getenv('MCP_URL') or os.getenv('AI_GATEWAY_URL') or 'http://127.0.0.1:8000')
    parser.add_argument('--api-key', default=os.getenv('MCP_API_KEY') or os.getenv('AI_GATEWAY_API_KEY') or 'local-dev-key',
                        help='Prefer an environment variable; this flag is retained for compatibility')
    args = parser.parse_args(argv)
    if not args.project_id.strip() or not re.fullmatch(r'[a-z][a-z0-9_]*', args.domain):
        parser.error('project-id must be nonempty and domain must be a domain key')
    try:
        return resolve(args)
    except OSError:
        print('ERROR: could not atomically write resolution report', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
RESOLVE_PYTHON
