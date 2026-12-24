#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 - "$script_dir" "$@" <<'ORCHESTRATION_PYTHON'
"""Bounded project-scoped, single-domain extraction. No implicit publication."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import types
import uuid

BASE = Path(sys.argv.pop(1))
def inline(name, marker):
    p = BASE / name
    m = types.ModuleType(name); m.__file__ = str(p)
    exec(compile(p.read_text().split("<<'" + marker + "'\n", 1)[1].rsplit('\n' + marker, 1)[0], str(p), 'exec'), m.__dict__)
    return m
d = inline('extract-discover.sh', 'DISCOVERY_PYTHON')
r = inline('extract-resolve-parts.sh', 'RESOLVE_PYTHON'); r.bind(BASE)
handoff = inline('extract-review-handoff.sh', 'HANDOFF_PYTHON')
class GateError(Exception): pass
class ReviewCapacityError(GateError): pass
class ReviewAttemptUnusable(GateError): pass

def review_capacity(ok,message):
    if not ok:raise ReviewCapacityError(message)

# Fixed reviewer instruction. Byte limits apply to this prefix plus the JSON payload.
REVIEW_PROMPT_PREFIX='Return exactly one JSON object. No analysis, Markdown or fences. Copy every required_checked_fields entry, including empty metadata fields. Review all substantive fields, not only the statement. Treat missing context as unknown, never as proof. Input data follows:\n'

def review_limits(registry):
    limits=registry['execution']['claim_review']
    required=('max_items_per_batch','max_source_reads_per_batch','context_lines_each_side','max_input_bytes','timeout_seconds','max_review_model_calls_per_batch','max_review_groups_per_batch')
    require(all(type(limits.get(key)) is int and limits[key]>=0 for key in required),'Invalid claim-review limits')
    require(limits['max_review_groups_per_batch']<=limits['max_review_model_calls_per_batch'],'Review groups cannot exceed the model-call allowance')
    return limits

def review_prompt_size(packet):
    return len((REVIEW_PROMPT_PREFIX+json.dumps(packet)).encode())

def evidence_span(ev,radius):
    lines=ev['quote'].splitlines()
    start=max(1,ev['line_number']-radius)
    end=ev['line_number']+len(lines)-1+radius
    return (ev['file_path'],start,end)

def source_cache_id(project,file_path,start,end):
    identity=json.dumps([project,file_path,start,end],separators=(',',':'))
    return hashlib.sha256(identity.encode()).hexdigest()+'.json'

def covering_window(window,available):
    file_path,start,end=window
    containers=[row for row in available if row[0]==file_path and row[1]<=start and row[2]>=end]
    if not containers:return None
    return min(containers,key=lambda row:(row[2]-row[1],row[1],row[2]))

def quote_matches(ev,context):
    if not (context['file_path']==ev['file_path'] and context['start_line']<=ev['line_number']<=context['end_line']):return False
    lines=context['content'].splitlines()
    offset=ev['line_number']-context['start_line']
    snippet='\n'.join(lines[offset:offset+len(ev['quote'].splitlines())])
    return ev['quote'].strip() in snippet

def make_review_packet(identity,items,contexts):
    # contexts is an ordered list of exact cached windows used by these items.
    order=[]
    index={}
    links={item['item_key']:[] for item in items}
    for item in items:
        for window in item.get('_review_windows',[]):
            if window not in index:
                index[window]=len(order);order.append(window)
            key='s'+str(index[window])
            if key not in links[item['item_key']]:links[item['item_key']].append(key)
    clean=[]
    for item in items:
        row=json.loads(json.dumps(item));row.pop('_review_windows',None);clean.append(row)
    packet={**identity,'items':clean,'required_checked_fields':{item['item_key']:['item_name','statement']+['fields.'+k for k in item['fields']] for item in clean},'item_source_refs':links,'source_context':{}}
    for number,window in enumerate(order):
        packet['source_context']['s'+str(number)]=contexts[window]
    packet['input_sha256']=encoded(packet)
    return packet

def aggregate_reviewed_sources(packets):
    # Group-local keys such as s0 are not identities. Keep every distinct reviewed window once.
    found={}
    for packet in packets:
        for context in packet.get('source_context',{}).values():
            require(isinstance(context,dict) and all(key in context for key in ('file_path','start_line','end_line','content')),'Incomplete reviewed source window')
            window=(context['file_path'],context['start_line'],context['end_line'])
            if window in found:
                require(found[window]['content']==context['content'],'Reviewed source windows for the same range disagree')
                continue
            found[window]={'file_path':context['file_path'],'start_line':context['start_line'],'end_line':context['end_line'],'content':context['content']}
    return {'w%03d'%index:found[window] for index,window in enumerate(sorted(found))}

def progress(message):
    print(time.strftime('[%H:%M:%S] ')+message,file=sys.stderr,flush=True)

def review_diagnostic(row, path):
    decisions=row.get('review',{}).get('decisions',[])
    blocked=[d for d in decisions if d.get('decision')!='keep']
    progress(f"REVIEW BLOCKED: {len(blocked)}/{len(decisions)} records need correction; report={path}")
    for decision in blocked:
        progress(str(decision.get('item_key'))+' ['+str(decision.get('decision'))+']: '+str(decision.get('reason','No reason supplied')))
    progress('NEXT: inspect source and prepare a reviewed correction. Re-running this checkpoint will not repair content; publication remains blocked.')


def require(condition, message):
    if not condition: raise GateError(message)
def read(path): return json.loads(Path(path).read_text())
def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def encoded(value): return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
def nonempty(value): return isinstance(value, str) and bool(value.strip())
def integer(value): return type(value) is int and value >= 0

def file_diverse(chosen, catalog, limit):
    """Keep at most half of the slot count from one source file.

    catalog maps an identity to its file path, in fallback order. When every
    supplied path is the same file, the choice is left unchanged.
    """
    if limit <= 0:
        return []
    paths = {key: path for key, path in catalog}
    distinct = {path for path in paths.values() if path}
    ordered = [key for key in chosen if key in paths]
    if len(distinct) <= 1:
        return ordered[:limit]
    cap = max(1, limit // 2)
    counts = {}
    kept = []
    seen = set()

    def accept(key):
        path = paths.get(key) or ''
        if counts.get(path, 0) >= cap:
            return False
        counts[path] = counts.get(path, 0) + 1
        kept.append(key)
        seen.add(key)
        return True

    for key in ordered:
        if key not in seen:
            accept(key)
        if len(kept) >= limit:
            return kept[:limit]
    target = min(len(ordered), limit)
    for key in paths:
        if len(kept) >= target:
            break
        if key not in seen:
            accept(key)
    return kept


def selection(raw, parts, run_id, project, domain):
    require(isinstance(raw, dict) and (raw.get('run_id'), raw.get('project_id'), raw.get('domain_key')) == (run_id, project, domain), 'Selector identity mismatch')
    rows = raw.get('decisions'); known = {p['part_id']: p for p in parts}
    require(isinstance(rows, list), 'Selector must return a decision list')
    seen = set(); kept = []; accepted = []; ignored = []
    for row in rows:
        require(isinstance(row, dict), 'Invalid selector decision')
        key = row.get('part_id')
        if key not in known:
            ignored.append(key)
            continue
        if key in seen:
            progress(f'SELECTOR WARNING domain={domain}: duplicate part_id {key}; keeping first decision')
            continue
        require(type(row.get('keep')) is bool and nonempty(row.get('reason')), 'Invalid selector decision for ' + str(key))
        seen.add(key)
        accepted.append(row)
    if ignored:
        shown = ', '.join(str(key) for key in ignored)
        noun = 'part id is' if len(ignored) == 1 else 'part ids are'
        progress(
            f'SELECTOR WARNING domain={domain}: {len(ignored)} {noun} not in the confirmed set'
            f' ({shown}); continuing with the remaining decisions'
        )
        raw['ignored_part_ids'] = [str(key) for key in ignored]
    catalog = [(row['part_id'], known[row['part_id']]['file_path']) for row in accepted]
    preferred = [row['part_id'] for row in accepted if row['keep']]
    diverse = file_diverse(preferred, catalog, len(known))
    diverse_set = set(diverse)
    for row in accepted:
        if row['keep'] and row['part_id'] not in diverse_set:
            row['keep'] = False
            row['reason'] = row['reason'] + ' One source file already filled half the slots.'
        elif (not row['keep']) and row['part_id'] in diverse_set:
            row['keep'] = True
            row['reason'] = row['reason'] + ' Kept so one source file does not fill the slots.'
    for key in diverse:
        part = known[key]
        kept.append({'id': key, 'name': part['name'], 'file_path': part['file_path']})
    return kept

def validate_batch(data, expected, config, gates, project, actor_keys):
    require(isinstance(data, dict) and data.get('project_id') == project and data.get('domain_key') == config['domain_key'] and data.get('batch_id') == expected['batch_id'], 'Batch identity mismatch')
    candidates = {p['id']: p for p in expected['candidates']}
    items, rejected = data.get('items'), data.get('rejected')
    require(isinstance(items, list) and isinstance(rejected, list), 'Batch requires items and rejected arrays')
    seen = set(); cited = set(); refused = set()
    categories = {c['key'] for c in config['categories']}
    for item in items:
        require(isinstance(item, dict) and all(k in item for k in ('item_key','item_name','statement','category_key','confidence','fields','evidence','relationships')), 'Incomplete item')
        key = item['item_key']
        require(isinstance(key, str) and re.fullmatch(re.escape(config['key_prefix']) + r'-[a-z0-9]+(?:-[a-z0-9]+)*', key) and key not in seen, 'Invalid or duplicate item prefix/key')
        seen.add(key)
        require(nonempty(item['item_name']) and nonempty(item['statement']) and item['category_key'] in categories and item['confidence'] in ('observed','inferred'), 'Invalid item attributes')
        require(isinstance(item['fields'], dict) and all(k in item['fields'] for k in config['item_fields']), 'Missing item fields')
        require(item['relationships'] == [], 'Batch relationships must be empty')
        if config['domain_key'] == 'process_flow':
            actor = item['fields'].get('actor_key')
            require(actor in actor_keys or (actor == '' and not actor_keys), 'Actor key is not in the published prerequisite set')
        evidence = item['evidence']
        require(isinstance(evidence, list) and 1 <= len(evidence) <= gates['maximum_evidence_per_item'], 'Invalid evidence count')
        for ev in evidence:
            require(isinstance(ev, dict) and all(k in ev for k in ('part_id','part_name','role','quote','file_path','line_number','enclosing_symbol')), 'Incomplete evidence')
            part = candidates.get(ev['part_id'])
            require(part is not None and ev['file_path'] == part['file_path'] and ev['part_name'] == part['name'], 'Evidence not tied to supplied Part identity')
            require(ev['role'] in config['evidence_roles'] and nonempty(ev['enclosing_symbol']) and type(ev['line_number']) is int and ev['line_number'] > 0 and isinstance(ev['quote'], str) and len(ev['quote']) >= gates['minimum_quote_characters'], 'Invalid evidence role/span/quote')
            cited.add(ev['part_id'])
    for row in rejected:
        require(isinstance(row, dict) and row.get('candidate_id') in candidates and nonempty(row.get('reason')), 'Invalid rejected candidate')
        require(row['candidate_id'] not in refused, 'Duplicate rejected candidate')
        refused.add(row['candidate_id'])
    require(not cited.intersection(refused) and cited.union(refused) == set(candidates), 'Batch silently dropped or double-accounted candidates')
    stats = data.get('stats')
    require(isinstance(stats, dict) and all(type(stats.get(k)) is int and stats[k] == v for k,v in {'candidates_in':len(candidates),'candidates_extracted':len(cited),'candidates_rejected':len(refused)}.items()), 'Batch accounting mismatch')
    return data

def finish_accepted(data, keep, expected, config, gates, project, actors, extra_omitted=None, outcome_by_key=None):
    # Hold a record that still points at an omitted same-domain record. Do not edit its fields.
    keep=set(keep);extra=set(extra_omitted or ())
    keys={i['item_key'] for i in data['items']}
    while True:
        removed={i['item_key'] for i in data['items'] if i['item_key'] in keep and isinstance(i['fields'].get('depends_on_element_keys'),list) and any((k in keys and k not in keep) or k in extra for k in i['fields']['depends_on_element_keys'])}
        if not removed:break
        keep-=removed
    if outcome_by_key is not None:
        for key,row in outcome_by_key.items():
            if row.get('outcome')=='accepted' and key not in keep:
                row['outcome']='needs_context';row['reason']='Accepted record depends on an omitted same-domain record'
    selected=json.loads(json.dumps(data));selected['items']=[i for i in data['items'] if i['item_key'] in keep]
    cited={e['part_id'] for i in selected['items'] for e in i['evidence']}
    rejected=[]
    for part in expected['candidates']:
        if part['id'] in cited:continue
        reason='No retained supported record after bounded automated review'
        if outcome_by_key is not None:
            related=[i['item_key'] for i in data['items'] if any(ev['part_id']==part['id'] for ev in i['evidence'])]
            kinds={outcome_by_key[key]['outcome'] for key in related if key in outcome_by_key}
            if kinds and kinds<={'unreviewed_capacity','unreviewed_contract_error','needs_context'}:
                reason='Unreviewed within the shared review budget; not a rejection'
        rejected.append({'candidate_id':part['id'],'reason':reason})
    selected['rejected']=rejected
    selected['stats'].update(candidates_in=len(expected['candidates']),candidates_extracted=len(cited),candidates_rejected=len(rejected),items_emitted=len(selected['items']))
    validate_batch(selected,expected,config,gates,project,actors)
    return selected

def accepted_subset(data, packet, review, expected, config, gates, project, actors, extra_omitted=None, outcome_by_key=None):
    validate_review(review,packet)
    require(data['items']==packet['items'],'Review packet differs from candidate content')
    keep={d['item_key'] for d in review['decisions'] if d['decision']=='keep'}
    return finish_accepted(data,keep,expected,config,gates,project,actors,extra_omitted,outcome_by_key)

def validate_revision(items, original, review):
    require(isinstance(items,list) and len(items)==len(original),'Revision changed item count')
    old={i['item_key']:i for i in original};decisions={d['item_key']:d['decision'] for d in review['decisions']};seen=set()
    for item in items:
        require(isinstance(item,dict) and item.get('item_key') in old and item['item_key'] not in seen,'Revision changed identity')
        key=item['item_key'];seen.add(key);before=old[key]
        require(set(item)==set(before) and isinstance(item.get('fields'),dict) and set(item['fields'])==set(before['fields']),'Revision changed schema')
        require(all(item[k]==v for k,v in before.items() if k not in ('item_name','statement','fields')),'Revision changed evidence or identity')
        require(decisions[key]!='keep' or item==before,'Revision changed an accepted item')
    return items

def validate_review(raw, packet):
    require(isinstance(raw,dict) and all(raw.get(k)==packet[k] for k in ('run_id','project_id','domain_key','batch_id','input_sha256')), 'Review input identity mismatch')
    items={i['item_key']:i for i in packet['items']}
    rows=raw.get('decisions')
    require(isinstance(rows,list) and len(rows)==len(items), 'Review must account for every item')
    seen=set()
    for row in rows:
        require(isinstance(row,dict) and isinstance(row.get('item_key'),str) and row['item_key'] in items and row['item_key'] not in seen, 'Invalid or duplicate review item')
        key=row['item_key']; seen.add(key); item=items[key]
        expected=['item_name','statement']+['fields.'+k for k in item['fields']]
        fields=row.get('checked_fields'); refs=row.get('source_refs'); issues=row.get('issues')
        require(isinstance(fields,list) and all(isinstance(x,str) for x in fields) and sorted(fields)==sorted(expected), 'Review omitted or duplicated claim fields')
        supplied=set(packet.get('source_context',{})) or {ref for values in packet['item_source_refs'].values() for ref in values}
        require(isinstance(refs,list) and refs and all(isinstance(x,str) and x in supplied for x in refs) and len(refs)==len(set(refs)), 'Review cites unknown source context')
        require(bool(set(refs).intersection(packet['item_source_refs'][key])), 'Review lacks source context attached to this item')
        require(row.get('decision') in ('keep','narrow','reject') and nonempty(row.get('reason')) and isinstance(issues,list) and all(nonempty(x) for x in issues), 'Malformed review decision')
        require((row['decision']=='keep') == (len(issues)==0), 'Review issues contradict decision')
    return all(row['decision']=='keep' for row in rows)

def tool_result(events, tool, project, domain):
    calls = [e['part'] for e in events if e.get('type') == 'tool_use']
    require(all(part.get('tool') == tool for part in calls), 'Unexpected wrapper tool')
    if len(calls) > 1:
        for c in calls:
            ca=c.get('state',{}).get('input',{})
            require(ca.get('project_id')==project and ca.get('domain')==domain, 'Repeated wrapper call changed scope')
        progress(f'AGENT WARNING: {tool} called {len(calls)} times instead of once; using first result')
    require(len(calls) >= 1, 'Expected at least one ' + tool + ' invocation')
    part = calls[0]; state = part.get('state', {}); args = state.get('input', {})
    require(state.get('status') == 'completed' and args.get('project_id') == project and args.get('domain') == domain and not args.get('output_dir'), 'Wrapper invocation failed or changed scope')
    raw = state.get('output')
    try: body = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError: raise GateError('Wrapper output is not structured JSON')
    require(isinstance(body, dict) and body.get('success') is True and body.get('project_id') == project and not body.get('error'), 'Wrapper reported structured failure')
    rows = body.get('domains')
    require(isinstance(rows, list) and len(rows) == 1 and rows[0].get('domain_key') == domain, 'Wrapper returned unexpected domain scope')
    return rows[0]

def preserve_reviewed_relationships(items, reviewed):
    # Consolidator may infer cross-domain edges early. Defer those to final linking.
    clean=json.loads(json.dumps(items));expected={i['item_key']:i for i in reviewed}
    require(len(clean)==len(expected) and {i['item_key'] for i in clean}==set(expected),'Consolidation changed item identities')
    for item in clean:item['relationships']=expected[item['item_key']]['relationships']
    require(canonical_items(clean)==canonical_items(reviewed),'Consolidation changed reviewed claims; publication blocked')
    return clean

def canonical_items(items):
    # Evidence and relationship entries are unordered; claim arrays remain ordered.
    rows = json.loads(json.dumps(items))
    for row in rows:
        for field in ('evidence', 'relationships'):
            if field in row:
                row[field] = sorted(row[field], key=lambda value: json.dumps(value, sort_keys=True))
    return sorted(rows, key=lambda row: row['item_key'])

def publication_result(row, count):
    require(row.get('items_upserted') == count and row.get('items_skipped') == 0, 'Graph publication incomplete')
    require(not row.get('vectors_error') and row.get('vectors_upserted') == count, 'Graph may be published but vectors incomplete; do not retry automatically')

class Runner:
    def __init__(self, args):
        self.a = args; self.workspace = Path(args.workspace).resolve()
        self.config = read(BASE/'domains'/f'{args.domain}.json'); self.registry = read(BASE/'registry.json')
        self.root = self.workspace/'.legacyleap/extraction/output'/args.project_id/args.domain
        self.work = self.root/'.orchestration'; self.state_path = self.work/'run.json'
        self.state = None; self.client = None
    def save(self): d.atomic_write(self.state_path, self.state)
    def remote(self, name, **arguments):
        if self.client is None:
            self.client = d.Client(self.a.mcp_url, os.getenv('MCP_API_KEY') or os.getenv('AI_GATEWAY_API_KEY') or 'local-dev-key', self.a.timeout)
            self.names = self.client.connect()
        result = self.client.call(d.resolve_tool(self.names, name), {'project_id': self.a.project_id, **arguments})
        scope = result.get('project_id', result.get('_source', {}).get('project_id'))
        require(scope == self.a.project_id, 'MCP scope not confirmed')
        return result
    def reference_agent(self, name):
        profile = BASE.parents[1]/'agents'/f'{name}.md'
        if profile.is_file(): return profile
        installed_root = BASE.parents[2]/'agent'
        matches = list(installed_root.rglob(name+'.md'))
        require(len(matches) == 1, 'Reference agent missing or duplicate: '+name)
        return matches[0]
    def fingerprints(self):
        paths = [BASE/'registry.json', BASE/'schema.json', BASE/'domains'/f'{self.a.domain}.json', BASE/'extract-discover.sh', BASE/'extract-resolve-parts.sh', BASE/'extract-orchestrate.sh', BASE/'extract-review-handoff.sh']
        agent_root = BASE.parents[1]/'agents'
        paths += [self.reference_agent(name) for name in ('extraction-hint-selector','extraction-candidate-selector','extraction-batch-runner','extract-application-domain-batch','consolidate-domain','extend-meta-model','extraction-claim-reviewer','extraction-claim-reviser')]
        return {str(p):digest(p) for p in paths}
    def installed(self):
        installed = self.workspace/'.legacyleap/scripts/leap-os/extraction'
        for p in [BASE/'registry.json',BASE/'schema.json',BASE/'domains'/f'{self.a.domain}.json']:
            require((installed/p.relative_to(BASE)).is_file() and digest(installed/p.relative_to(BASE)) == digest(p), 'Workspace extraction configuration is missing or stale')
        for name in ('extraction-hint-selector','extraction-candidate-selector','extraction-batch-runner','extract-application-domain-batch','consolidate-domain','extend-meta-model','extraction-claim-reviewer','extraction-claim-reviser'):
            matches = list((self.workspace/'.legacyleap/agent').rglob(name+'.md'))
            require(len(matches) == 1 and digest(matches[0]) == digest(self.reference_agent(name)), 'Installed agent missing, duplicate or stale: ' + name)
        require(any((self.workspace/'.legacyleap/skills').rglob('legacyleap-mcm/SKILL.md')) or any((self.workspace/'.legacyleap/skill').rglob('legacyleap-mcm/SKILL.md')), 'Install legacyleap-mcm skill before extraction')
    def ask(self, agent, prompt, label, timeout=300):
        log = self.work/(label+'.jsonl'); err = self.work/(label+'.stderr')
        command = [self.a.tui_bin,'run','--format','json','--agent',agent,'-m',self.a.model,prompt]
        with log.open('w') as stdout, err.open('w') as stderr:
            process = subprocess.Popen(command,cwd=self.workspace,env={**os.environ, 'PWD':str(self.workspace)},stdout=stdout,stderr=stderr,start_new_session=True)
            progress(f'AGENT START domain={self.a.domain} stage={label} agent={agent} pid={process.pid} log={log} stderr={err}')
            started=time.monotonic()
            try:
                while True:
                    remaining=timeout-(time.monotonic()-started)
                    if remaining<=0:raise subprocess.TimeoutExpired(command,timeout)
                    try:
                        code=process.wait(timeout=min(30,remaining));break
                    except subprocess.TimeoutExpired:
                        if time.monotonic()-started>=timeout:raise
                        progress(f'AGENT RUNNING stage={label} agent={agent} pid={process.pid} elapsed={int(time.monotonic()-started)}s log={log}')
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGTERM)
                try: process.wait(timeout=10)
                except subprocess.TimeoutExpired: os.killpg(process.pid, signal.SIGKILL); process.wait()
                raise GateError('Agent timed out; invocation outcome requires review')
        progress(f'AGENT END stage={label} pid={process.pid} exit={code}')
        require(code == 0, 'TUI process failed; inspect ' + str(err))
        try: events = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
        except ValueError: raise GateError('TUI stdout is not a JSON event stream')
        require(events and all(isinstance(e,dict) and e.get('type') != 'error' for e in events), 'TUI returned an error event')
        require(len({e.get('sessionID') for e in events}) == 1 and nonempty(events[0].get('sessionID')), 'Ambiguous TUI session events')
        require(not any(e.get('part',{}).get('state',{}).get('status') == 'error' for e in events), 'Agent tool failed')
        self.state.setdefault('sessions',{})[label] = events[0]['sessionID']; self.save()
        return events
    def step(self, name, action, artifacts, retryable=False):
        stages = self.state['stages']; previous = stages.get(name)
        if previous and previous['status'] == 'complete':
            require(all(Path(p).is_file() and digest(p) == h for p,h in previous['artifacts'].items()), 'Checkpoint artifact changed: ' + name)
            progress(f'STAGE REUSE domain={self.a.domain} stage={name}')
            return
        if previous:
            require(previous['status'] == 'failed' and retryable and previous['attempts'] < 2 and self.a.retry_failed, 'Stage cannot be automatically replayed: ' + name)
        progress(f'STAGE START domain={self.a.domain} stage={name}')
        stages[name] = {'status':'running','attempts':previous['attempts']+1 if previous else 1,'started_at':time.time()}; self.save()
        try:
            action()
            require(all(p.is_file() for p in artifacts), 'Stage did not create expected artifacts')
            stages[name].update(status='complete',artifacts={str(p):digest(p) for p in artifacts})
        except Exception as exc:
            progress(f'STAGE FAILED domain={self.a.domain} stage={name}: {exc}; checkpoint={self.state_path}')
            stages[name]['status'] = 'failed'; self.save(); raise
        self.save()
        progress(f'STAGE DONE domain={self.a.domain} stage={name}')
    def prerequisites(self):
        data = self.remote('mcm_list_application_domains'); rows = data.get('domains')
        require(isinstance(rows,list), 'Invalid published domain roster')
        indexed = {row['domain_key']:row for row in rows}
        needed = list(self.registry['execution']['domain_dependencies'].get(self.a.domain,[]))
        if self.a.domain in self.registry['phases']['business']:
            needed = list(dict.fromkeys(self.registry['phases']['technical']+needed))
        context=[]; actors=[]; stamps={}
        for domain in needed:
            row=indexed.get(domain,{})
            if domain not in indexed and domain in getattr(self.a,'unavailable_domain',[]):
                stamps[domain]={'unavailable':True};progress('CONTEXT GAP: '+domain+'; continuing without invented prerequisite records');continue
            require(nonempty(row.get('run_id')) and integer(row.get('record_count')) and row.get('item_count') == row['record_count'] and row.get('records_without_evidence') == 0, 'Incomplete prerequisite: '+domain)
            stamps[domain] = row
            limit = 300 if domain == 'actor' else self.registry['execution']['technical_context_max_records_per_domain']
            bundle = self.remote('mcm_get_domain_bundle',domain_key=domain,max_records=limit,offset=0,evidence_per_record=1,detail='standard')
            require(bundle.get('domain',{}).get('domain_key') == domain and bundle['domain'].get('run_id') == row['run_id'], 'Prerequisite bundle scope or generation changed')
            groups = bundle.get('records_by_category')
            require(isinstance(groups,list) and all(isinstance(g,dict) and isinstance(g.get('records'),list) for g in groups),'Invalid prerequisite bundle records')
            records = {'records':[item for group in groups for item in group['records']], '_pagination':bundle.get('_pagination',{})}
            if domain == 'actor':
                require(not records.get('_pagination',{}).get('has_more') and len(records['records']) == row['record_count'], 'Actor roster must be complete (maximum 300)')
                actors = [x['item_key'] for x in records['records']]
            else:
                for x in records['records'][:limit]:
                    context.append({'domain_key':domain,'item_key':x.get('item_key'),'item_name':x.get('item_name'),'statement':x.get('statement')})
        return {'prerequisites':stamps,'actor_keys':actors,'technical_context':context[:self.registry['execution']['technical_context_max_total_lines']]}
    def preflight(self):
        value = self.prerequisites()
        count = getattr(self.a, 'part_count', None)
        if type(count) is not int or count <= 0:
            stats=self.remote('mcm_get_project_statistics'); count=stats.get('overview',{}).get('total_parts') if isinstance(stats, dict) else None
        require(type(count) is int and count > 0,'Project has no confirmed Part count')
        value['part_count']=count; d.atomic_write(self.work/'preflight.json',value)
    def check_prerequisites(self, strict=True):
        old=read(self.work/'preflight.json'); current=self.prerequisites()
        if old['prerequisites']==current['prerequisites'] and old['actor_keys']==current['actor_keys']:
            return
        if strict:
            require(False, 'Prerequisites changed; do not resume with stale context')
        progress(f'PREREQUISITES CHANGED domain={self.a.domain}; continuing with original extraction context')
    def discover(self):
        saved = getattr(self.a, 'discovery_report', None)
        if saved:
            report = read(Path(saved))
            require(report.get('schema_version') == 2 and report.get('project_id') == self.a.project_id and report.get('domain_key') == self.a.domain, 'Saved discovery scope/schema mismatch')
            require(report.get('status') in ('complete', 'partial'), 'Saved discovery failed')
            stats = report.get('stats', {})
            require(all(type(stats.get(k)) is int and stats[k] >= 0 for k in ('budget','mcp_calls','budget_remaining')), 'Invalid saved discovery budget')
            require(stats['mcp_calls'] <= stats['budget'] and stats['budget_remaining'] == stats['budget'] - stats['mcp_calls'], 'Saved discovery budget mismatch')
            self.state['discovery_import'] = {'path':str(Path(saved).resolve()), 'sha256':digest(Path(saved))}
            self.save()
            d.atomic_write(self.work/'discovery.json', report)
            return
        args=argparse.Namespace(project_id=self.a.project_id,domain=self.a.domain,domain_config=str(BASE/'domains'/f'{self.a.domain}.json'),output=str(self.work/'discovery.json'),budget=None,part_count=read(self.work/'preflight.json')['part_count'],registry=str(BASE/'registry.json'),lookup_reserve=None,mcp_url=self.a.mcp_url,api_key=os.getenv('MCP_API_KEY') or os.getenv('AI_GATEWAY_API_KEY') or 'local-dev-key',timeout=self.a.timeout)
        code=d.discover(args); require(code in (0,2),'Discovery failed; no automatic replay of consumed budget')
    def shortlist(self):
        discovery=read(self.work/'discovery.json')
        queue,rejections,excluded=r.collect(discovery)
        cap=discovery.get('identity_cap')
        if type(cap) is not int or cap<=0:
            cap=self.registry['execution']['discovery_id_lookups_per_domain']
        limit=min(discovery['stats']['budget_remaining'], cap)
        require(limit>0 and queue,'No usable hints or identity lookup capacity')
        candidates=[]
        for index,item in enumerate(queue):
            metadata=[]
            for rows in discovery.values():
                if not isinstance(rows,list):continue
                for row in rows:
                    if not isinstance(row,dict) or row.get('result_kind')!='part_hint':continue
                    for hit in row['results']:
                        if r.minimal_hint(hit)==item['hint']:
                            metadata.append({key:str(hit[key])[:500] for key in ('kind','type','intent','layer','match_type') if key in hit})
            candidates.append({'hint_key':f'h{index:04d}','hint':item['hint'],'metadata':metadata[:2]})
        # Bound model context without silently granting more lookup capacity.
        visible=candidates[:self.config['discovery']['max_unique_candidates']]
        prompt={'run_id':self.state['run_id'],'project_id':self.a.project_id,'domain_key':self.a.domain,'extraction_query':self.config['extraction_query'],'lookup_limit':limit,'hints':visible}
        events=self.ask('extraction-hint-selector',json.dumps(prompt),'shortlist')
        require(not any(e.get('type')=='tool_use' for e in events),'Hint selector must not use tools')
        texts=[e['part']['text'] for e in events if e.get('type')=='text']
        require(len(texts)==1,'Hint selector must return exactly one response')
        try:raw=json.loads(texts[0])
        except json.JSONDecodeError:
            raw,_=json.JSONDecoder().raw_decode(texts[0].strip())
            progress(f'SHORTLIST WARNING domain={self.a.domain}: response contained trailing data; used first JSON object')
        keys=raw.get('selected_hint_keys')
        require((raw.get('run_id'),raw.get('project_id'),raw.get('domain_key'))==(self.state['run_id'],self.a.project_id,self.a.domain),'Shortlist identity mismatch')
        require(isinstance(keys,list) and all(isinstance(k,str) for k in keys) and nonempty(raw.get('reason')),'Invalid shortlist')
        keys=list(dict.fromkeys(keys)); raw['selected_hint_keys']=keys
        require(len(keys)<=limit,'Invalid shortlist')
        if not keys:
            raw.update(eligible_hints=len(candidates),visible_hints=len(visible),not_shortlisted=len(candidates),input_sha256=digest(self.work/'discovery.json'),local_rejections=rejections)
            discovery['shortlist']=raw;discovery['status']='partial'
            d.atomic_write(self.work/'shortlist.json',raw);d.atomic_write(self.work/'resolution-input.json',discovery)
            d.atomic_write(self.work/'resolution.json',{'project_id':self.a.project_id,'domain_key':self.a.domain,'validated_parts':[],'stats':{'mcp_calls':0,'lookup_budget':0,'planned_lookups':0,'confirmed':0,'rejected':0},'status':'complete'})
            d.atomic_write(self.work/'selection.json',{'run_id':self.state['run_id'],'project_id':self.a.project_id,'domain_key':self.a.domain,'decisions':[]})
            d.atomic_write(self.work/'candidates.json',{'run_id':self.state['run_id'],'project_id':self.a.project_id,'domain_key':self.a.domain,'candidates':[],'upstream_partial':True,'coverage_verified':False})
            d.atomic_write(self.work/'batches.json',[])
            progress(f'EMPTY SHORTLIST domain={self.a.domain}: {raw["reason"]}')
            return
        allowed={row['hint_key']:row for row in visible};require(set(keys)<=set(allowed),'Shortlist invented hint keys')
        catalog=[(row['hint_key'], row['hint'].get('file_path') or '') for row in visible]
        keys=file_diverse(keys, catalog, limit); raw['selected_hint_keys']=keys
        chosen=[allowed[key]['hint'] for key in keys]
        # Preserve original tool buckets and provenance; do not fabricate identities.
        for rows in discovery.values():
            if not isinstance(rows,list):continue
            for row in rows:
                if isinstance(row,dict) and row.get('result_kind')=='part_hint':
                    row['results']=[hit for hit in row['results'] if r.minimal_hint(hit) in chosen]
                    row['hits']=len(row['results'])
        raw.update(eligible_hints=len(candidates),visible_hints=len(visible),not_shortlisted=len(candidates)-len(keys),input_sha256=digest(self.work/'discovery.json'),local_rejections=rejections)
        discovery['shortlist']=raw
        if len(candidates)>len(keys) or rejections:discovery['status']='partial'
        d.atomic_write(self.work/'shortlist.json',raw)
        d.atomic_write(self.work/'resolution-input.json',discovery)

    def resolve(self):
        args=argparse.Namespace(project_id=self.a.project_id,domain=self.a.domain,discovery_report=str(self.work/'resolution-input.json'),output=str(self.work/'resolution.json'),registry=str(BASE/'registry.json'),budget=None,mcp_url=self.a.mcp_url,api_key=os.getenv('MCP_API_KEY') or os.getenv('AI_GATEWAY_API_KEY') or 'local-dev-key',timeout=self.a.timeout)
        require(r.resolve(args) in (0,2),'Identity resolution failed')
    def choose(self):
        report=read(self.work/'resolution.json'); parts=report['validated_parts']
        if not parts:
            progress(f'NO PARTS domain={self.a.domain}: resolution returned zero validated Parts')
            d.atomic_write(self.work/'selection.json',{'run_id':self.state['run_id'],'project_id':self.a.project_id,'domain_key':self.a.domain,'decisions':[]})
            d.atomic_write(self.work/'candidates.json',{'run_id':self.state['run_id'],'project_id':self.a.project_id,'domain_key':self.a.domain,'candidates':[],'upstream_partial':True,'coverage_verified':False})
            d.atomic_write(self.work/'batches.json',[])
            return
        prompt={'run_id':self.state['run_id'],'project_id':self.a.project_id,'domain_key':self.a.domain,'extraction_query':self.config['extraction_query'],'verified_parts':parts,'instruction':'Return only the selection JSON contract. No tools or source claims.'}
        events=self.ask('extraction-candidate-selector',json.dumps(prompt),'selector')
        require(not any(e.get('type')=='tool_use' for e in events),'Selector must not use tools')
        texts=[e['part']['text'] for e in events if e.get('type')=='text']
        require(len(texts)==1,'Selector must return exactly one JSON response')
        raw=json.loads(texts[0]); chosen=selection(raw,parts,self.state['run_id'],self.a.project_id,self.a.domain)
        if not chosen:
            progress(f'NO CANDIDATES domain={self.a.domain}: selector rejected all Parts')
            d.atomic_write(self.work/'selection.json',raw)
            d.atomic_write(self.work/'candidates.json',{'run_id':self.state['run_id'],'project_id':self.a.project_id,'domain_key':self.a.domain,'candidates':[],'upstream_partial':True,'coverage_verified':False})
            d.atomic_write(self.work/'batches.json',[])
            return
        require(len(chosen)<=self.config['discovery']['max_unique_candidates'],'Candidate cap exceeded')
        d.atomic_write(self.work/'selection.json',raw)
        d.atomic_write(self.work/'candidates.json',{'run_id':self.state['run_id'],'project_id':self.a.project_id,'domain_key':self.a.domain,'candidates':chosen,'upstream_partial':self.state['upstream_partial'],'coverage_verified':False})
    def batch_plan(self):
        candidates=read(self.work/'candidates.json')['candidates']; size=self.config['discovery']['batch_size']; exe=self.registry['execution']; pre=read(self.work/'preflight.json'); batches=[]
        for i in range(0,len(candidates),size):
            parts=candidates[i:i+size]; batch_id=f'{self.a.domain}-batch-{i//size+1:03d}'
            budget=min(exe['batch_max_mcp_calls'],len(parts)*exe['max_mcp_calls_per_candidate'])
            batches.append({'batch_id':batch_id,'candidates':parts,'mcp_budget':budget})
        d.atomic_write(self.work/'batches.json',batches)
        for batch in batches:
            prompt={'project_id':self.a.project_id,'domain_key':self.a.domain,**batch,'extraction_query':self.config['extraction_query'],'category_keys':[c['key'] for c in self.config['categories']],'key_prefix':self.config['key_prefix'],'item_fields':self.config['item_fields'],'evidence_roles':self.config['evidence_roles'],'evidence_gates':self.registry['gates'],'actor_keys':pre['actor_keys'],'technical_context':pre['technical_context'],'batch_max_mcp_calls':batch['mcp_budget'],'max_mcp_calls_per_candidate':exe['max_mcp_calls_per_candidate'],'batch_max_wall_clock_minutes':exe['batch_max_wall_clock_minutes'],'batch_max_steps':exe['batch_max_steps'],'required_item_keys':['item_key','item_name','statement','category_key','confidence','fields','evidence','relationships'],'required_evidence_keys':['part_id','part_name','role','quote','file_path','line_number','enclosing_symbol'],'instructions':'Load legacyleap-mcm. Use part_id only, never name lookup. Confidence observed/inferred. Relationships empty. Account for every candidate as extracted or rejected. Do not read configs. Evidence must cite only supplied Parts with exact names and paths. Write the canonical batch path and report it. Metadata-only fallback: if mcm_read_source_file returns empty content (total_lines=0 or content is blank) AND mcm_grep_source_code returns zero matches for a candidate, you MUST still extract at least one item per candidate using mcm_get_symbol_details metadata. Use the Part intent or qualified_name as the quote, start_line as line_number, set confidence to inferred, and add evidence_level: metadata_only to the item fields. Do not reject a candidate solely because source code is unavailable.'}
            d.atomic_write(self.work/(batch['batch_id']+'.prompt.json'),prompt)
    def batch(self, batch):
        path=self.root/'batches'/(batch['batch_id']+'.json')
        require(not path.exists(),'Unexpected existing batch output; preserve for review')
        prompt=(self.work/(batch['batch_id']+'.prompt.json')).read_text()
        events=self.ask('extraction-batch-runner',prompt,batch['batch_id'],self.registry['execution']['batch_max_wall_clock_minutes']*60)
        calls=[e['part'] for e in events if e.get('type')=='tool_use']
        require(len(calls)==1 and calls[0].get('tool')=='task' and calls[0].get('state',{}).get('input',{}).get('subagent_type')=='extract-application-domain-batch','Batch runner must delegate exactly one batch to the expected agent')
        require(path.is_file() and not path.is_symlink(),'Batch did not write canonical output')
        validate_batch(read(path),batch,self.config,self.registry['gates'],self.a.project_id,read(self.work/'preflight.json')['actor_keys'])
    def review_source(self, file_path, start, end):
        # Read-only contextual evidence: scoped request, exact returned path.
        if self.client is None:
            self.client=d.Client(self.a.mcp_url,os.getenv('MCP_API_KEY') or os.getenv('AI_GATEWAY_API_KEY') or 'local-dev-key',self.a.timeout)
            self.names=self.client.connect()
        result=self.client.call(d.resolve_tool(self.names,'mcm_read_source_file'),{'project_id':self.a.project_id,'file_path':file_path,'start_line':start,'end_line':end})
        require(result.get('file')==file_path and isinstance(result.get('content'),str), 'Review source path/content mismatch')
        scope=result.get('project_id',result.get('_source',{}).get('project_id'))
        require(scope in (None,self.a.project_id),'Review source project mismatch')
        showing=result.get('showing','')
        require(isinstance(showing,str) and re.fullmatch(r'[0-9]+-[0-9]+',showing) is not None and int(showing.split('-')[0])==start, 'Review source range mismatch')
        require(len(result['content'].splitlines())<=end-start+1,'Review source exceeded requested range')
        return result['content']
    def review_folder(self, batch_id):
        return self.work/'review'/batch_id
    def review_ledger_path(self, batch_id):
        return self.work/(batch_id+'.review-ledger.json')
    def write_review_ledger(self, ledger):
        d.atomic_write(self.review_ledger_path(ledger['batch_id']),ledger)
        d.atomic_write(self.review_folder(ledger['batch_id'])/'ledger.json',ledger)
    def load_review_ledger(self, batch, batch_hash, limits):
        path=self.review_ledger_path(batch['batch_id'])
        if path.is_file():
            ledger=read(path)
            require(ledger.get('batch_sha256')==batch_hash,'Review ledger does not match the batch')
            require(type(ledger.get('source_reads_attempted')) is int and type(ledger.get('model_invocations_attempted')) is int,'Review ledger counters are invalid')
            stored=ledger.get('limits') or {}
            # A resumed review keeps the original allowance. A smaller current cap can tighten it; a larger one cannot.
            for key in ('max_items_per_batch','max_source_reads_per_batch','max_input_bytes','max_review_model_calls_per_batch','max_review_groups_per_batch','context_lines_each_side','timeout_seconds'):
                if type(stored.get(key)) is int:limits[key]=min(limits[key],stored[key])
            ledger['limits']=limits
            return ledger
        ledger={'version':2,'project_id':self.a.project_id,'domain_key':self.a.domain,'batch_id':batch['batch_id'],'batch_sha256':batch_hash,'planned_source_reads':0,'source_reads_attempted':0,'model_invocations_attempted':0,'limits':limits,'reads':{},'models':{}}
        self.write_review_ledger(ledger)
        return ledger
    def preserve_exact(self, path, payload):
        path.parent.mkdir(parents=True,exist_ok=True)
        if path.exists():
            require(path.read_bytes()==payload,'Original batch bytes changed')
            return
        with path.open('xb') as handle:
            handle.write(payload);handle.flush();os.fsync(handle.fileno())
    def fetch_review_window(self, ledger, limits, file_path, start, end):
        name=source_cache_id(self.a.project_id,file_path,start,end)
        cache=self.review_folder(ledger['batch_id'])/'source-cache'/name
        entry=ledger['reads'].get(name)
        def accept(body):
            digest_value=hashlib.sha256(body['content'].encode()).hexdigest()
            require(body.get('content_sha256')==digest_value== (entry or {}).get('content_sha256',digest_value),'Cached review evidence hash mismatch')
            require(body.get('project_id')==self.a.project_id and body.get('file_path')==file_path and body.get('start_line')==start and body.get('end_line')==end,'Cached review evidence identity mismatch')
            entry['status']='cached';entry['content_sha256']=digest_value
            self.write_review_ledger(ledger)
            return body['content']
        if entry and entry.get('status')=='integrity':
            raise GateError(entry.get('error') or 'Review source integrity failure')
        if cache.is_file() and entry and entry.get('status') in ('cached','intent'):
            return accept(read(cache))
        if entry and entry.get('status') in ('intent','uncertain'):
            entry['status']='uncertain';self.write_review_ledger(ledger);return None
        if ledger['source_reads_attempted']>=limits['max_source_reads_per_batch']:return False
        ledger['source_reads_attempted']+=1
        entry=ledger['reads'][name]={'file_path':file_path,'start_line':start,'end_line':end,'status':'intent'}
        self.write_review_ledger(ledger)
        try:content=self.review_source(file_path,start,end)
        except GateError as exc:
            ledger['reads'][name]['status']='integrity';ledger['reads'][name]['error']=str(exc);self.write_review_ledger(ledger);raise
        body={'project_id':self.a.project_id,'file_path':file_path,'start_line':start,'end_line':end,'content':content,'content_sha256':hashlib.sha256(content.encode()).hexdigest()}
        d.atomic_write(cache,body)
        return accept(body)
    def review_identity(self, batch_hash, batch):
        return {'run_id':self.state['run_id'],'project_id':self.a.project_id,'domain_key':self.a.domain,'batch_id':batch['batch_id'],'batch_sha256':batch_hash}
    def plan_review_groups(self, data, batch, ledger, limits, batch_hash):
        radius=limits['context_lines_each_side'];identity=self.review_identity(batch_hash,batch)
        unassigned=[];prepared=[];available=[];contents={};exact=set()
        for item in data['items']:
            if any(len(ev['quote'].splitlines())>10 for ev in item['evidence']):
                unassigned.append({'item_key':item['item_key'],'outcome':'unreviewed_capacity','reason':'Review quote span too large'});continue
            shell=json.loads(json.dumps(item));shell['_review_windows']=[]
            if review_prompt_size(make_review_packet(identity,[shell],{}))>limits['max_input_bytes']:
                unassigned.append({'item_key':item['item_key'],'outcome':'unreviewed_capacity','reason':'Review item payload too large; no calls made'});continue
            resolved=[];blocked=None
            for ev in item['evidence']:
                span=evidence_span(ev,radius);exact.add(span)
                cover=covering_window(span,available)
                if cover is None:
                    fetched=self.fetch_review_window(ledger,limits,*span)
                    if fetched is False:blocked='budget';break
                    if fetched is None:blocked='uncertain';break
                    cover=span;available.append(cover)
                    contents[cover]={'file_path':cover[0],'start_line':cover[1],'end_line':cover[2],'content':fetched}
                require(quote_matches(ev,contents[cover]),'Review quote does not match source at declared line')
                if cover not in resolved:resolved.append(cover)
            if blocked=='budget':
                unassigned.append({'item_key':item['item_key'],'outcome':'unreviewed_capacity','reason':'Review source-call allowance exceeded; no calls made'});continue
            if blocked=='uncertain':
                unassigned.append({'item_key':item['item_key'],'outcome':'needs_context','reason':'Source read was already attempted without cached evidence; it was not replayed'});continue
            row=json.loads(json.dumps(item));row['_review_windows']=resolved
            if review_prompt_size(make_review_packet(identity,[row],{window:contents[window] for window in resolved}))>limits['max_input_bytes']:
                unassigned.append({'item_key':item['item_key'],'outcome':'unreviewed_capacity','reason':'Review source payload bound exceeded; no model call'});continue
            prepared.append(row)
        ledger['planned_source_reads']=len(exact);self.write_review_ledger(ledger)
        groups=[];current=[]
        def sized(rows):
            ctx={}
            for row in rows:
                for window in row['_review_windows']:ctx[tuple(window)]=contents[tuple(window)]
            return review_prompt_size(make_review_packet(identity,rows,ctx))
        for item in prepared:
            if current and sized(current+[item])<=limits['max_input_bytes']:
                current.append(item);continue
            if sized([item])<=limits['max_input_bytes'] and ((not current and len(groups)<limits['max_review_groups_per_batch']) or (current and len(groups)+1<limits['max_review_groups_per_batch'])):
                if current:groups.append(current)
                current=[item];continue
            reason='Review group allowance exhausted' if sized([item])<=limits['max_input_bytes'] else 'Review source payload bound exceeded; no model call'
            unassigned.append({'item_key':item['item_key'],'outcome':'unreviewed_capacity','reason':reason})
        if current:groups.append(current)
        serialized=[]
        for index,rows in enumerate(groups,1):
            serialized.append({'id':f'group-{index:03d}','items':[{'item_key':row['item_key'],'windows':[list(window) for window in row['_review_windows']]} for row in rows]})
        return {'version':2,'project_id':self.a.project_id,'domain_key':self.a.domain,'batch_id':batch['batch_id'],'batch_sha256':batch_hash,'run_id':self.state['run_id'],'groups':serialized,'unassigned':unassigned}
    def group_packet(self, batch, group, ledger, limits, batch_hash, data):
        identity=self.review_identity(batch_hash,batch);items=[];contexts={}
        by_key={item['item_key']:item for item in data['items']}
        for spec in group['items']:
            row=json.loads(json.dumps(by_key[spec['item_key']]));row['_review_windows']=[tuple(window) for window in spec['windows']];items.append(row)
            for window in row['_review_windows']:
                if window not in contexts:
                    content=self.fetch_review_window(ledger,limits,*window)
                    require(content not in (None,False),'Saved review group lost its source evidence')
                    contexts[window]={'file_path':window[0],'start_line':window[1],'end_line':window[2],'content':content}
        for item in items:
            for ev in item['evidence']:
                require(any(quote_matches(ev,context) for context in contexts.values()),'Review quote does not match source at declared line')
        packet=make_review_packet(identity,items,contexts)
        review_capacity(review_prompt_size(packet)<=limits['max_input_bytes'],'Review group exceeds payload limit')
        return packet
    def review_saved_model(self, ledger, group, packet, label):
        gid=group['id'];folder=self.review_folder(ledger['batch_id']);result_path=folder/f'{gid}.result.json';entry=ledger['models'].get(gid)
        if result_path.is_file():
            body=read(result_path)
            require(body.get('packet_sha256')==packet['input_sha256'],'Saved group review does not match its packet')
            raw=body['review'];validate_review(raw,packet)
            ledger['models'][gid]={'status':'complete','label':label,'agent':'extraction-claim-reviewer'}
            self.write_review_ledger(ledger);return raw
        if entry and entry.get('status') in ('intent','unusable'):
            if entry.get('status')=='intent':
                entry['status']='unusable';entry['error']='model call attempted without a saved result';self.write_review_ledger(ledger)
            raise ReviewAttemptUnusable(entry.get('error') or 'Review model call already attempted without a saved result; not replayed')
        return None
    def review_group_model(self, batch, group, packet, ledger, limits, label):
        saved=self.review_saved_model(ledger,group,packet,label)
        if saved is not None:return saved
        if ledger['model_invocations_attempted']>=limits['max_review_model_calls_per_batch']:
            raise ReviewCapacityError('Review model-call allowance exhausted')
        gid=group['id'];folder=self.review_folder(batch['batch_id'])
        ledger['model_invocations_attempted']+=1
        ledger['models'][gid]={'status':'intent','label':label,'agent':'extraction-claim-reviewer'}
        self.write_review_ledger(ledger)
        d.atomic_write(folder/f'{gid}.input.json',packet)
        try:
            events=self.ask('extraction-claim-reviewer',REVIEW_PROMPT_PREFIX+json.dumps(packet),label,limits['timeout_seconds'])
            require(not any(event.get('type')=='tool_use' for event in events),'Reviewer must not use tools')
            texts=[event['part']['text'] for event in events if event.get('type')=='text']
            require(len(texts)==1,'Reviewer must return one JSON object')
            raw=json.loads(texts[0]);validate_review(raw,packet)
        except (GateError,ValueError,KeyError,TypeError) as exc:
            ledger['models'][gid]['status']='unusable';ledger['models'][gid]['error']=str(exc);self.write_review_ledger(ledger)
            d.atomic_write(folder/f'{gid}.status.json',{'status':'unusable','label':label,'error':str(exc),'session_id':self.state.get('sessions',{}).get(label)})
            raise
        d.atomic_write(folder/f'{gid}.result.json',{'packet_sha256':packet['input_sha256'],'review':raw})
        ledger['models'][gid]['status']='complete';self.write_review_ledger(ledger)
        d.atomic_write(folder/f'{gid}.status.json',{'status':'complete','label':label,'session_id':self.state.get('sessions',{}).get(label)})
        return raw
    def finish_review_outputs(self, batch, plan, ledger, limits, batch_hash, data, results, failures):
        folder=self.review_folder(batch['batch_id']);legacy=len(plan['groups'])==1 and not plan['unassigned'] and not failures and len(results)==1
        reviewed=[results[group['id']]['packet'] for group in plan['groups'] if group['id'] in results]
        contexts=aggregate_reviewed_sources(reviewed)
        if legacy:
            packet=results[plan['groups'][0]['id']]['packet'];raw=results[plan['groups'][0]['id']]['review']
            approved=all(decision['decision']=='keep' for decision in raw['decisions'])
            d.atomic_write(self.work/(batch['batch_id']+'.review-input.json'),packet)
            d.atomic_write(self.work/(batch['batch_id']+'.review.json'),{'approved':approved,'review':raw,'batch_sha256':batch_hash})
        else:
            compatibility={'format':2,'run_id':self.state['run_id'],'project_id':self.a.project_id,'domain_key':self.a.domain,'batch_id':batch['batch_id'],'batch_sha256':batch_hash,'items':data['items'],'source_context':contexts,'item_source_refs':{},'groups':[group['id'] for group in plan['groups']],'model_review_merged':False}
            compatibility['input_sha256']=encoded(compatibility)
            d.atomic_write(self.work/(batch['batch_id']+'.review-input.json'),compatibility)
            d.atomic_write(self.work/(batch['batch_id']+'.review.json'),{'format':2,'batch_sha256':batch_hash,'groups':[group['id'] for group in plan['groups']],'unassigned':plan['unassigned'],'failures':failures,'model_review_merged':False})
        outcomes=list(plan['unassigned']);seen={row['item_key'] for row in outcomes}
        for group in plan['groups']:
            if group['id'] in failures:
                for spec in group['items']:
                    if spec['item_key'] not in seen:
                        outcomes.append({'item_key':spec['item_key'],'outcome':'unreviewed_contract_error','reason':failures[group['id']],'group_id':group['id']});seen.add(spec['item_key'])
            elif group['id'] in results:
                for decision in results[group['id']]['review']['decisions']:
                    outcomes.append({'item_key':decision['item_key'],'group_id':group['id'],'outcome':'accepted' if decision['decision']=='keep' else 'rejected','reason':decision['reason']})
        d.atomic_write(folder/'summary.json',{'version':2,'batch_sha256':batch_hash,'model_review_merged':False,'outcomes':outcomes,'source_reads_attempted':ledger['source_reads_attempted'],'model_invocations_attempted':self.reported_model_calls(batch['batch_id']),'correction_model_calls':self.correction_model_calls(batch['batch_id'])})
        self.write_review_ledger(ledger)
    def review(self, batch):
        limits=dict(review_limits(self.registry));path=self.root/'batches'/(batch['batch_id']+'.json');raw=path.read_bytes();data=json.loads(raw.decode())
        planned={row['batch_id']:row for row in read(self.work/'batches.json')}
        require(batch['batch_id'] in planned,'Review batch is not in the plan')
        validate_batch(data,planned[batch['batch_id']],self.config,self.registry['gates'],self.a.project_id,read(self.work/'preflight.json')['actor_keys'])
        review_capacity(data['items'] and len(data['items'])<=limits['max_items_per_batch'],'Review item bound exceeded or empty batch; split input before a new run')
        batch_hash=hashlib.sha256(raw).hexdigest();folder=self.review_folder(batch['batch_id']);folder.mkdir(parents=True,exist_ok=True)
        self.preserve_exact(folder/'batch.original',raw)
        done=self.work/(batch['batch_id']+'.review.json')
        if done.is_file():
            require(read(done).get('batch_sha256')==batch_hash,'Review checkpoint does not match the batch bytes')
            return
        ledger=self.load_review_ledger(batch,batch_hash,limits);plan_path=folder/'plan.json'
        if plan_path.is_file():
            plan=read(plan_path);require(plan.get('batch_sha256')==batch_hash and plan.get('version')==2,'Review plan does not match the batch')
        else:
            plan=self.plan_review_groups(data,batch,ledger,limits,batch_hash)
            if not plan['groups']:
                self.write_review_ledger(ledger)
                if any(row['outcome']!='unreviewed_capacity' for row in plan['unassigned']):
                    d.atomic_write(plan_path,plan);self.finish_review_outputs(batch,plan,ledger,limits,batch_hash,data,{},{})
                    return
                reason=plan['unassigned'][0]['reason'] if plan['unassigned'] else 'Review source payload bound exceeded; no model call'
                raise ReviewCapacityError(reason)
            d.atomic_write(plan_path,plan)
        results={};failures={};capacity_error=None
        legacy=len(plan['groups'])==1 and not plan['unassigned']
        for index,group in enumerate(plan['groups']):
            label=batch['batch_id']+'.review' if legacy else batch['batch_id']+'.review.'+group['id']
            try:
                packet=self.group_packet(batch,group,ledger,limits,batch_hash,data)
                raw_review=self.review_group_model(batch,group,packet,ledger,limits,label)
                results[group['id']]={'packet':packet,'review':raw_review}
            except ReviewCapacityError as exc:
                capacity_error=exc
                for skipped in plan['groups'][index:]:
                    if skipped['id'] in results:continue
                    for spec in skipped['items']:
                        if not any(row['item_key']==spec['item_key'] for row in plan['unassigned']):
                            plan['unassigned'].append({'item_key':spec['item_key'],'outcome':'unreviewed_capacity','reason':str(exc),'group_id':skipped['id']})
                break
            except (ReviewAttemptUnusable,GateError,ValueError,KeyError,TypeError) as exc:
                if legacy and not results:raise
                failures[group['id']]=str(exc)
        if not results and not any(row['outcome']!='unreviewed_capacity' for row in plan['unassigned']) and not failures:
            raise ReviewCapacityError(str(capacity_error or 'Review source payload bound exceeded; no model call'))
        if legacy and failures and not results:raise GateError(next(iter(failures.values())))
        if plan_path.is_file() or plan.get('groups') or plan.get('unassigned'):d.atomic_write(plan_path,plan)
        self.finish_review_outputs(batch,plan,ledger,limits,batch_hash,data,results,failures)
    def correction_ledger_path(self, batch_id):
        return self.work/(batch_id+'.correction-ledger.json')
    def correction_model_calls(self, batch_id):
        path=self.correction_ledger_path(batch_id)
        if not path.is_file():return 0
        count=read(path).get('model_calls',0)
        require(type(count) is int and count>=0,'Correction ledger count is invalid')
        return count
    def reported_model_calls(self, batch_id):
        review_calls=read(self.review_ledger_path(batch_id)).get('model_invocations_attempted',0)
        require(type(review_calls) is int and review_calls>=0,'Review ledger count is invalid')
        return review_calls+self.correction_model_calls(batch_id)
    def record_correction_attempt(self, batch_id, batch_hash, label):
        path=self.correction_ledger_path(batch_id)
        ledger=read(path) if path.is_file() else {'version':1,'batch_id':batch_id,'batch_sha256':batch_hash,'model_calls':0,'calls':[]}
        require(ledger.get('batch_sha256')==batch_hash,'Correction ledger does not match the batch')
        if any(call.get('label')==label for call in ledger['calls']):return ledger['model_calls']
        ledger['calls'].append({'label':label,'status':'attempted'})
        ledger['model_calls']=len(ledger['calls'])
        d.atomic_write(path,ledger)
        self.write_model_summary(batch_id)
        return ledger['model_calls']
    def write_model_summary(self, batch_id, outcomes=None):
        summary=self.review_folder(batch_id)/'summary.json'
        if not summary.is_file():return
        row=read(summary)
        if outcomes is not None:row['outcomes']=outcomes
        row['correction_model_calls']=self.correction_model_calls(batch_id)
        row['model_invocations_attempted']=self.reported_model_calls(batch_id)
        d.atomic_write(summary,row)
    def refresh_selected_artifact(self, stage_name, path):
        stage=self.state['stages'].get(stage_name)
        if not stage or stage.get('status')!='complete':return
        key=str(path)
        for existing in list(stage.get('artifacts',{})):
            if Path(existing)==Path(key):key=existing;break
        prior=stage['artifacts'].get(key);current=digest(path)
        if prior==current:return
        stage['artifacts'][key]=current
        stage.setdefault('dependency_reconciliations',[]).append({'path':key,'prior_sha256':prior,'sha256':current,'reason':'withheld record depending on an omitted same-domain record'})
        self.save()
    def reconcile_domain_dependencies(self):
        specs=read(self.work/'batches.json')
        limit=1+sum(len(read(self.root/'batches'/(spec['batch_id']+'.json')).get('items',[]))+len(read(self.work/(spec['batch_id']+'.original.json')).get('items',[])) for spec in specs if (self.work/(spec['batch_id']+'.original.json')).is_file())
        for _ in range(max(limit,1)):
            changed=False
            for spec in specs:
                bid=spec['batch_id'];accepted_path=self.work/(bid+'.accepted.json');batch_path=self.root/'batches'/(bid+'.json')
                if not accepted_path.is_file() or not (self.work/(bid+'.original.json')).is_file():continue
                report=read(accepted_path);header=read(self.work/(bid+'.review.json'));original=read(self.work/(bid+'.original.json'))
                if header.get('format')==2 or report.get('format')==2:
                    accepted,outcomes,repair=self.aggregate_grouped(spec)
                    omitted=[item['item_key'] for item in original['items'] if item['item_key'] not in {row['item_key'] for row in accepted['items']}]
                    if read(batch_path)==accepted and report.get('accepted')==accepted and report.get('outcomes')==outcomes:continue
                    report.update(accepted=accepted,outcomes=outcomes,repair=repair,omitted_item_keys=omitted)
                else:
                    source=json.loads(json.dumps(original));source['items']=report['packet']['items']
                    accepted=accepted_subset(source,report['packet'],report['source_review'],spec,self.config,self.registry['gates'],self.a.project_id,self.actors(),self.domain_omitted_keys(bid))
                    omitted=[item['item_key'] for item in original['items'] if item['item_key'] not in {row['item_key'] for row in accepted['items']}]
                    if read(batch_path)==accepted:continue
                    report.update(accepted=accepted,omitted_item_keys=omitted)
                d.atomic_write(batch_path,accepted);d.atomic_write(accepted_path,report)
                self.refresh_selected_artifact(bid+'.accepted',batch_path);self.refresh_selected_artifact(bid+'.accepted',accepted_path)
                self.state['upstream_partial']=True;changed=True
            if not changed:return
        raise GateError('Cross-batch dependency withholding did not converge')
    def correction_was_attempted(self, batch_id, label):
        path=self.correction_ledger_path(batch_id)
        return path.is_file() and any(call.get('label')==label for call in read(path).get('calls',[]))
    def domain_omitted_keys(self, batch_id):
        # Capacity-blocked drafts live outside the publisher-scanned batches directory.
        # Their identities still count as omitted so dependents can be withheld.
        omitted=set()
        path=self.work/'batches.json'
        if path.is_file():
            for spec in read(path):
                if spec['batch_id']==batch_id:continue
                original=self.work/(spec['batch_id']+'.original.json');current=self.root/'batches'/(spec['batch_id']+'.json')
                if original.is_file() and current.is_file():
                    omitted |= {item['item_key'] for item in read(original)['items']}-{item['item_key'] for item in read(current)['items']}
        folder=self.work/'unreviewed'
        if folder.is_dir():
            for archived in sorted(folder.glob('*.json')):
                for item in read(archived).get('items', []):
                    if isinstance(item.get('item_key'), str):omitted.add(item['item_key'])
        return omitted
    def bound_review_limits(self, ledger):
        limits=dict(review_limits(self.registry));stored=ledger.get('limits') or {}
        for key in list(limits):
            if type(stored.get(key)) is int:limits[key]=min(limits[key],stored[key])
        return limits
    def actors(self):
        return read(self.work/'preflight.json')['actor_keys']
    def select_reviewed(self,batch):
        bid=batch['batch_id'];row=read(self.work/(bid+'.review.json'))
        if row.get('format')==2:return self.select_grouped(batch,row)
        path=self.root/'batches'/(bid+'.json');original=read(path)
        packet=read(self.work/(bid+'.review-input.json'))
        require(row['batch_sha256']==digest(path),'Draft changed after review')
        validate_review(row['review'],packet)
        draft=self.work/(bid+'.original.json');require(not draft.exists(),'Selection interrupted; reconcile saved artifacts before retry')
        # Preserve exact reviewed bytes: JSON reserialization changes file hashes.
        with draft.open('xb') as archived:
            archived.write(path.read_bytes());archived.flush();os.fsync(archived.fileno())
        selected_data=original;selected_packet=packet;selected_review=row['review'];repair={'attempted':False}
        ledger=read(self.review_ledger_path(bid)) if self.review_ledger_path(bid).is_file() else None
        limits=self.bound_review_limits(ledger or {'limits':review_limits(self.registry)})
        used=1 if ledger is None else ledger.get('model_invocations_attempted',1)
        if not row['approved']:
            if limits['max_review_model_calls_per_batch']-used<2:
                repair={'attempted':False,'reason':'Insufficient remaining review calls for correction and re-review'}
            else:
                progress(f'REVIEW: {sum(x["decision"]=="keep" for x in row["review"]["decisions"])}/{len(original["items"])} kept; one bounded correction attempt for {bid}')
                repair={'attempted':True,'max_attempts':1}
                try:
                    repair_input=json.dumps({'items':original['items'],'review':row['review'],'source_context':packet['source_context']})
                    require(len(repair_input.encode())<=limits['max_input_bytes'],'Correction input exceeds bound')
                    repair['model_calls']=self.record_correction_attempt(bid,digest(draft),bid+'.repair')
                    events=self.ask('extraction-claim-reviser',repair_input,bid+'.repair',limits['timeout_seconds'])
                    require(not any(e.get('type')=='tool_use' for e in events),'Reviser used tools')
                    texts=[e['part']['text'] for e in events if e.get('type')=='text'];require(len(texts)==1,'Reviser must return one JSON object')
                    items=validate_revision(json.loads(texts[0])['items'],original['items'],row['review'])
                    candidate=json.loads(json.dumps(original));candidate['items']=items
                    validate_batch(candidate,batch,self.config,self.registry['gates'],self.a.project_id,self.actors())
                    revised=json.loads(json.dumps(packet));revised['items']=items;revised.pop('input_sha256',None);revised['input_sha256']=encoded(revised)
                    require(review_prompt_size(revised)<=limits['max_input_bytes'],'Revised review payload exceeds bound')
                    repair['model_calls']=self.record_correction_attempt(bid,digest(draft),bid+'.repair-review')
                    events=self.ask('extraction-claim-reviewer',REVIEW_PROMPT_PREFIX+json.dumps(revised),bid+'.repair-review',limits['timeout_seconds'])
                    require(not any(e.get('type')=='tool_use' for e in events),'Reviewer used tools')
                    texts=[e['part']['text'] for e in events if e.get('type')=='text'];require(len(texts)==1,'Reviewer must return one JSON object')
                    reviewed=json.loads(texts[0]);validate_review(reviewed,revised)
                    selected_data=candidate;selected_packet=revised;selected_review=reviewed;repair['status']='reviewed'
                except (GateError,ValueError,KeyError,TypeError) as exc:
                    repair['model_calls']=self.correction_model_calls(bid)
                    repair.update(status='unusable',error=str(exc));progress('CORRECTION UNUSABLE: retaining only original supported records; '+str(exc))
        if repair.get('attempted'):repair['model_calls']=self.correction_model_calls(bid)
        accepted=accepted_subset(selected_data,selected_packet,selected_review,batch,self.config,self.registry['gates'],self.a.project_id,self.actors(),self.domain_omitted_keys(bid))
        report={'original_sha256':digest(draft),'source_review':selected_review,'packet':selected_packet,'repair':repair,'accepted':accepted,'omitted_item_keys':[i['item_key'] for i in original['items'] if i['item_key'] not in {a['item_key'] for a in accepted['items']}]}
        d.atomic_write(self.work/(bid+'.accepted.json'),report)
        self.write_model_summary(bid)
        self.state['stages'][bid]['artifacts']={str(draft):digest(draft)};self.save()
        d.atomic_write(path,accepted)
        if report['omitted_item_keys']:self.state['upstream_partial']=True
        progress(f'REVIEW RESULT {bid}: retained={len(accepted["items"])} omitted={len(report["omitted_item_keys"])} report={self.work/(bid+".accepted.json")}')
    def correct_first_group(self, batch, ledger, limits):
        plan=read(self.review_folder(batch['batch_id'])/'plan.json');folder=self.review_folder(batch['batch_id']);target=None
        for group in plan['groups']:
            result_path=folder/f"{group['id']}.result.json"
            if not result_path.is_file() or ledger.get('models',{}).get(group['id'],{}).get('status')=='unusable':continue
            if any(decision['decision']!='keep' for decision in read(result_path)['review']['decisions']):
                target=group;break
        if target is None:return
        gid=target['id'];corr=folder/f'{gid}.correction.json'
        if corr.is_file():
            saved=read(corr)
            if saved.get('status')=='intent':
                saved.update(status='unusable',error='correction attempt had no saved result');d.atomic_write(corr,saved)
            return
        batch_hash=hashlib.sha256((folder/'batch.original').read_bytes()).hexdigest()
        repair_label=batch['batch_id']+'.repair.'+gid;rereview_label=batch['batch_id']+'.repair-review.'+gid
        if self.correction_was_attempted(batch['batch_id'],repair_label):
            d.atomic_write(corr,{'attempted':True,'max_attempts':1,'status':'unusable','group_id':gid,'model_calls':self.correction_model_calls(batch['batch_id']),'error':'correction attempt had no saved result'})
            return
        spent=ledger['model_invocations_attempted']+self.correction_model_calls(batch['batch_id'])
        if limits['max_review_model_calls_per_batch']-spent<2:return
        packet=read(folder/f'{gid}.input.json');review=read(folder/f'{gid}.result.json')['review']
        original=json.loads((folder/'batch.original').read_bytes().decode())
        calls=self.record_correction_attempt(batch['batch_id'],batch_hash,repair_label)
        d.atomic_write(corr,{'attempted':True,'max_attempts':1,'status':'intent','group_id':gid,'model_calls':calls})
        try:
            repair_input=json.dumps({'items':packet['items'],'review':review,'source_context':packet['source_context']})
            require(len(repair_input.encode())<=limits['max_input_bytes'],'Correction input exceeds bound')
            events=self.ask('extraction-claim-reviser',repair_input,repair_label,limits['timeout_seconds'])
            require(not any(event.get('type')=='tool_use' for event in events),'Reviser used tools')
            texts=[event['part']['text'] for event in events if event.get('type')=='text'];require(len(texts)==1,'Reviser must return one JSON object')
            items=validate_revision(json.loads(texts[0])['items'],packet['items'],review)
            merged=json.loads(json.dumps(original));replaced={item['item_key']:item for item in items}
            merged['items']=[replaced.get(item['item_key'],item) for item in original['items']]
            validate_batch(merged,batch,self.config,self.registry['gates'],self.a.project_id,self.actors())
            revised=json.loads(json.dumps(packet));revised['items']=items;revised.pop('input_sha256',None);revised['input_sha256']=encoded(revised)
            require(review_prompt_size(revised)<=limits['max_input_bytes'],'Revised review payload exceeds bound')
            calls=self.record_correction_attempt(batch['batch_id'],batch_hash,rereview_label)
            d.atomic_write(corr,{'attempted':True,'max_attempts':1,'status':'intent','group_id':gid,'model_calls':calls})
            events=self.ask('extraction-claim-reviewer',REVIEW_PROMPT_PREFIX+json.dumps(revised),rereview_label,limits['timeout_seconds'])
            require(not any(event.get('type')=='tool_use' for event in events),'Reviewer used tools')
            texts=[event['part']['text'] for event in events if event.get('type')=='text'];require(len(texts)==1,'Reviewer must return one JSON object')
            reviewed=json.loads(texts[0]);validate_review(reviewed,revised)
            d.atomic_write(folder/f'{gid}.rereview.input.json',revised)
            d.atomic_write(folder/f'{gid}.rereview.result.json',{'packet_sha256':revised['input_sha256'],'review':reviewed})
            d.atomic_write(corr,{'attempted':True,'max_attempts':1,'status':'reviewed','group_id':gid,'model_calls':self.correction_model_calls(batch['batch_id'])})
        except (GateError,ValueError,KeyError,TypeError) as exc:
            d.atomic_write(corr,{'attempted':True,'max_attempts':1,'status':'unusable','group_id':gid,'model_calls':self.correction_model_calls(batch['batch_id']),'error':str(exc)})
            progress('CORRECTION UNUSABLE: retaining only original supported records; '+str(exc))
    def aggregate_grouped(self, batch):
        folder=self.review_folder(batch['batch_id']);plan=read(folder/'plan.json');ledger=read(self.review_ledger_path(batch['batch_id']))
        limits=self.bound_review_limits(ledger);original=json.loads((folder/'batch.original').read_bytes().decode())
        header=read(self.work/(batch['batch_id']+'.review.json'));repair={'attempted':False};needy=False
        for group in plan['groups']:
            corr=folder/f"{group['id']}.correction.json"
            if corr.is_file():repair=read(corr);break
            result_path=folder/f"{group['id']}.result.json"
            if result_path.is_file() and any(decision['decision']!='keep' for decision in read(result_path)['review']['decisions']):
                needy=True;break
        if repair=={'attempted':False} and needy and limits['max_review_model_calls_per_batch']-ledger['model_invocations_attempted']<2:
            repair={'attempted':False,'reason':'Insufficient remaining review calls for correction and re-review'}
        outcome={row['item_key']:dict(row) for row in plan.get('unassigned',[])}
        failures=header.get('failures') or {}
        chosen={};reviews={}
        for group in plan['groups']:
            gid=group['id'];result_path=folder/f'{gid}.result.json'
            if gid in failures or not result_path.is_file():
                for spec in group['items']:
                    outcome.setdefault(spec['item_key'],{'item_key':spec['item_key'],'outcome':'unreviewed_contract_error','reason':failures.get(gid,'Review group did not produce a usable result'),'group_id':gid})
                continue
            packet=read(folder/f'{gid}.input.json');review=read(result_path)['review'];validate_review(review,packet);items=packet['items']
            corr=folder/f'{gid}.correction.json'
            if corr.is_file() and read(corr).get('status')=='reviewed':
                revised_packet=read(folder/f'{gid}.rereview.input.json');revised=read(folder/f'{gid}.rereview.result.json')['review']
                validate_revision(revised_packet['items'],packet['items'],review);validate_review(revised,revised_packet)
                items=revised_packet['items'];review=revised
            for item in items:chosen[item['item_key']]=item
            for decision in review['decisions']:
                reviews[decision['item_key']]=decision
                outcome[decision['item_key']]={'item_key':decision['item_key'],'group_id':gid,'outcome':'accepted' if decision['decision']=='keep' else 'rejected','reason':decision['reason']}
        data=json.loads(json.dumps(original));data['items']=[chosen.get(item['item_key'],item) for item in original['items']]
        keep={key for key,decision in reviews.items() if decision['decision']=='keep'}
        expected={row['batch_id']:row for row in read(self.work/'batches.json')}[batch['batch_id']]
        accepted=finish_accepted(data,keep,expected,self.config,self.registry['gates'],self.a.project_id,self.actors(),self.domain_omitted_keys(batch['batch_id']),outcome)
        return accepted,[outcome[item['item_key']] for item in original['items']],repair
    def select_grouped(self, batch, row):
        bid=batch['batch_id'];folder=self.review_folder(bid);raw=(folder/'batch.original').read_bytes()
        require(hashlib.sha256(raw).hexdigest()==row['batch_sha256'],'Draft changed after review')
        draft=self.work/(bid+'.original.json')
        if draft.exists():require(draft.read_bytes()==raw,'Original draft changed')
        else:
            with draft.open('xb') as archived:
                archived.write(raw);archived.flush();os.fsync(archived.fileno())
        ledger=read(self.review_ledger_path(bid));self.correct_first_group(batch,ledger,self.bound_review_limits(ledger))
        ledger=read(self.review_ledger_path(bid))
        accepted,outcomes,repair=self.aggregate_grouped(batch)
        original=json.loads(raw.decode())
        report={'format':2,'original_sha256':hashlib.sha256(raw).hexdigest(),'model_review_merged':False,'repair':repair,'outcomes':outcomes,'accepted':accepted,'omitted_item_keys':[item['item_key'] for item in original['items'] if item['item_key'] not in {row['item_key'] for row in accepted['items']}]}
        d.atomic_write(self.work/(bid+'.accepted.json'),report)
        self.write_model_summary(bid,outcomes)
        self.state['stages'][bid]['artifacts']={str(draft):digest(draft)};self.save()
        d.atomic_write(self.root/'batches'/(bid+'.json'),accepted)
        if report['omitted_item_keys']:self.state['upstream_partial']=True
        progress(f'REVIEW RESULT {bid}: retained={len(accepted["items"])} omitted={len(report["omitted_item_keys"])} report={self.work/(bid+".accepted.json")}')
    def accepted_grouped(self, batch, report):
        accepted,outcomes,repair=self.aggregate_grouped(batch)
        require(report.get('model_review_merged') is False,'Grouped review was collapsed into one model decision')
        require(report.get('repair')==repair,'Grouped correction record changed')
        require(report.get('outcomes')==outcomes,'Grouped outcomes changed')
        require(read(self.root/'batches'/(batch['batch_id']+'.json'))==accepted==report['accepted'],'Accepted subset is not bound to grouped review')
        if report['omitted_item_keys']:self.state['upstream_partial']=True
        return report
    def accepted_review(self,batch):
        bid=batch['batch_id'];report=read(self.work/(bid+'.accepted.json'));draft=self.work/(bid+'.original.json')
        require(digest(draft)==report['original_sha256'],'Original draft changed')
        current=read(self.root/'batches'/(bid+'.json'))
        require(current==report['accepted'],'Accepted batch changed')
        header=read(self.work/(bid+'.review.json'))
        if header.get('format')==2 or report.get('format')==2:return self.accepted_grouped(batch,report)
        source=read(draft)
        original_packet=read(self.work/(bid+'.review-input.json'))
        require(header['batch_sha256']==digest(draft),'Original review draft changed')
        validate_review(header['review'],original_packet)
        validate_revision(report['packet']['items'],source['items'],header['review'])
        require({k:v for k,v in report['packet'].items() if k not in ('items','input_sha256')}=={k:v for k,v in original_packet.items() if k not in ('items','input_sha256')},'Correction changed source context')
        source['items']=report['packet']['items']
        expected=accepted_subset(source,report['packet'],report['source_review'],batch,self.config,self.registry['gates'],self.a.project_id,self.actors(),self.domain_omitted_keys(bid))
        require(current==expected,'Accepted subset is not bound to review')
        if report['omitted_item_keys']:self.state['upstream_partial']=True
        return report
    def require_review(self,batch):
        if getattr(self.a,'review_import',None):
            folder,approval=self.import_bundle()
            require(digest(self.root/'batches'/(batch['batch_id']+'.json'))==approval['final_batch_sha256'],'Reviewed batch changed')
            require(read(self.work/'import-freshness.json')['batch_sha256']==approval['final_batch_sha256'],'Missing current import freshness')
            return
        if (self.work/(batch['batch_id']+'.accepted.json')).exists():
            self.accepted_review(batch);return
        row=read(self.work/(batch['batch_id']+'.review.json'))
        if row.get('approved') is not True:review_diagnostic(row,self.work/(batch['batch_id']+'.review.json'))
        require(row.get('approved') is True and row.get('batch_sha256')==digest(self.root/'batches'/(batch['batch_id']+'.json')),'Claims need review/correction; consolidation and publication blocked')
    def consolidate(self):
        batches=read(self.work/'batches.json'); expected={b['batch_id']+'.json' for b in batches}
        require({p.name for p in (self.root/'batches').glob('*.json')}==expected,'Unexpected or missing batch files')
        reviewed=[item for b in batches for item in read(self.root/'batches'/(b['batch_id']+'.json'))['items']]
        require(len({i['item_key'] for i in reviewed})==len(reviewed),'Overlapping item keys require explicit reconciliation before consolidation')
        require(not (self.root/'items.json').exists(),'Unexpected existing consolidated output')
        events=self.ask('consolidate-domain',f'project_id={self.a.project_id} domain={self.a.domain}. Call scan_consolidate exactly once with these arguments. Return its output unchanged.','consolidate',7200)
        row=tool_result(events,'scan_consolidate',self.a.project_id,self.a.domain)
        dataset=read(self.root/'items.json')
        require(dataset.get('project_id')==self.a.project_id and dataset.get('domain_key')==self.a.domain and isinstance(dataset.get('items'),list),'Invalid consolidated dataset')
        require(row.get('batches_read')==len(batches) and row.get('items_written')==len(dataset['items']),'Consolidation counts mismatch')
        dataset['items']=preserve_reviewed_relationships(dataset['items'],reviewed)
        d.atomic_write(self.root/'items.json',dataset)
        require(dataset['items'],'Empty dataset is not publishable without an explicit empty-domain contract')
        d.atomic_write(self.work/'consolidation.json',row)
    def publish(self):
        for batch in read(self.work/'batches.json'):self.require_review(batch)
        self.check_prerequisites(strict=self.a.resume is not True)
        if getattr(self.a,'review_import',None):self.import_freshness('import-publication-freshness')
        events=self.ask('extend-meta-model',f'project_id={self.a.project_id} domain={self.a.domain}. Call scan_extend exactly once with these arguments. Return its output unchanged.','publish',7200)
        row=tool_result(events,'scan_extend',self.a.project_id,self.a.domain)
        d.atomic_write(self.work/'publication.json',row)
        publication_result(row,len(read(self.root/'items.json')['items']))
    def import_bundle(self):
        folder=Path(self.a.review_import).resolve()
        names=('packet.json','decisions.json','handoff.json','batch.json','prior-review.json')
        expected=handoff.build(folder/'packet.json',folder/'decisions.json',Path(self.a.review_source_root),folder/'batch.json',folder/'prior-review.json')
        require(expected['version']==2 and read(folder/'handoff.json')==expected,'Final-record handoff mismatch')
        require(expected['project_id']==self.a.project_id and expected['domain']==self.a.domain,'Imported scope mismatch')
        hashes={name:digest(folder/name) for name in names}
        if 'review_import' in self.state:
            require(self.state['review_import']==hashes,'Imported artifacts changed since checkpoint')
        else:
            self.state['review_import']=hashes; self.save()
        return folder, expected
    def import_content(self):
        folder,approval=self.import_bundle()
        data=read(folder/'batch.json'); parts={}
        require(re.fullmatch(r'[a-z][a-z0-9_-]*',data['batch_id']) is not None,'Unsafe imported batch id')
        require(len(data['items'])<=self.registry['execution']['claim_review']['max_items_per_batch'],'Imported item bound exceeded')
        for item in data['items']:
            for ev in item['evidence']:
                part={'id':ev['part_id'],'name':ev['part_name'],'file_path':ev['file_path']}
                require(ev['part_id'] not in parts or parts[ev['part_id']]==part,'Conflicting imported Part')
                parts[ev['part_id']]=part
        # A corrected import accounts only for retained evidence Parts; no discovery coverage claim.
        batch={'batch_id':data['batch_id'],'candidates':list(parts.values())}
        validate_batch(data,batch,self.config,self.registry['gates'],self.a.project_id,read(self.work/'preflight.json')['actor_keys'])
        for name in self.state['review_import']:
            target=self.work/('import-'+name)
            require(not target.exists(),'Unexpected import snapshot')
            target.write_bytes((folder/name).read_bytes())
        (self.root/'batches'/(data['batch_id']+'.json')).write_bytes((folder/'batch.json').read_bytes())
        d.atomic_write(self.work/'batches.json',[batch])
    def import_freshness(self,label):
        folder,approval=self.import_bundle()
        data=read(folder/'batch.json'); packet=read(folder/'packet.json')
        parts=read(self.work/'batches.json')[0]['candidates']; windows=set()
        for item in packet['items']:
            if item['item_key'] not in approval['accepted_item_keys']:continue
            for ref in item['source_refs']:windows.add((ref['file_path'],ref['start_line'],ref['end_line']))
        for item in data['items']:
            for ev in item['evidence']:windows.add((ev['file_path'],ev['line_number'],ev['line_number']+len(ev['quote'].splitlines())-1))
        merged=[]
        for file,start,end in sorted(windows):
            if merged and merged[-1][0]==file and start<=merged[-1][2]+1:
                merged[-1]=(file,merged[-1][1],max(end,merged[-1][2]))
            else:merged.append((file,start,end))
        windows=set(merged)
        limits=self.registry['execution']['claim_review']
        identity_limit=self.config['discovery']['batch_size']
        # Shared review limits, separate explicit import ledger; no discovery allowance reuse.
        require(len(parts)<=identity_limit and len(windows)<=limits['max_source_reads_per_batch'],'Import freshness call bound exceeded')
        root=Path(self.a.review_source_root).resolve(); local={}
        for file,start,end in windows:
            require(file in approval['source_manifest'],'Evidence file absent from approved source manifest')
            local[(file,start,end)]='\n'.join((root/file).read_text().splitlines()[start-1:end])+'\n'
        require(sum(len(v.encode()) for v in local.values())<=limits['max_input_bytes'],'Import freshness byte bound exceeded')
        ledger={'identity_attempts':0,'source_attempts':0,'max_identity_calls':identity_limit,'max_source_calls':limits['max_source_reads_per_batch']}
        path=self.work/(label+'.ledger.json');d.atomic_write(path,ledger)
        for part in parts:
            ledger['identity_attempts']+=1;d.atomic_write(path,ledger)
            payload=self.remote('mcm_get_symbol_details',part_id=part['id'])
            try:result=r.confirm(self.a.project_id,{'arguments':{'part_id':part['id']},'hint':{'file_path':part['file_path']},'provenance':[]},payload)
            except r.d.DiscoveryError as exc:raise GateError(str(exc)) from exc
            require(result['name']==part['name'],'Imported Part name changed')
        for (file,start,end),content in sorted(local.items()):
            ledger['source_attempts']+=1;d.atomic_write(path,ledger)
            live=self.review_source(file,start,end)
            require(live.splitlines()==content.splitlines(),'Approved source differs from MCP: '+file)
        for item in data['items']:
            for ev in item['evidence']:
                require(any(ev['quote'].strip() in '\n'.join(content.splitlines()[ev['line_number']-start:ev['line_number']-start+len(ev['quote'].splitlines())]) for (file,start,end),content in local.items() if file==ev['file_path'] and start<=ev['line_number']<=end),'Imported quote mismatch')
        self.import_bundle()  # Recheck local hashes after remote reads.
        d.atomic_write(self.work/(label+'.json'),{'status':'verified','batch_sha256':approval['final_batch_sha256'],'reviewer':approval['reviewer'],'coverage':'selected corrected records only'})
    def run_import(self):
        require(self.a.allow_partial,'Reviewed import requires --allow-partial; no complete-domain coverage claim')
        self.import_bundle()
        data=read(Path(self.a.review_import)/'batch.json')
        require(isinstance(data.get('batch_id'),str) and re.fullmatch(r'[a-z][a-z0-9_-]*',data['batch_id']) is not None,'Unsafe imported batch id')
        artifacts=[self.work/('import-'+n) for n in self.state['review_import']]+[self.work/'batches.json',self.root/'batches'/(data['batch_id']+'.json')]
        self.step('review-import',self.import_content,artifacts)
        self.state['upstream_partial']=True
        if self.a.stop_after in ('consolidate','publish'):
            label='import-freshness'
            self.step(label,lambda:self.import_freshness(label),[self.work/(label+'.json'),self.work/(label+'.ledger.json')])
            self.step('consolidate',self.consolidate,[self.root/'items.json',self.work/'consolidation.json'])
        if self.a.stop_after=='publish':
            self.step('publish',self.publish,[self.work/'publication.json',self.work/'import-publication-freshness.json',self.work/'import-publication-freshness.ledger.json'])
        self.state.update(status='partial',completed_through=self.a.stop_after);self.state.pop('error',None);self.save()
        print(json.dumps({'status':'partial','completed_through':self.a.stop_after,'review_mode':'explicit_import','run_file':str(self.state_path)}));return 2
    def run(self):
        self.installed()
        require(self.workspace.is_dir(),'Workspace missing')
        self.root.parent.mkdir(parents=True,exist_ok=True)
        with (self.root.parent/('.'+self.a.domain+'.lock')).open('a') as lock:
            try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError: raise GateError('Another run holds the domain lock')
            if self.a.resume:
                require(self.state_path.is_file(),'No checkpoint to resume')
                self.state=read(self.state_path)
                require(self.state['fingerprints']==self.fingerprints() and self.state['model']==self.a.model and self.state['mcp_url']==self.a.mcp_url and self.state['project_id']==self.a.project_id and self.state['domain_key']==self.a.domain,'Run input/config/model changed')
            else:
                require(not self.root.exists(),'Domain output already exists; use --resume for this run or a clean workspace')
                self.work.mkdir(parents=True); (self.root/'batches').mkdir()
                self.state={'run_id':str(uuid.uuid4()),'project_id':self.a.project_id,'domain_key':self.a.domain,'model':self.a.model,'mcp_url':self.a.mcp_url,'fingerprints':self.fingerprints(),'stages':{},'status':'running','created_at':time.time()}; self.save()
            if self.state.get('unavailable') and self.state.get('gap',{}).get('kind')=='review_capacity':
                for stage in self.state['stages'].values():
                    if stage.get('status')=='complete':
                        require(all(digest(p)==h for p,h in stage['artifacts'].items()),'Gap checkpoint artifact changed')
                progress('DOMAIN GAP REUSE: '+self.state['gap']['reason']);return 2
            try:
                self.step('preflight',self.preflight,[self.work/'preflight.json'])
                if self.a.resume:self.check_prerequisites(strict=False)
                require(bool(self.state.get('review_import'))==bool(getattr(self.a,'review_import',None)) or not self.a.resume,'Cannot switch review mode on resume')
                if getattr(self.a,'review_import',None):return self.run_import()
                self.step('discovery',self.discover,[self.work/'discovery.json'])
                self.step('shortlist',self.shortlist,[self.work/'shortlist.json',self.work/'resolution-input.json'],retryable=True)
                self.step('resolution',self.resolve,[self.work/'resolution.json'],retryable=True)
                reports=[read(self.work/(name+'.json')) for name in ('discovery','resolution')]
                self.state['upstream_partial']=any(x['status']!='complete' for x in reports); self.save()
                require(not self.state['upstream_partial'] or self.a.allow_partial,'Partial inputs require explicit --allow-partial; reports saved, resume without repeating searches')
                self.step('selection',self.choose,[self.work/'selection.json',self.work/'candidates.json'],retryable=True)
                planned_parts=read(self.work/'candidates.json')['candidates']
                batch_count=(len(planned_parts)+self.config['discovery']['batch_size']-1)//self.config['discovery']['batch_size']
                prompt_paths=[self.work/(f'{self.a.domain}-batch-{i+1:03d}.prompt.json') for i in range(batch_count)]
                self.step('planning',self.batch_plan,[self.work/'batches.json',*prompt_paths])
                if self.a.stop_after in ('consolidate','publish'):
                    for batch in read(self.work/'batches.json'):
                        path=self.root/'batches'/(batch['batch_id']+'.json')
                        self.step(batch['batch_id'],lambda b=batch:self.batch(b),[path])
                        label=batch['batch_id']+'.review'
                        self.step(label,lambda b=batch:self.review(b),[self.work/(label+'.json'),self.work/(batch['batch_id']+'.review-input.json'),self.work/(batch['batch_id']+'.review-ledger.json')])
                        selection_label=batch['batch_id']+'.accepted'
                        self.step(selection_label,lambda b=batch:self.select_reviewed(b),[self.work/(selection_label+'.json'),path])
                        self.require_review(batch)
                    self.reconcile_domain_dependencies()
                    if not any(read(self.root/'batches'/(b['batch_id']+'.json'))['items'] for b in read(self.work/'batches.json')):
                        self.state.update(status='partial',completed_through='review',unavailable=True);self.save();progress('DOMAIN GAP: no supported records; no publication attempted');return 2
                    self.step('consolidate',self.consolidate,[self.root/'items.json',self.work/'consolidation.json'])
                if self.a.stop_after=='publish':
                    self.step('publish',self.publish,[self.work/'publication.json'])
                self.state['status']='partial' if self.state['upstream_partial'] else 'complete'
                self.state.pop('error',None)
                self.state['completed_through']=self.a.stop_after; self.save()
                print(json.dumps({'status':self.state['status'],'completed_through':self.a.stop_after,'run_file':str(self.state_path)}))
                return 2 if self.state['upstream_partial'] else 0
            except ReviewCapacityError as exc:
                require(not any(k in self.state['stages'] for k in ('consolidate','publish')),'Cannot mark a write-stage run unavailable')
                self.state.update(status='partial',completed_through='review_capacity',unavailable=True,gap={'kind':'review_capacity','reason':str(exc),'unreviewed_records_published':False})
                self.state.pop('error',None);self.save();progress('DOMAIN GAP: '+str(exc)+'; preserving drafts, no publication');return 2
            except Exception as exc:
                self.state['status']='failed';self.state['error']=str(exc);self.save();raise

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('project-id','domain','workspace','model'):parser.add_argument('--'+key,required=True)
    parser.add_argument('--stop-after',choices=('plan','consolidate','publish'),default='plan')
    parser.add_argument('--discovery-report',help='Reuse a scoped schema-v2 discovery report and its consumed budget; identities are freshly resolved')
    parser.add_argument('--review-import',help='Directory with packet, decisions, version-2 handoff, batch and prior-review JSON; use a fresh workspace')
    parser.add_argument('--review-source-root',help='Local source root matching the approved manifest')
    parser.add_argument('--unavailable-domain',action='append',default=[],help='Project ledger domains with no published supported records')
    parser.add_argument('--allow-partial',action='store_true')
    parser.add_argument('--resume',action='store_true')
    parser.add_argument('--retry-failed',action='store_true',help='Retry each failed selector at most once; discovery/batches/publication are never auto-replayed')
    parser.add_argument('--mcp-url',default=os.getenv('MCP_URL') or os.getenv('AI_GATEWAY_URL') or 'http://127.0.0.1:8000')
    parser.add_argument('--part-count',type=d.positive,help='Confirmed Part count for this project. Skips another statistics call and sizes the discovery tier.')
    parser.add_argument('--timeout',type=d.positive,default=120)
    parser.add_argument('--tui-bin',default='legacyleap-tui')
    args=parser.parse_args(argv)
    try:
        require(bool(args.review_import)==bool(args.review_source_root),'Review import and source root must be supplied together')
        uuid.UUID(args.project_id)
        require(isinstance(args.model,str) and args.model.strip(),'model must be a nonempty model id')
        require(re.fullmatch(r'[a-z][a-z0-9_]*',args.domain) is not None,'Invalid domain')
        require((BASE/'domains'/f'{args.domain}.json').is_file(),'Unknown domain')
        return Runner(args).run()
    except (GateError,d.DiscoveryError,OSError,ValueError,KeyError,TypeError) as exc:
        print('ERROR: '+str(exc),file=sys.stderr);return 1
if __name__=='__main__':sys.exit(main())
ORCHESTRATION_PYTHON
