#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 - "$script_dir" "$@" <<'PROJECT_PYTHON'
"""Sequential project extraction; retain supported results, never replay uncertain writes."""
import argparse, fcntl, hashlib, json, os, shutil, subprocess, sys, time, types
from pathlib import Path
BASE=Path(sys.argv.pop(1))
def load_module():
 m=types.ModuleType('domain_runner');saved=sys.argv[:];sys.argv=[sys.argv[0],str(BASE)]
 try:exec((BASE/'extract-orchestrate.sh').read_text().split("<<'ORCHESTRATION_PYTHON'\n",1)[1].rsplit('\nORCHESTRATION_PYTHON',1)[0],m.__dict__)
 finally:sys.argv=saved
 return m
m=load_module()
def ordered_domains(registry, include_glossary=False):
 skip=[] if include_glossary else registry['execution']['skip_domains_unless_requested']
 order=[x for x in registry['run_order'] if x not in skip]
 seen=set()
 for domain in order:
  needed=list(registry['execution']['domain_dependencies'].get(domain,[]))
  if domain in registry['phases']['business']:needed+=registry['phases']['technical']
  m.require(set(needed)<=seen,'Registry prerequisites out of order: '+domain)
  seen.add(domain)
 return order

def exact_records(dataset, bundle):
 rows=[x for group in bundle.get('records_by_category',[]) for x in group.get('records',[])]
 expected={x['item_key']:x for x in dataset['items']};actual={x['item_key']:x for x in rows}
 m.require(len(expected)==len(dataset['items']) and len(actual)==len(rows) and set(actual)==set(expected),'Published key set differs')
 for key,item in expected.items():
  supplied={field:actual[key].get(field) for field in item}
  m.require(m.canonical_items([supplied])==m.canonical_items([item]),'Published field differs: '+key)
 return len(rows)

def validate_linked(original, current, allowed, keys):
 old={x['item_key']:x for x in original['items']}
 m.require(current.get('project_id')==original.get('project_id') and current.get('domain_key')==original.get('domain_key'),'Final consolidation changed scope')
 m.require(len(current['items'])==len(old) and {x['item_key'] for x in current['items']}==set(old),'Final consolidation changed item set')
 for item in current['items']:
  a={k:v for k,v in item.items() if k!='relationships'};b={k:v for k,v in old[item['item_key']].items() if k!='relationships'}
  m.require(m.canonical_items([a])==m.canonical_items([b]),'Final consolidation changed reviewed content')
  for rel in item['relationships']:
   m.require((rel['kind'],rel['target_domain']) in allowed and rel['target_key'] in keys.get(rel['target_domain'],set()),'Invalid final relationship')

