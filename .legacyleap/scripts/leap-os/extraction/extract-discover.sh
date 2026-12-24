#!/usr/bin/env bash
set -euo pipefail

# Self-contained discovery CLI. Python is embedded; no sibling module required.
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 - "$script_dir" "$@" <<'DISCOVERY_PYTHON'
"""Bounded, read-only MCP discovery. This module does not select candidates."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from datetime import datetime, timezone
import urllib.error
import urllib.parse
import urllib.request


class DiscoveryError(Exception):
    def __init__(self, message, category=None):
        super().__init__(message)
        self.category = category


class HTTPFailure(DiscoveryError):
    def __init__(self, code):
        self.code = code
        super().__init__(f"MCP HTTP {code}")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    # Never forward credentials to a redirect target. Probe known paths instead.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


CONTEXT_TOOLS = {
    'mcm_explain_architecture',
    'mcm_map_business_domains',
    'mcm_trace_business_flow',
    'mcm_list_microservices',
}

# Context tools that do not need a seed phrase. Their labels can become
# extra search phrases so vocabulary comes from the application, not the profile.
CONTEXT_ONLY_TOOLS = frozenset({
    'mcm_explain_architecture',
    'mcm_map_business_domains',
    'mcm_list_microservices',
})
HARVEST_SEED_LIMIT = 6

SUPPORTED_TOOLS = {
    'mcm_search_code_hybrid',
    'mcm_list_components',
    'mcm_search_application_domains',
    'mcm_search_components_fulltext',
    *CONTEXT_TOOLS,
}


def positive(value):
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("must be a positive integer")
    if n <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return n


def parse_rpc(raw, request_id):
    """Select the matching response, ignoring SSE progress notifications."""
    messages = []
    try:
        messages = [json.loads(raw)]
    except ValueError:
        data = []
        for line in raw.replace('\r\n', '\n').split('\n') + ['']:
            if not line:
                if data:
                    try:
                        messages.append(json.loads('\n'.join(data)))
                    except ValueError:
                        raise DiscoveryError('Malformed SSE JSON')
                    data = []
            elif line.startswith('data:'):
                data.append(line[5:].removeprefix(' '))
    matches = [m for m in messages if isinstance(m, dict)
               and m.get('jsonrpc') == '2.0' and m.get('id') == request_id]
    if len(matches) != 1:
        raise DiscoveryError('Missing or ambiguous JSON-RPC response id')
    response = matches[0]
    if 'error' in response:
        # Do not echo arbitrary server text, which may contain credentials.
        err = response['error']
        code = err.get('code') if isinstance(err, dict) else 'unknown'
        raise DiscoveryError(f'JSON-RPC error {code}')
    if not isinstance(response.get('result'), dict):
        raise DiscoveryError('JSON-RPC result must be an object')
    return response['result']


def tool_error(result):
    """Classify server failures without copying arbitrary error bodies/secrets."""
    texts = result.get('content', [])
    text = '\n'.join(c.get('text', '') for c in texts
                     if isinstance(c, dict) and isinstance(c.get('text'), str)) if isinstance(texts, list) else ''
    if 'unexpected_keyword_argument' in text:
        return DiscoveryError('MCP tool rejected unexpected arguments', 'invalid_arguments')
    if 'Neo.ClientError.Statement.SyntaxError' in text:
        return DiscoveryError('MCP backend query failed: Neo.ClientError.Statement.SyntaxError', 'backend_query_error')
    return DiscoveryError('MCP tool returned isError', 'tool_error')


def tool_payload(result):
    if result.get('isError'):
        raise tool_error(result)
    if 'structuredContent' in result:
        payload = result['structuredContent']
    else:
        texts = [c['text'] for c in result.get('content', [])
                 if isinstance(c, dict) and c.get('type') == 'text'
                 and isinstance(c.get('text'), str)]
        try:
            payload = json.loads('\n'.join(texts))
        except ValueError:
            raise DiscoveryError('Tool content is not a JSON object')
    # Some gateways wrap a JSON string/object in a result property.
    if isinstance(payload, dict) and set(payload) == {'result'}:
        payload = payload['result']
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            raise DiscoveryError('Wrapped tool content is invalid JSON')
    if not isinstance(payload, dict):
        raise DiscoveryError('Tool payload must be an object')
    if payload.get('error') or payload.get('success') is False:
        raise DiscoveryError('Tool payload reports failure')
    return payload


class Client:
    def __init__(self, url, key, timeout=120):
        parsed = urllib.parse.urlsplit(url)
        if (parsed.scheme not in ('http', 'https') or not parsed.netloc
                or parsed.username or parsed.password or parsed.query or parsed.fragment):
            raise DiscoveryError('MCP URL must be HTTP(S), without credentials, query or fragment')
        base = url.rstrip('/')
        self.endpoints = ([url, base if url.endswith('/') else base + '/']
                          if parsed.path.rstrip('/').endswith('/mcp')
                          else [base + '/mcp', base + '/mcp/'])
        self.endpoint = self.endpoints[0]
        self.key, self.timeout = key, timeout
        self.session = ''
        self.protocol = ''
        self.sequence = 0
        self.tool_schemas = {}
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, method, params=None, notification=False):
        self.sequence += 1
        payload = {'jsonrpc': '2.0', 'method': method}
        if not notification:
            payload['id'] = self.sequence
        if params is not None:
            payload['params'] = params
        headers = {'Content-Type': 'application/json',
                   'Accept': 'application/json, text/event-stream', 'X-API-Key': self.key}
        if self.session:
            headers['Mcp-Session-Id'] = self.session
        if self.protocol:
            headers['MCP-Protocol-Version'] = self.protocol
        req = urllib.request.Request(self.endpoint, data=json.dumps(payload).encode(), headers=headers)
        try:
            with self.opener.open(req, timeout=self.timeout) as response:
                self.session = response.headers.get('Mcp-Session-Id', self.session)
                raw = response.read(4 * 1024 * 1024 + 1)
                if len(raw) > 4 * 1024 * 1024:
                    raise DiscoveryError('MCP response exceeds 4 MiB', 'invalid_payload')
                raw = raw.decode('utf-8')
        except urllib.error.HTTPError as exc:
            exc.close()
            raise HTTPFailure(exc.code)
        except (urllib.error.URLError, TimeoutError, OSError, UnicodeError):
            raise DiscoveryError('MCP transport failed or timed out')
        if notification:
            return {}
        return parse_rpc(raw, self.sequence)

    def connect(self):
        for index, endpoint in enumerate(dict.fromkeys(self.endpoints)):
            self.endpoint = endpoint
            try:
                result = self.request('initialize', {
                    'protocolVersion': '2025-03-26', 'capabilities': {},
                    'clientInfo': {'name': 'extract-discover', 'version': '2.0'}})
                break
            except HTTPFailure as exc:
                if index == 0 and exc.code in (301, 302, 307, 308, 404, 405):
                    continue
                raise
        else:
            raise DiscoveryError('No MCP endpoint accepted initialization')
        self.protocol = result.get('protocolVersion', '')
        if self.protocol not in ('2024-11-05', '2025-03-26', '2025-06-18'):
            raise DiscoveryError('Unsupported or missing negotiated MCP protocol')
        self.request('notifications/initialized', notification=True)
        names, seen = set(), set()
        cursor = None
        for _ in range(100):
            page = self.request('tools/list', {'cursor': cursor} if cursor else {})
            if not isinstance(page.get('tools'), list):
                raise DiscoveryError('Malformed tools/list response')
            for tool in page['tools']:
                if not isinstance(tool, dict) or not isinstance(tool.get('name'), str):
                    raise DiscoveryError('Malformed tool definition')
                names.add(tool['name'])
                if isinstance(tool.get('inputSchema'), dict):
                    self.tool_schemas[tool['name']] = tool['inputSchema']
            cursor = page.get('nextCursor')
            if cursor is None:
                return names
            if not isinstance(cursor, str) or not cursor or cursor in seen:
                raise DiscoveryError('Invalid or repeated tools/list cursor')
            seen.add(cursor)
        raise DiscoveryError('tools/list page limit exceeded')

    def validate_arguments(self, name, arguments):
        schema = self.tool_schemas.get(name)
        if schema is None:
            return
        properties = schema.get('properties', {})
        if not isinstance(properties, dict):
            raise DiscoveryError('Invalid tool input schema', 'invalid_schema')
        # Adapters only send named, documented arguments even when the schema
        # omits additionalProperties:false. This is a signature check, not a
        # general JSON Schema validator.
        if set(arguments) - set(properties):
            raise DiscoveryError('Arguments do not match advertised tool schema', 'invalid_arguments')
        if set(schema.get('required', [])) - set(arguments):
            raise DiscoveryError('Required tool arguments are missing', 'invalid_arguments')
        for key, value in arguments.items():
            spec = properties[key]
            expected = spec.get('type') if isinstance(spec, dict) else None
            valid = {'string': isinstance(value, str), 'integer': type(value) is int,
                     'number': type(value) in (int, float), 'boolean': type(value) is bool,
                     'object': isinstance(value, dict), 'array': isinstance(value, list)}
            if expected in valid and not valid[expected]:
                raise DiscoveryError('Argument type does not match advertised tool schema', 'invalid_arguments')

    def call(self, name, arguments):
        self.validate_arguments(name, arguments)
        return tool_payload(self.request('tools/call', {'name': name, 'arguments': arguments}))


def resolve_tool(names, suffix):
    if suffix in names:
        return suffix
    matches = sorted(n for n in names if n.endswith(suffix)
                     and n[:-len(suffix)].endswith(('-', '_', '.', ':', '/')))
    if len(matches) != 1:
        raise DiscoveryError(f'Tool {suffix}: {"missing" if not matches else "ambiguous prefix"}')
    return matches[0]


def validate_config(config, domain):
    if not isinstance(config, dict) or config.get('domain_key') != domain:
        raise DiscoveryError('Domain does not match domain config')
    discovery = config.get('discovery')
    if not isinstance(discovery, dict):
        raise DiscoveryError('Missing discovery config')
    for field in ('seed_phrases', 'component_filters', 'mcp_discovery_tools'):
        values = discovery.get(field)
        if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
            raise DiscoveryError(f'{field} must be an array of nonempty strings')
    initial = set(discovery['mcp_discovery_tools'])
    staged = set()
    for stage in ('investigation', 'deferred_discovery', 'resolution'):
        if stage not in config:
            continue
        section = config[stage]
        tools = section.get('mcp_tools') if isinstance(section, dict) else None
        if not isinstance(tools, list) or any(not isinstance(tool, str) or not tool.strip() for tool in tools):
            raise DiscoveryError(f'{stage}.mcp_tools must be an array of tool names')
        if initial.intersection(tools) or staged.intersection(tools):
            raise DiscoveryError('A tool cannot belong to multiple stages')
        staged.update(tools)
    limit = discovery.get('candidate_limit_per_query')
    if type(limit) is not int or limit <= 0:
        raise DiscoveryError('candidate_limit_per_query must be a positive integer')
    if 'harvest_from_domains' in discovery and not isinstance(discovery['harvest_from_domains'], bool):
        raise DiscoveryError('harvest_from_domains must be a boolean')
    return discovery


def harvest_seed_phrases(contexts, limit=HARVEST_SEED_LIMIT):
    """Keep names the application already published. Do not invent industry terms."""
    if type(limit) is not int or limit <= 0:
        return []
    ranked = []
    seen = set()
    for context in contexts:
        if not isinstance(context, dict):
            continue
        for bucket in ('domains', 'top_domains', 'services'):
            rows = context.get(bucket)
            if not isinstance(rows, list):
                continue
            for row in rows:
                count = row.get('component_count') if isinstance(row, dict) else None
                values = ([row] if isinstance(row, str)
                          else [row.get(key) for key in ('name', 'domain', 'label', 'title')]
                          if isinstance(row, dict) else [])
                for value in values:
                    if not isinstance(value, str):
                        continue
                    phrase = ' '.join(value.split())
                    key = phrase.lower()
                    if len(phrase) < 2 or len(phrase) > 80 or key in seen:
                        continue
                    seen.add(key)
                    ranked.append((phrase, count if type(count) is int and count >= 0 else None))
                    break
    counts = [count for _, count in ranked if count is not None]
    if counts and sum(counts) > 0 and max(counts) * 2 > sum(counts):
        dominant = max(counts)
        ranked = [item for item in ranked if item[1] != dominant]
    return [phrase for phrase, _ in ranked[:limit]]


def interleave_seeds(static, extras):
    """Application names take a turn before the next profile seed."""
    seeds = []
    seen = set()
    index = 0
    while index < len(static) or index < len(extras):
        for source in (extras, static):
            if index >= len(source):
                continue
            phrase = source[index]
            key = phrase.lower()
            if key not in seen:
                seen.add(key)
                seeds.append(phrase)
        index += 1
    return seeds


def rotate_plan(plan):
    if not plan:
        return plan
    families = {}
    for entry in plan:
        families.setdefault(entry['tool'], []).append(entry)
    return [entries[index] for index in range(max(map(len, families.values())))
            for entries in families.values() if index < len(entries)]


def plan_calls(project, discovery, extra_seeds=()):
    """Only contracts with known arguments are executed; no guessed tool calls."""
    plan = []
    extras = [seed.strip() for seed in extra_seeds if isinstance(seed, str) and seed.strip()]
    profile_seeds = list(dict.fromkeys(discovery['seed_phrases']))
    # One hybrid search per harvested name. Profile seeds still use every
    # configured search tool. A harvested name must not spend the whole budget.
    hybrid_seeds = interleave_seeds(profile_seeds, extras)
    limit = discovery['candidate_limit_per_query']
    configured = set(discovery['mcp_discovery_tools'])

    def add(tool, bucket, label, args):
        plan.append({'tool': tool, 'bucket': bucket, 'label': label,
                     'arguments': {'project_id': project, **args}})

    for phrase in hybrid_seeds:
        add('mcm_search_code_hybrid', 'search_code_hybrid', phrase,
            {'query': phrase, 'fields': 'standard', 'top_k': limit})
    for filt in dict.fromkeys(discovery['component_filters']):
        add('mcm_list_components', 'list_components', filt,
            {'component_type': 'assemblies' if filt == 'assembly' else filt, 'limit': limit})
    if 'mcm_search_application_domains' in configured:
        for phrase in profile_seeds:
            add('mcm_search_application_domains', 'search_application_domains', phrase,
                {'query': phrase, 'limit': limit})
    if 'mcm_search_components_fulltext' in configured:
        for phrase in profile_seeds:
            add('mcm_search_components_fulltext', 'search_components_fulltext', phrase,
                {'query': phrase, 'limit': limit, 'fields': 'essential'})
    if 'mcm_trace_business_flow' in configured:
        for phrase in profile_seeds:
            add('mcm_trace_business_flow', 'trace_business_flow', phrase,
                {'query': phrase, 'limit': limit})
    if 'mcm_explain_architecture' in configured:
        add('mcm_explain_architecture', 'explain_architecture', 'architecture',
            {'fields': 'essential'})
    if 'mcm_map_business_domains' in configured:
        add('mcm_map_business_domains', 'map_business_domains', 'business_domains', {})
    if 'mcm_list_microservices' in configured:
        add('mcm_list_microservices', 'list_microservices', 'microservices', {})
    unsupported = sorted(configured - SUPPORTED_TOOLS)
    return plan, unsupported


def _record_array(data, key, required):
    if required and key not in data:
        raise DiscoveryError(f'Tool payload is missing {key}', 'invalid_payload')
    records = data.get(key, [])
    if not isinstance(records, list) or any(not isinstance(item, dict) for item in records):
        raise DiscoveryError(f'Tool payload is missing a valid {key} array', 'invalid_payload')
    return records


def bounded_payload(value, limit):
    """Cap every array, including nested context, without retaining an uncapped copy."""
    truncated = False
    def visit(node):
        nonlocal truncated
        if isinstance(node, list):
            truncated |= len(node) > limit
            return [visit(item) for item in node[:limit]]
        if isinstance(node, dict):
            return {key: visit(item) for key, item in node.items()}
        return node
    return visit(value), truncated


def discovery_records(entry, data):
    """Keep Assembly, decision, and summary context separate from Part results."""
    tool = entry['tool']
    if tool == 'mcm_list_components':
        kind = entry['arguments']['component_type']
        required = ['assemblies'] if kind == 'assemblies' else ['parts']
        if kind == 'all':
            required.append('assemblies')
        for key in required:
            if key not in data:
                raise DiscoveryError(f'Component payload is missing {key}', 'invalid_payload')
        parts = _record_array(data, 'parts', False)
        assemblies = _record_array(data, 'assemblies', False)
        if kind == 'assemblies' and parts:
            raise DiscoveryError('Assembly listing unexpectedly contains Parts', 'invalid_payload')
        return parts, assemblies
    if tool == 'mcm_search_components_fulltext':
        return (_record_array(data, 'matching_parts', True),
                _record_array(data, 'matching_assemblies', True))
    if tool in CONTEXT_TOOLS:
        if tool == 'mcm_explain_architecture':
            _record_array(data, 'architecture_layers', True)
            _record_array(data, 'top_domains', False)
        elif tool == 'mcm_map_business_domains':
            _record_array(data, 'domains', True)
        elif tool == 'mcm_trace_business_flow':
            _record_array(data, 'flow_components', True)
            _record_array(data, 'semantic_matches', True)
        else:
            _record_array(data, 'services', True)
        return [], []
    return _record_array(data, 'results', True), []


def separate_context(entry, data):
    """Context summaries are never Part candidates."""
    tool = entry['tool']
    if tool == 'mcm_search_components_fulltext':
        return {'matching_decision_traces': _record_array(data, 'matching_decision_traces', True)}
    if tool == 'mcm_explain_architecture':
        return {'architecture_layers': data.get('architecture_layers', []),
                'top_domains': data.get('top_domains', [])}
    if tool == 'mcm_map_business_domains':
        return {'domains': data.get('domains', [])}
    if tool == 'mcm_trace_business_flow':
        return {'flow_components': data.get('flow_components', []),
                'semantic_matches': data.get('semantic_matches', [])}
    if tool == 'mcm_list_microservices':
        return {'services': data.get('services', [])}
    return {}


def atomic_write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.' + path.name + '.', delete=False) as fh:
            temporary = fh.name
            json.dump(value, fh, indent=2, ensure_ascii=False)
            fh.write('\n')
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def project_tier(execution, part_count):
    """Small, medium, or large from the Part count. Large has no upper bound."""
    tiers = execution['project_size_tiers']
    return next((name for name, data in tiers.items()
                 if 'max_parts' in data and part_count <= data['max_parts']), 'large')


def tier_identity_cap(execution, tier):
    """How many Parts this project size may confirm. Not the batch size."""
    tiers = execution.get('project_size_tiers') or {}
    if tier and tier in tiers:
        cap = tiers[tier].get('identity_lookups')
        if type(cap) is int and cap > 0:
            return cap
    cap = execution['discovery_id_lookups_per_domain']
    if type(cap) is not int or cap <= 0:
        raise DiscoveryError('discovery_id_lookups_per_domain must be a positive integer')
    return cap


def identity_reserve(budget, cap):
    """Hold back at most ``cap`` calls, and at most half the budget, for Parts.

    The rest searches. A search that finishes early may use spare calls only
    up to ``cap``. Half the budget stays available for search when the tier
    cap is as large as the shared budget. Twelve Parts are two batches of
    eight. Thirty-two are four. Sixty-four are eight.
    """
    if type(budget) is not int or type(cap) is not int or budget <= 1 or cap <= 0:
        return 0
    half = budget // 2
    if half <= 0:
        return 0
    return min(cap, half)


def discover(args, client_factory=Client):
    report = {'schema_version': 2, 'project_id': args.project_id, 'domain_key': args.domain,
              'status': 'failed', 'started_at': datetime.now(timezone.utc).isoformat(),
              'output_path': str(Path(args.output).resolve()), 'errors': [], 'skipped': [],
              'search_code_hybrid': [], 'list_components': [], 'search_application_domains': [],
              'search_components_fulltext': [], 'trace_business_flow': [],
              'explain_architecture': [], 'map_business_domains': [], 'list_microservices': [],
              'symbol_lookups': [], 'calls': [], 'unsupported_configured_tools': [],
              'candidate_selection_performed': False, 'part_ids_resolved': False}
    plan = []
    attempts = successes = 0
    budget = args.budget
    discovery_limit = reserve = 0
    try:
        config = json.loads(Path(args.domain_config).read_text())
        discovery = validate_config(config, args.domain)
        registry = json.loads(Path(getattr(args, 'registry', Path(__file__).with_name('registry.json'))).read_text())
        execution = registry['execution']
        part_count = getattr(args, 'part_count', None)
        tier = project_tier(execution, part_count) if type(part_count) is int else None
        if tier:
            report['project_size_tier'] = tier
        if budget is None:
            if part_count is None:
                raise DiscoveryError('Supply --budget or --part-count to size the discovery budget')
            max_candidates = discovery['max_unique_candidates']
            if type(max_candidates) is not int or max_candidates <= 0:
                raise DiscoveryError('max_unique_candidates must be a positive integer')
            budget = min(execution['project_size_tiers'][tier]['discovery_mcp_calls_budget'],
                         execution['discovery_mcp_calls_budget_floor'] +
                         ((max_candidates + 9) // 10) * execution['discovery_mcp_calls_per_10_max_candidates'])
        if type(budget) is not int or budget <= 0:
            raise DiscoveryError('Calculated budget must be a positive integer')
        explicit_reserve = getattr(args, 'lookup_reserve', None)
        cap = tier_identity_cap(execution, tier)
        report['identity_cap'] = cap
        if explicit_reserve is None:
            reserve = identity_reserve(budget, cap)
            if reserve <= 0 or reserve >= budget:
                raise DiscoveryError('Shared budget must leave room for both a search and an identity lookup')
        else:
            reserve = explicit_reserve
        if type(reserve) is not int or reserve < 0 or reserve >= budget:
            raise DiscoveryError('Lookup reserve must be nonnegative and smaller than the shared budget')
        discovery_limit = budget - reserve
        report['discovery_budget'] = budget
        report['lookup_reserve'] = reserve
        report['discovery_call_limit'] = discovery_limit
        report['later_stages'] = {key: config[key] for key in ('investigation', 'deferred_discovery', 'resolution') if key in config}
        report['config_sha256'] = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
        plan, unsupported = plan_calls(args.project_id, discovery)
        report['unsupported_configured_tools'] = unsupported
        report['skipped'].extend({'tool': tool, 'reason': 'unsupported_call_contract'} for tool in unsupported)
        harvest = discovery.get('harvest_from_domains') is True
        if not harvest and len(plan) > discovery_limit:
            # Round-robin families so a long seed list cannot starve other adapters.
            plan = rotate_plan(plan)
        client = client_factory(args.mcp_url, args.api_key, args.timeout)
        names = client.connect()

        def run_entry(entry):
            nonlocal attempts, successes
            call = {**entry, 'status': 'failed'}
            report['calls'].append(call)
            try:
                name = resolve_tool(names, entry['tool'])
                call['resolved_tool'] = name
                if hasattr(client, 'validate_arguments'):
                    client.validate_arguments(name, entry['arguments'])
                attempts += 1
                data = client.call(name, entry['arguments'])
                # Validate original row shapes before truncating malformed tails.
                discovery_records(entry, data)
                source = data.get('_source')
                if isinstance(source, dict) and 'project_id' in source and source['project_id'] != args.project_id:
                    raise DiscoveryError('Tool source project_id does not match request', 'wrong_project')
                data, truncated = bounded_payload(data, discovery['candidate_limit_per_query'])
                hits, assemblies = discovery_records(entry, data)
                if data.get('project_id', args.project_id) != args.project_id:
                    raise DiscoveryError('Tool payload project_id does not match request')
                if data.get('ready') is False or any(
                        isinstance(data.get(key), dict) and data[key].get('ready') is False
                        for key in ('qdrant', '_source')):
                    raise DiscoveryError('Search backend reports not ready')
                context = separate_context(entry, data)
                successes += 1
                call['status'] = 'complete'
                if entry['tool'] == 'mcm_search_application_domains':
                    result_kind = 'domain_record_hint'
                elif entry['tool'] in CONTEXT_TOOLS:
                    result_kind = 'context'
                else:
                    result_kind = 'part_hint'
                saved = {'label': entry['label'], 'tool': name,
                         'arguments': entry['arguments'], 'hits': len(hits),
                         'results': hits, 'assembly_context': assemblies,
                         'result_kind': result_kind, 'payload': data}
                if truncated:
                    saved['truncated'] = True
                    report['skipped'].append({'tool': entry['tool'], 'label': entry['label'],
                                              'reason': 'payload_truncated'})
                if context:
                    saved['context'] = context
                report[entry['bucket']].append(saved)
                return context
            except DiscoveryError as exc:
                call['error'] = str(exc)
                call['error_category'] = exc.category
                report['errors'].append({'tool': entry['tool'], 'label': entry['label'], 'error': str(exc),
                                         'error_category': exc.category})
                return {}

        executed = set()
        if harvest:
            harvested_contexts = []
            for entry in [row for row in plan if row['tool'] in CONTEXT_ONLY_TOOLS]:
                key = (entry['tool'], entry['label'])
                if attempts >= discovery_limit:
                    report['skipped'].append({**entry, 'reason': 'budget_exhausted'})
                    executed.add(key)
                    continue
                context = run_entry(entry)
                executed.add(key)
                if context:
                    harvested_contexts.append(context)
            extras = [phrase for phrase in harvest_seed_phrases(harvested_contexts)
                      if phrase.lower() not in {seed.lower() for seed in discovery['seed_phrases']}]
            if extras:
                plan, _ = plan_calls(args.project_id, discovery, extra_seeds=extras)
            remainder = [row for row in plan if (row['tool'], row['label']) not in executed]
            plan = [row for row in plan if (row['tool'], row['label']) in executed] + rotate_plan(remainder)

        for entry in plan:
            key = (entry['tool'], entry['label'])
            if key in executed:
                continue
            if attempts >= discovery_limit:
                report['skipped'].append({**entry, 'reason': 'budget_exhausted'})
                continue
            run_entry(entry)
            executed.add(key)
        report['status'] = ('partial' if successes else 'failed') if report['errors'] or report['skipped'] else 'complete'
    except (DiscoveryError, OSError, ValueError, KeyError, TypeError) as exc:
        # Filesystem/config errors are categorized without echoing file contents.
        error = str(exc) if isinstance(exc, DiscoveryError) else f'Invalid config or local I/O: {type(exc).__name__}'
        report['errors'].append({'stage': 'setup', 'error': error})
        report['skipped'].extend({**entry, 'reason': 'setup_failed'} for entry in plan)
    report['finished_at'] = datetime.now(timezone.utc).isoformat()
    report['stats'] = {'mcp_calls': attempts, 'budget': budget, 'planned_calls': len(plan),
                       'lookup_reserve': reserve, 'discovery_call_limit': discovery_limit,
                       'successful_calls': successes, 'errors': len(report['errors']),
                       'skipped': len(report['skipped']),
                       'budget_remaining': max(0, budget - attempts) if budget else 0}
    atomic_write(args.output, report)
    print(f"Discovery {report['status']}: {successes}/{len(plan)} calls succeeded; {args.output}")
    return {'complete': 0, 'partial': 2, 'failed': 1}[report['status']]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('project-id', 'domain', 'domain-config', 'output'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--budget', type=positive, help='Shared discovery and identity lookup budget')
    parser.add_argument('--lookup-reserve', type=int, help='Calls reserved for identity lookup; defaults to registry cap. Zero explicitly requests discovery-only.')
    parser.add_argument('--part-count', type=positive)
    parser.add_argument('--registry', default=str(Path(__file__).with_name('registry.json')))
    parser.add_argument('--timeout', type=positive, default=120)
    parser.add_argument('--mcp-url', default=os.getenv('MCP_URL') or os.getenv('AI_GATEWAY_URL') or 'http://127.0.0.1:8000')
    parser.add_argument('--api-key', default=os.getenv('MCP_API_KEY') or os.getenv('AI_GATEWAY_API_KEY') or 'local-dev-key',
                        help='Prefer an environment variable; this flag is retained for compatibility')
    args = parser.parse_args(argv)
    if not args.project_id.strip() or not re.fullmatch(r'[a-z][a-z0-9_]*', args.domain):
        parser.error('project-id must be nonempty and domain must be a domain key')
    try:
        return discover(args)
    except OSError:
        print('ERROR: could not atomically write discovery report', file=sys.stderr)
        return 1


if __name__ == '__main__':
    # Python runs from stdin; locate the adjacent registry from the bash path.
    __file__ = str(Path(sys.argv.pop(1)) / 'extract-discover.sh')
    sys.exit(main())
DISCOVERY_PYTHON
