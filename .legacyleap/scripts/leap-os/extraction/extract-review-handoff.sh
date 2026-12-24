#!/usr/bin/env bash
set -euo pipefail
exec python3 - "$@" <<'HANDOFF_PYTHON'
"""Bind explicit content decisions to a local draft and source; never publish."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def require(ok, message):
    if not ok: raise ValueError(message)
def load(path): return json.loads(path.read_text())
def validate(packet_path, decisions, source_root):
    packet = load(packet_path)
    require(packet.get('artifact_kind') == 'human_review_draft_not_publication_payload', 'Expected a review draft, not a checkpoint')
    require(packet.get('publication_eligible') is False, 'Draft must not authorize publication')
    for key in ('project_id', 'domain'):
        require(isinstance(packet.get(key), str) and packet[key].strip(), 'Missing scope')
    items = packet.get('items')
    require(isinstance(items, list) and items, 'Empty review packet')
    keys = [i['item_key'] for i in items]
    require(all(isinstance(k,str) and k for k in keys) and len(keys)==len(set(keys)), 'Duplicate or missing item key')
    manifest = packet.get('source_manifest')
    require(isinstance(manifest,dict) and manifest, 'Missing source manifest')
    root = source_root.resolve(strict=True)
    require(root.is_dir(), 'Source root must be a directory')
    for rel, expected in manifest.items():
        require(not Path(rel).is_absolute() and '..' not in Path(rel).parts, 'Unsafe source path')
        path = (root / rel).resolve(strict=True)
        require(path.is_relative_to(root) and path.is_file(), 'Source escaped root')
        require(sha(path)==expected, 'Source changed: '+rel)
    for item in items:
        require(isinstance(item.get('proposed_statement'),str) and item['proposed_statement'].strip(), 'Missing proposed statement')
        require(isinstance(item.get('unknowns'),list), 'Missing explicit unknowns')
        refs = item.get('source_refs')
        require(isinstance(refs,list) and refs, 'Missing item evidence')
        for ref in refs:
            rel=ref['file_path']; start=ref['start_line']; end=ref['end_line']
            require(rel in manifest and ref.get('file_sha256')==manifest[rel], 'Evidence not bound to source manifest')
            require(type(start) is int and type(end) is int and 1<=start<=end<=len((root/rel).read_text().splitlines()), 'Invalid source range')
    require(decisions.get('packet_sha256')==sha(packet_path), 'Decisions refer to changed packet')
    reviewer=decisions.get('reviewer',{})
    require(reviewer.get('kind') in ('human','assistant') and isinstance(reviewer.get('name'),str) and reviewer['name'].strip(), 'Reviewer attribution required')
    require(isinstance(decisions.get('authorization'),str) and decisions['authorization'].strip(), 'Decision authority must be stated')
    rows=decisions.get('decisions')
    require(isinstance(rows,list) and len(rows)==len(keys), 'Every item needs one decision')
    seen=set()
    for row in rows:
        key=row.get('item_key')
        require(key in keys and key not in seen, 'Unknown or duplicate decision'); seen.add(key)
        require(row.get('decision') in ('accept','exclude','changes_requested'), 'Invalid content decision')
        require(isinstance(row.get('reason'),str) and row['reason'].strip(), 'Decision reason required')
    require(not any(x['decision']=='changes_requested' for x in rows), 'Unresolved changes block handoff')
    accepted=[x['item_key'] for x in rows if x['decision']=='accept']
    require(accepted, 'No accepted content')
    return packet, accepted

def build(packet_path, decisions_path, source_root, batch_path=None, history_path=None):
    decisions=load(decisions_path)
    packet,accepted=validate(packet_path,decisions,source_root)
    result={'version':1,'kind':'content_review_handoff','project_id':packet['project_id'],'domain':packet['domain'],
            'packet_sha256':sha(packet_path),'decisions_sha256':sha(decisions_path),
            'source_manifest':packet['source_manifest'],'reviewer':decisions['reviewer'],
            'accepted_item_keys':accepted,'excluded_item_keys':[r['item_key'] for r in decisions['decisions'] if r['decision']=='exclude'],
            'status':'content_reviewed_not_publishable','publication_authorized':False}
    if batch_path is not None:
        require(history_path is not None,'Prior review history is required')
        require(decisions.get('final_batch_sha256')==sha(batch_path),'Final records lack exact approval')
        require(decisions.get('prior_review_sha256')==sha(history_path),'Prior review history not bound')
        batch=load(batch_path)
        require(batch.get('project_id')==packet['project_id'] and batch.get('domain_key')==packet['domain'],'Final batch scope mismatch')
        keys=[i['item_key'] for i in batch['items']]
        require(len(keys)==len(set(keys)) and set(keys)==set(accepted),'Final batch differs from accepted item set')
        result.update(version=2,final_batch_sha256=sha(batch_path),prior_review_sha256=sha(history_path))
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('prepare','verify'))
    p.add_argument('--packet',type=Path,required=True)
    p.add_argument('--decisions',type=Path,required=True)
    p.add_argument('--source-root',type=Path,required=True)
    p.add_argument('--handoff',type=Path,required=True)
    p.add_argument('--batch',type=Path)
    p.add_argument('--prior-review',type=Path)
    a=p.parse_args(); decisions=load(a.decisions)
    expected=build(a.packet,a.decisions,a.source_root,a.batch,a.prior_review)
    accepted=expected['accepted_item_keys']
    if a.action=='prepare':
        # Exclusive creation preserves prior handoffs, even on repeated invocation.
        with a.handoff.open('x') as f: json.dump(expected,f,indent=2); f.write('\n')
    else:
        require(load(a.handoff)==expected,'Handoff changed or does not match current inputs')
    print(json.dumps({'status':'verified' if a.action=='verify' else 'prepared','accepted':len(accepted),'reviewer_kind':decisions['reviewer']['kind'],'publication_authorized':False}))
if __name__=='__main__':
    try: main()
    except (ValueError,KeyError,TypeError,OSError) as e:
        print('ERROR: '+str(e),file=sys.stderr);sys.exit(1)
HANDOFF_PYTHON