class Project:
 def __init__(self,args):
  m.uuid.UUID(args.project_id)
  self.a=args;self.manifest=m.read(Path(args.manifest));self.registry=m.read(BASE/'registry.json')
  self.order=ordered_domains(self.registry,args.include_glossary);self.root=Path(args.output).resolve();self.root.mkdir(parents=True,exist_ok=True)
  self.path=self.root/'project-run.json';self.state=m.read(self.path) if self.path.exists() else {'project_id':args.project_id,'model':args.model,'domains':{},'status':'running','sessions_costed':[]}
  m.require(self.state['project_id']==args.project_id and self.state['model']==args.model,'Project checkpoint scope/model changed')
  self.client=m.d.Client(args.mcp_url,os.getenv('MCP_API_KEY') or os.getenv('AI_GATEWAY_API_KEY') or 'local-dev-key',120);self.names=None
 def save(self):m.d.atomic_write(self.path,self.state)
 def call(self,name,**args):
  if self.names is None:self.names=self.client.connect()
  value=self.client.call(m.d.resolve_tool(self.names,name),{'project_id':self.a.project_id,**args})
  m.require(value.get('project_id',value.get('_source',{}).get('project_id'))==self.a.project_id,'Readback project mismatch')
  return value
 def verify(self,domain,workspace):
  dataset=m.read(Path(workspace)/'.legacyleap/extraction/output'/self.a.project_id/domain/'items.json')
  m.require(dataset.get('project_id')==self.a.project_id and dataset.get('domain_key')==domain,'Dataset scope mismatch')
  roster=self.call('mcm_list_application_domains');row=next((x for x in roster['domains'] if x['domain_key']==domain),{})
  m.require(row.get('item_count')==len(dataset['items']) and row.get('record_count')==len(dataset['items']) and row.get('records_without_evidence')==0,'Published counts/evidence mismatch')
  bundle=self.call('mcm_get_domain_bundle',domain_key=domain,max_records=300,offset=0,detail='full',evidence_per_record=10)
  m.require(not bundle.get('_pagination',{}).get('has_more'),'Readback exceeds supported page bound; do not claim complete verification')
  exact_records(dataset,bundle)
  searches=[]
  # Retrieval checks are bounded by each domain's emitted item count, not a global scan.
  expected={item['item_key'] for item in dataset['items']}
  remaining=set(expected)
  for item in dataset['items']:
   if not remaining:break
   if item['item_key'] not in remaining:continue
   found=self.call('mcm_search_application_domains',domain_key=domain,query=item['item_name'],limit=20)
   m.require(found.get('_source',{}).get('backend')=='qdrant','Vector readback unavailable')
   keys={x['item_key'] for x in found.get('results',[]) if x.get('domain_key')==domain}
   m.require(item['item_key'] in keys and keys<=expected,'Vector record missing or stale')
   remaining-=keys;searches.append(found)
  m.require(not remaining,'Vector retrieval incomplete')
  m.d.atomic_write(self.root/(domain+'-vector-readback.json'),searches)
  m.d.atomic_write(self.root/(domain+'-readback.json'),{'roster':row,'bundle':bundle})
  return {'run_id':row['run_id'],'items':len(dataset['items']),'dataset_sha256':m.digest(Path(workspace)/'.legacyleap/extraction/output'/self.a.project_id/domain/'items.json')}
 def target_preflight(self,domain,job,workspace):
  rows=self.call('mcm_list_application_domains')['domains']
  existing=next((row for row in rows if row['domain_key']==domain),None)
  if existing is None:return
  checkpoint=Path(workspace)/'.legacyleap/extraction/output'/self.a.project_id/domain/'.orchestration/run.json'
  if checkpoint.exists() and m.read(checkpoint).get('stages',{}).get('publish',{}).get('status')=='complete':return
  m.require(job.get('reconcile_existing') is True and job.get('review_import'),'Existing domain requires explicit reviewed reconciliation; will not overwrite unrelated data')
  intended=m.read(Path(job['review_import'])/'batch.json')
  bundle=self.call('mcm_get_domain_bundle',domain_key=domain,max_records=300,offset=0,detail='full',evidence_per_record=10)
  m.require(not bundle.get('_pagination',{}).get('has_more'),'Existing domain exceeds reconciliation bound')
  actual={x['item_key']:x for g in bundle.get('records_by_category',[]) for x in g['records']}
  m.require(set(actual)=={x['item_key'] for x in intended['items']},'Reconciliation would add/retain unrelated keys')
  def locators(item):return {(x['part_id'],x['role'],x['file_path'],x['line_number']) for x in item['evidence']}
  for item in intended['items']:
   m.require(item['category_key']==actual[item['item_key']]['category_key'] and locators(item)==locators(actual[item['item_key']]),'Reconciliation would retain stale categories/evidence; separate repair required')
 def costs(self,workspace,domain):
  if not self.a.cost_script:
   self.state['cost_collection']='not configured; set EXTRACT_COST_SCRIPT';self.save();return
  work=Path(workspace)/'.legacyleap/extraction/output'/self.a.project_id/domain/'.orchestration'
  sessions=set()
  for log in work.glob('*.jsonl'):
   for line in log.read_text().splitlines():
    try:s=json.loads(line).get('sessionID')
    except ValueError:continue
    if s:sessions.add(s)
  for session in sorted(sessions-set(self.state['sessions_costed'])):
   subprocess.run([sys.executable,self.a.cost_script,'--session',session,'-o',str(self.root/'cost'/session)],env={**os.environ,'TZ':'Asia/Kolkata'},check=True,stdout=subprocess.DEVNULL)
   self.state['sessions_costed'].append(session);self.save()
 def final_freshness(self,domain,job):
  args=argparse.Namespace(workspace=job['workspace'],project_id=self.a.project_id,domain=domain,model=self.a.model,mcp_url=self.a.mcp_url,timeout=120)
  runner=m.Runner(args);original=runner.work;runner.state=m.read(runner.state_path)
  m.require(runner.state['stages'].get('publish',{}).get('status')=='complete','Final linking requires a completed supervised publication checkpoint')
  fresh=self.root/'final-freshness'/domain;fresh.mkdir(parents=True,exist_ok=False)
  runner.work=fresh;runner.state_path=fresh/'run.json'
  shutil.copy2(original/'batches.json',fresh/'batches.json')
  if runner.state.get('review_import'):
   bundle=fresh/'bundle';bundle.mkdir()
   for name in runner.state['review_import']:shutil.copy2(original/('import-'+name),bundle/name)
   args.review_import=str(bundle);args.review_source_root=m.read(bundle/'packet.json')['source_root']
   runner.import_freshness('verified')
  else:
   parts={part['id']:part for batch in m.read(original/'batches.json') for part in batch['candidates']}
   limit=len(parts)
   m.require(limit>=0,'Final identity bound exceeded')
   ledger={'identity_attempts':0,'max_identity_calls':limit}
   for part in parts.values():
    ledger['identity_attempts']+=1;m.d.atomic_write(fresh/'identity-ledger.json',ledger)
    payload=runner.remote('mcm_get_symbol_details',part_id=part['id'])
    confirmed=m.r.confirm(self.a.project_id,{'arguments':{'part_id':part['id']},'hint':{'file_path':part['file_path']},'provenance':[]},payload)
    m.require(confirmed['name']==part['name'],'Final Part name changed')
   for batch in m.read(original/'batches.json'):
    if (original/(batch['batch_id']+'.accepted.json')).exists():
     runner.work=original
     try:runner.accepted_review(batch)
     finally:runner.work=fresh
    packet=m.read(original/(batch['batch_id']+'.review-input.json'))
    m.require(packet['batch_sha256']==m.digest(original/(batch['batch_id']+'.original.json') if (original/(batch['batch_id']+'.accepted.json')).exists() else runner.root/'batches'/(batch['batch_id']+'.json')),'Reviewed batch changed before final linking')
    contexts=packet['source_context'];limit=runner.registry['execution']['claim_review']['max_source_reads_per_batch']
    m.require(len(contexts)<=limit,'Final freshness source bound exceeded')
    ledger={'source_attempts':0,'max_source_calls':limit}
    for context in contexts.values():
     ledger['source_attempts']+=1;m.d.atomic_write(fresh/(batch['batch_id']+'.ledger.json'),ledger)
     current=runner.review_source(context['file_path'],context['start_line'],context['end_line'])
     m.require(current.splitlines()==context['content'].splitlines(),'Reviewed source changed before final linking')
   m.d.atomic_write(fresh/'verified.json',{'status':'verified','kind':'machine-reviewed-source-context'})
 def link(self):
  workspace=Path(self.manifest['link_workspace']).resolve()
  root=workspace/'.legacyleap/extraction/output'/self.a.project_id
  stage=self.state.get('link',{})
  active=[d for d in self.order if self.state.get('domains',{}).get(d,{}).get('status')!='unavailable']
  if stage.get('status')=='verified':
   for domain in active:
    m.require(self.verify(domain,workspace)==stage['verification'][domain],'Final linked dataset changed')
   return
  m.require(not stage,'Final linking outcome requires reconciliation; never automatically replay')
  if not active:
   self.state['link']={'status':'verified','verification':{},'note':'No supported domains; nothing published'};self.save();return
  self.state['link']={'status':'running'};self.save()
  original={}
  try:
   for domain in active:
    self.final_freshness(domain,self.manifest['domains'][domain])
    source=Path(self.manifest['domains'][domain]['workspace'])/'.legacyleap/extraction/output'/self.a.project_id/domain
    original[domain]=m.read(source/'items.json')
    target=root/domain;m.require(not target.exists(),'Link workspace must have fresh output')
    shutil.copytree(source/'batches',target/'batches');shutil.copy2(source/'items.json',target/'items.json')
   work=root/'.project-link';work.mkdir(parents=True)
   for label,agent,tool in [('consolidate','consolidate-domain','scan_consolidate'),('publish','extend-meta-model','scan_extend')]:
    log=work/(label+'.jsonl')
    if label=='publish':
     for domain in active:
      m.require(self.verify(domain,self.manifest['domains'][domain]['workspace'])==self.state['domains'][domain]['verification'],'Published domain changed during final consolidation')
    try:
     with log.open('w') as out,(work/(label+'.stderr')).open('w') as err:
      result=subprocess.run(['legacyleap-tui','run','--format','json','--agent',agent,'-m',self.a.model,f'project_id={self.a.project_id} domain=all. Call {tool} exactly once. Return its output.'],cwd=workspace,env={**os.environ,'PWD':str(workspace)},stdout=out,stderr=err,timeout=600)
    finally:
     events=[]
     if log.exists():
      for line in log.read_text().splitlines():
       try:events.append(json.loads(line))
       except ValueError:continue
     for sid in ({x.get('sessionID') for x in events if x.get('sessionID')} if self.a.cost_script else set()):
      subprocess.run([sys.executable,self.a.cost_script,'--session',sid,'-o',str(self.root/'cost'/sid)],env={**os.environ,'TZ':'Asia/Kolkata'},check=True,stdout=subprocess.DEVNULL)
      if sid not in self.state['sessions_costed']:self.state['sessions_costed'].append(sid)
      self.save()
    m.require(result.returncode==0,'Final wrapper failed')
    calls=[x['part'] for x in events if x.get('type')=='tool_use']
    m.require(len(calls)==1 and calls[0].get('tool')==tool,'Unexpected final wrapper tool calls')
    call=calls[0]['state'];args=call.get('input',{})
    m.require(call.get('status')=='completed' and args.get('project_id')==self.a.project_id and args.get('domain')=='all' and not args.get('output_dir'),'Final wrapper scope changed')
    result=json.loads(call['output']);m.require(result.get('success') is True and result.get('project_id')==self.a.project_id,'Final wrapper reported failure')
    rows=result.get('domains',[]);m.require(len(rows)==len(active) and {r['domain_key'] for r in rows}==set(active),'Final wrapper domain scope mismatch')
    m.d.atomic_write(self.root/('final-'+label+'.json'),result)
    if label=='consolidate':
     keys={d:{x['item_key'] for x in original[d]['items']} for d in active}
     for domain in active:
      current=m.read(root/domain/'items.json')
      allowed={(r['kind'],r['target_domain']) for r in self.registry['domains'][domain].get('relates_to',[])}
      validate_linked(original[domain],current,allowed,keys)
    else:
     for row in rows:
      m.publication_result(row,len(original[row['domain_key']]['items']))
      expected_links=sum(len(item['relationships']) for item in m.read(root/row['domain_key']/'items.json')['items'])
      m.require(row.get('relationships_skipped')==0 and row.get('relationships_created')==expected_links,'Final relationship publication incomplete')
   verification={domain:self.verify(domain,workspace) for domain in active}
   self.state['link']={'status':'verified','verification':verification};self.save()
  except Exception as exc:
   self.state['link'].update(status='failed',error=str(exc));self.state['status']='failed';self.save();raise
 def run(self):
  m.progress(f'PROJECT project={self.a.project_id} model={self.a.model} mode=sequential domains={len(self.order)} checkpoint={self.path}')
  if self.state.get('link',{}).get('status')=='verified':
   m.progress('RESUME: verifying completed publication; no extraction replay');self.link();return
  jobs=self.manifest['domains'];m.require(set(self.order)<=set(jobs),'Manifest must cover every enabled domain')
  self.state['status']='running';self.save()
  for index,domain in enumerate(self.order,1):
   m.progress(f'DOMAIN {index}/{len(self.order)} {domain}')
   if self.state['domains'].get(domain,{}).get('status')=='unavailable':
    m.progress('DOMAIN GAP retained: '+domain);continue
   job=jobs[domain];workspace=str(Path(job['workspace']).resolve());old=self.state['domains'].get(domain,{})
   if old.get('status')=='verified':
    checked=self.verify(domain,workspace);m.require(checked==old['verification'],'Verified domain changed; reconcile before continuing');continue
   self.state['domains'][domain]={'status':'running','workspace':workspace};self.save()
   try:
    if not job.get('published'):
     self.target_preflight(domain,job,workspace)
     command=['bash',str(BASE/'extract-orchestrate.sh'),'--workspace',workspace,'--project-id',self.a.project_id,'--domain',domain,'--model',self.a.model,'--allow-partial','--stop-after','publish','--mcp-url',self.a.mcp_url]
     checkpoint=Path(workspace)/'.legacyleap/extraction/output'/self.a.project_id/domain/'.orchestration/run.json'
     if checkpoint.exists():command+=['--resume']
     for unavailable,record in self.state['domains'].items():
      if record.get('status')=='unavailable':command+=['--unavailable-domain',unavailable]
     for field,flag in [('discovery_report','--discovery-report'),('review_import','--review-import'),('review_source_root','--review-source-root')]:
      if job.get(field):command += [flag,job[field]]
     try:result=subprocess.run(command,check=False)
     finally:self.costs(workspace,domain)
     m.require(result.returncode in (0,2),'Domain stopped: '+domain)
     if m.read(checkpoint).get('unavailable'):
      self.state['domains'][domain].update(status='unavailable',reason=m.read(checkpoint).get('gap',{}).get('reason','No supported records after bounded review; no publication'));self.save();m.progress('DOMAIN GAP: '+domain+'; continuing');continue
    verification=self.verify(domain,workspace)
    self.state['domains'][domain].update(status='verified',verification=verification);self.save()
    m.progress(f'DOMAIN VERIFIED {domain}: graph/vector readback passed')
   except Exception as exc:
    self.state['domains'][domain].update(status='failed',error=str(exc));self.state['status']='failed';self.save();raise
  m.progress('FINAL: source freshness, consolidation, publication and readback')
  self.link()
  self.state['status']='completed_with_gaps' if any(v.get('status')=='unavailable' for v in self.state['domains'].values()) else 'published_partial_coverage';self.save()
  print(json.dumps({'status':self.state['status'],'domains':len(self.order),'final_linking':'verified'}))

def configure(argv=None):
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('assignments',nargs='*',help='project_id=UUID')
 p.add_argument('--project-id');p.add_argument('--model',default=os.getenv('EXTRACT_MODEL') or os.getenv('FSD_MODEL'))
 p.add_argument('--manifest');p.add_argument('--output');p.add_argument('--cost-script',default=os.getenv('EXTRACT_COST_SCRIPT'))
 p.add_argument('--mcp-url',default=os.getenv('MCP_URL') or os.getenv('AI_GATEWAY_URL') or 'http://127.0.0.1:8000')
 p.add_argument('--include-glossary',action='store_true')
 p.add_argument('--parallel-batches',type=int,default=os.getenv('EXTRACT_BATCH_SIZE','1'))
 a=p.parse_args(argv)
 for value in a.assignments:
  key,sep,val=value.partition('=')
  if key!='project_id' or not sep or a.project_id:p.error('Expected one project_id=UUID')
  a.project_id=val
 if not a.project_id:p.error('project_id is required')
 m.uuid.UUID(a.project_id)
 if not a.model:p.error('Set EXTRACT_MODEL or pass --model')
 if a.parallel_batches!=1:p.error('This runner currently supports sequential extraction only; use EXTRACT_BATCH_SIZE=1')
 a.mcp_url=a.mcp_url.rstrip('/')
 if not a.mcp_url.endswith('/mcp'):a.mcp_url+='/mcp'
 a.mcp_url+='/'
 if a.cost_script:m.require(Path(a.cost_script).is_file(),'Cost script does not exist')
 a.output=str(Path(a.output).resolve()) if a.output else str(Path.cwd()/'.legacyleap/extraction/runs'/a.project_id)
 return a

def provision_linked_workspace(installed_workspace, dest):
 # Share installed agents/config without copying credentials or previous outputs.
 installed=Path(installed_workspace).resolve();root=installed/'.legacyleap'
 m.require(root.is_dir() and (installed/'legacyleap.json').is_file(),'Run from an installed Leap workspace')
 dest=Path(dest)
 m.require(not dest.exists(),'Incomplete workspace preparation: inspect before retry')
 dest.mkdir(parents=True);(dest/'.legacyleap').mkdir()
 for entry in root.iterdir():
  if entry.name!='extraction':(dest/'.legacyleap'/entry.name).symlink_to(entry,target_is_directory=entry.is_dir())
 (dest/'legacyleap.json').symlink_to(installed/'legacyleap.json')
 return dest

def prepare_workspace(a):
 if a.manifest:return
 workspace=Path.cwd().resolve()
 m.require((workspace/'.legacyleap').is_dir() and (workspace/'legacyleap.json').is_file(),'Run from an installed Leap workspace')
 root=Path(a.output);manifest=root/'manifest.json'
 if manifest.exists():
  a.manifest=str(manifest);return
 m.require(not (root/'project-run.json').exists(),'Existing checkpoint has no manifest; restore it instead of recreating')
 registry=m.read(BASE/'registry.json');link=root/'link-workspace'
 provision_linked_workspace(workspace, link)
 m.d.atomic_write(manifest,{'domains':{d:{'workspace':str(workspace)} for d in ordered_domains(registry,a.include_glossary)},'link_workspace':str(link)})
 a.manifest=str(manifest)

def main():
 try:
  a=configure();Path(a.output).mkdir(parents=True,exist_ok=True)
  with (Path(a.output)/'.project.lock').open('a') as lock:
   fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);prepare_workspace(a);Project(a).run()
  return 0
 except Exception as exc:print('ERROR: '+str(exc),file=sys.stderr);return 1
if __name__=='__main__':sys.exit(main())
PROJECT_PYTHON
