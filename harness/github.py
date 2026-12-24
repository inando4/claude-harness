"""GitHub adapter using the installed gh API interface (no model calls)."""
import json
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import quote


def api(h,endpoint):
    for attempt in range(2):
        try:return json.loads(h.run(['gh','api','--method','GET',endpoint],timeout=30))
        except subprocess.TimeoutExpired:
            if attempt:raise
            time.sleep(1)
    raise AssertionError('unreachable')


def pages(h,endpoint,key):
    rows=[];page=1
    while True:
        value=api(h,endpoint+('&' if '?' in endpoint else '?')+f'per_page=100&page={page}')
        batch=value[key] if key else value
        rows.extend(batch)
        if len(batch)<100:return rows
        page+=1


def required_checks(h,repo,policy):
    branch=api(h,f'repos/{repo}/branches/'+quote(policy['base'],safe=''))
    protection=branch.get('protection',{}).get('required_status_checks',{}) or {}
    required=set(policy.get('requiredChecks',[])) | set(protection.get('contexts',[]))
    required.update(v['context'] for v in protection.get('checks',[]))
    # Rulesets may protect a branch without classic branch protection.
    rules=pages(h,f'repos/{repo}/rules/branches/'+quote(policy['base'],safe=''),None)
    for rule in rules:
        if rule['type']=='required_status_checks':
            required.update(v['context'] for v in rule['parameters']['required_status_checks'])
    return required


def preflight(h,tree,policy):
    url=h.run(['git','remote','get-url','--all','--push',policy['remote']],cwd=tree)
    match=re.fullmatch(r'(?:https://github\.com/|git@github\.com:)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?',url)
    h.require(match,'El remoto de publicación debe ser GitHub sin credenciales en la URL.')
    h.require(h.run(['git','remote','get-url','--all',policy['remote']],cwd=tree)==url,
              'Usa un único destino idéntico para lectura y push; se conservan los remotos existentes.')
    repo=match.group(1)
    data=api(h,'repos/'+repo)
    h.require(data.get('permissions',{}).get('push') and not data.get('archived'),'Sin permisos de escritura o repositorio archivado.')
    required_checks(h,repo,policy)
    for workflow in policy['workflows']:
        wf=api(h,'repos/'+repo+'/actions/workflows/'+quote(workflow,safe=''))
        h.require(wf.get('state')=='active','Workflow CI inactivo: '+workflow)
    for key in ['user.name','user.email']:
        h.require(h.run(['git','config','--get',key],cwd=tree),'Falta identidad Git: '+key)
    return {'repository':repo,'remoteUrl':url,'base':policy['base']}


def setup(h):
    cfg=h.publication_module().settings(h)
    if not cfg.get('enabled'):return {'status':'disabled'}
    h.publication_module().validate(h)
    targets={name:preflight(h,h.repository_root(None,name),item) for name,item in cfg['repositories'].items()}
    return {'status':'passed','targets':targets}


def validate_pr(h,item,policy,pr):
    """Validate the exact published revision, including squash/rebase merges."""
    repo=item['github']['repository']
    h.require(pr.get('head',{}).get('sha')==item['commit'],
              'El head del PR cambió después de publicar: esperado '+item['commit']+
              ', actual '+str(pr.get('head',{}).get('sha'))+
              '. No es el SHA del squash/merge. Se conserva el trabajo; con el PR abierto, '+
              'review-correction muestra los commits posteriores para que el usuario decida si se aceptan.')
    h.require(pr.get('number')==item['pr']['number'] and
              pr.get('head',{}).get('sha')==item['commit'] and
              pr.get('base',{}).get('ref')==policy['base'] and
              pr.get('base',{}).get('repo',{}).get('full_name','').lower()==repo.lower(),
              'Cambió la identidad, revisión o destino del PR; se conserva el trabajo.')
    if pr.get('state')=='open':
        h.require(not pr.get('merged'), 'Estado del PR inconsistente.')
        return 'open'
    h.require(pr.get('state')=='closed' and pr.get('merged') is True and pr.get('merged_at'),
              'PR cerrado sin fusionar; se conserva el trabajo.')
    merge=pr.get('merge_commit_sha')
    h.require(merge, 'Falta identidad de la fusión; se conserva el trabajo.')
    # GitHub returns the resulting commit for merge, squash and rebase. Check that
    # result against the current destination, not ancestry of a pre-squash head.
    comparison=api(h,f'repos/{repo}/compare/{quote(merge,safe="")}...{quote(policy["base"],safe="")}')
    h.require(comparison.get('status') in {'ahead','identical'} and
              comparison.get('merge_base_commit',{}).get('sha')==merge,
              'La fusión no está respaldada en el destino remoto; se conserva el trabajo.')
    return 'merged'


def cleanup_pr(h,item,policy):
    pr=api(h,f'repos/{item["github"]["repository"]}/pulls/{item["pr"]["number"]}')
    state=validate_pr(h,item,policy,pr)
    if state=='open':
        remote=h.publication_module().out(h,item['source'],'ls-remote',policy['remote'],'refs/heads/'+item['branch'])
        h.require(remote and remote.split()[0]==item['commit'],'Respaldo remoto cambió; no se limpia.')
    return state


def position(h,item,policy):
    """State of the published PR and the commit it holds now, whoever pushed it."""
    pr=api(h,f'repos/{item["github"]["repository"]}/pulls/{item["pr"]["number"]}')
    head=pr.get('head',{}).get('sha');h.require(head,'GitHub no informó el commit del PR.')
    return validate_pr(h,dict(item,commit=head),policy,pr),head


def run_belongs_to_pr(run,pr,item,workflow):
    """GitHub drops pull_requests associations after merge; retain exact-run proof."""
    if run.get('head_sha')!=item['commit']:return False
    associated=run.get('pull_requests',[])
    if associated:return any(p.get('number')==pr['number'] for p in associated)
    if not pr.get('merged') or run.get('event')!='pull_request':return False
    prior=item.get('ci',{})
    if prior.get('commit')==item['commit']:
        expected=f'https://github.com/{item["github"]["repository"]}/actions/runs/{run.get("id")}'
        for proof in prior.get('details',[]):
            if proof.get('workflow')==workflow and (proof.get('runId')==run.get('id') or proof.get('url')==expected):
                return True
    # Merge before the first poll: match the branch, source repository and PR's
    # lifetime too. Missing metadata is not evidence and leaves CI pending.
    created=run.get('created_at');opened=pr.get('created_at');merged=pr.get('merged_at')
    source=pr.get('head',{}).get('repo') or {}
    return bool(created and opened and merged and opened<=created<=merged and
                source.get('id') and source.get('id')==(run.get('head_repository') or {}).get('id') and
                pr['head'].get('ref') and pr['head']['ref']==run.get('head_branch'))


def ensure_pr(h,s,name):
    item=s['publication']['repos'][name];target=item['github'];repo=target['repository']
    owner=repo.split('/')[0]
    endpoint='repos/'+repo+'/pulls?state=all&head='+quote(owner+':'+item['branch'],safe='')+'&base='+quote(target['base'],safe='')
    candidates=pages(h,endpoint,None);reused=bool(candidates)
    h.require(len(candidates)<=1,'Varios PR para la rama; requiere revisión.')
    if not candidates:
        directory=h.jobdir(s['id'])/'publication'/name
        body=directory/'pr.md'
        # Specs and prior verified summaries are already available; no extra agent to draft a PR.
        # The user's own words stay private: only the short title of a request is published.
        titles=[s['request']['title']] if s.get('request') else []
        for relative in [] if titles else h.spec_paths(s):
            text=(Path(s['worktree'])/relative).read_text()
            titles.append(next((v.lstrip('# ').strip() for v in text.splitlines() if v.startswith('# ')),Path(relative).stem))
        title=(' / '.join(titles) or s['id'])[:180]
        counts={k:v.get('tests') for k,v in s.get('tests',{}).items()}
        qa=s.get('qa',{})
        criteria='\n'.join('- '+str(v.get('id','criterio'))+': '+str(v.get('status',''))+(' (comprobado en una revisión anterior de este trabajo; sus archivos no cambiaron)' if v.get('keptFrom') else '') for v in qa.get('criteria',[]))
        decisions=''.join('- '+v['id']+' (ciclo '+str(v['cycle'])+'): '+v['text']+'\n' for v in s.get('scopeDecisions',[]))
        validation='Validación local aprobada por QA y revisión humana; documentación '+('revisada' if s.get('documentation') else 'actualizada')+'.'
        lane=h.runtime_module('lane')
        if lane.fast(s):
            files=[v for row in s['publication']['repos'].values() for v in
                   h.run(['git','diff','--name-only','-z',row['base'],row['commit']],cwd=row['worktree']).split('\0')]
            validation=('Validación local aprobada por QA acotado '+('a la API cambiada, con llamadas reales al backend' if lane.form(s)=='api' else 'a las pantallas cambiadas, en escritorio y teléfono')+', y por revisión humana; '
                        +('documentación actualizada.' if any(h.documentation_path(v) or v.endswith('.md') for v in files) else 'sin cambios de documentación.'))
        documents=h.runtime_module('doc_map').published(s,name) if s.get('documentation') else ''
        body.write_text('Implementa '+title+'.\n\n'+validation+'\n\n'+lane.published(h,s)+'\n\n'
                        +'Pruebas: '+json.dumps(counts,ensure_ascii=False)+'.\n\n'+criteria+'\n'+documents
                        +('\nDecisiones de alcance del usuario durante el trabajo:\n'+decisions if decisions else ''))
        h.run(['gh','pr','create','--repo',repo,'--base',target['base'],'--head',item['branch'],
               '--title',title,'--body-file',str(body)],cwd=item['worktree'],timeout=60)
        candidates=pages(h,endpoint,None)
    h.require(len(candidates)==1,'No se pudo confirmar el PR creado.')
    pr=api(h,f'repos/{repo}/pulls/{candidates[0]["number"]}')
    for _ in range(5):
        # GitHub can serve the previous head for a few seconds after pushing to an existing PR.
        if not reused or pr.get('head',{}).get('sha')==item['commit']:break
        time.sleep(2);pr=api(h,f'repos/{repo}/pulls/{candidates[0]["number"]}')
    validate_pr(h,dict(item,pr={'number':pr['number']}),s['publication']['policy']['repositories'][name],pr)
    return {'number':pr['number'],'url':pr['html_url']}


def ci(h,item,policy):
    """Require observed, successful configured workflows plus required status/check contexts."""
    repo=item['github']['repository'];number=item['pr']['number'];commit=item['commit']
    pr=api(h,f'repos/{repo}/pulls/{number}')
    validate_pr(h,item,policy,pr)
    state='passed';details=[]
    tested_merge=pr.get('merge_commit_sha') if not pr.get('merged') else (
        item.get('ci',{}).get('testedMergeSha') if item.get('ci',{}).get('commit')==commit else None)
    for workflow in policy['workflows']:
        endpoint=f'repos/{repo}/actions/workflows/{quote(workflow,safe="")}/runs?event=pull_request&head_sha={commit}'
        runs=[r for r in pages(h,endpoint,'workflow_runs') if run_belongs_to_pr(r,pr,item,workflow)]
        latest=max(runs,key=lambda r:(r['id'],r.get('run_attempt',1))) if runs else None
        if not latest or latest.get('status')!='completed':result='pending'
        elif latest.get('conclusion')=='success':result='passed'
        else:result='failed'
        details.append({'workflow':workflow,'status':result,'url':latest.get('html_url') if latest else None,
                        'runId':latest.get('id') if latest else None,'runAttempt':latest.get('run_attempt') if latest else None})
        if result=='failed':state='failed'
        elif result=='pending' and state!='failed':state='pending'
    # Protected-branch requirements are inspected at runtime so changes cannot silently weaken the gate.
    required=required_checks(h,repo,policy)
    if required:
        # GitHub may run checks against the PR's test-merge commit; both must belong to this exact PR head.
        refs=[commit]
        if tested_merge:refs.append(tested_merge)
        values={}
        for ref in refs:
            current={}
            for v in pages(h,f'repos/{repo}/commits/{ref}/check-runs','check_runs'):
                key=v['name'];stamp=v.get('completed_at') or v.get('started_at') or ''
                if key not in current or stamp>=current[key][0]:
                    current[key]=(stamp,'pending' if v['status']!='completed' else 'passed' if v['conclusion']=='success' else 'failed')
            for v in pages(h,f'repos/{repo}/commits/{ref}/statuses',None):
                key=v['context'];stamp=v.get('updated_at','')
                if key not in current or stamp>=current[key][0]:current[key]=(stamp,'passed' if v['state']=='success' else 'pending' if v['state']=='pending' else 'failed')
            # A check present on the current test-merge revision takes precedence over head.
            values.update(current)
        for key in sorted(required):
            result=values.get(key,('', 'pending'))[1];details.append({'check':key,'status':result})
            if result=='failed':state='failed'
            elif result=='pending' and state!='failed':state='pending'
    return {'status':state,'details':details,'commit':commit,'testedMergeSha':tested_merge}


def optional_checks(h,item,policy):
    """Red checks outside the CI gate (for example an external quality analysis), with their link."""
    base=f'repos/{item["github"]["repository"]}/commits/{item["commit"]}/'
    details=(item.get('ci') or {}).get('details',[])
    required=set(policy.get('requiredChecks',[])) | {v['check'] for v in details if v.get('check')}
    # Until a declared workflow passes, its jobs are already reported through that workflow.
    counted={str(v.get('runId')) for v in details if v.get('workflow') and v.get('status')!='passed'}
    latest={}
    def observe(name,stamp,red,detail,url,identifier):
        if name in latest and stamp<latest[name][0]:return
        text=' '.join(str(detail or '').split())[:200];url=str(url or '')
        latest[name]=(stamp,red,{'name':name[:120],'detail':text or None,'id':identifier,
                                 'url':url if url.startswith('https://') else None})
    for v in pages(h,base+'check-runs','check_runs'):
        run=re.search(r'/actions/runs/(\d+)/',v.get('details_url') or v.get('html_url') or '')
        if run and run[1] in counted:continue
        observe(v['name'],v.get('completed_at') or v.get('started_at') or '',
                v.get('status')=='completed' and v.get('conclusion') in {'failure','timed_out','action_required','startup_failure'},
                (v.get('output') or {}).get('title'),v.get('details_url') or v.get('html_url'),v.get('id'))
    for v in pages(h,base+'statuses',None):
        observe(v['context'],v.get('updated_at') or '',v.get('state') in {'failure','error'},v.get('description'),v.get('target_url'),None)
    return [row for name,(_,red,row) in sorted(latest.items()) if red and name not in required]


def notices(h,item,kind,rows):
    """What each red check says, as untrusted data for the session that tries to fix it."""
    repo=item['github']['repository'];result=[]
    def notes(identifier):
        found=[]
        for v in pages(h,f'repos/{repo}/check-runs/{identifier}/annotations',None)[:30]:
            found.append({'path':str(v.get('path') or '')[:300],'line':v.get('start_line'),'title':str(v.get('title') or '')[:500],'message':str(v.get('message') or '').strip()[:500]})
        return found
    def analysis(name,identifier):
        run=api(h,f'repos/{repo}/check-runs/{identifier}');summary=str((run.get('output') or {}).get('summary') or '')
        # Sonar marks each condition that fails; without that mark the whole summary counts.
        marked=[v for v in summary.splitlines() if 'failed.svg' in v] or summary.splitlines()
        conditions=[text for v in marked if (text:=re.sub(r'!?\[([^\]]*)\]\([^)]*\)',r'\1',v).strip())][:20]
        return {'name':name,'source':(run.get('app') or {}).get('slug'),'conditions':[v[:300] for v in conditions],'notes':notes(identifier)}
    for row in rows:
        name=row.get('name') or row.get('workflow') or row.get('check')
        if row.get('runId'):
            run=api(h,f'repos/{repo}/actions/runs/{row["runId"]}');failed=[]
            if run.get('conclusion')=='failure':
                failed=[v for v in pages(h,f'repos/{repo}/actions/runs/{row["runId"]}/jobs?filter=latest','jobs') if v.get('conclusion')=='failure']
            if not failed:result.append({'name':name,'conditions':[],'notes':[],'unreadable':'no falló por el código, sino al ejecutarse ('+str(run.get('conclusion'))+').'})
            for job in failed[:3]:
                steps=[v['name'] for v in job.get('steps',[]) if v.get('conclusion')=='failure']
                result.append({'name':(name+' / '+job['name'])[:200],'conditions':[v[:200] for v in steps],'notes':notes(job['id']),
                               'log':relevant(h.run(['gh','api','--method','GET',f'repos/{repo}/actions/jobs/{job["id"]}/logs'],timeout=60))})
            continue
        identifier=row.get('id')
        if not identifier and kind=='ci':
            runs=[v for v in pages(h,f'repos/{repo}/commits/{item["commit"]}/check-runs','check_runs') if v['name']==name and v.get('conclusion')=='failure']
            identifier=max(runs,key=lambda v:v['id'])['id'] if runs else None
        result.append(analysis(name,identifier) if identifier else {'name':name,'conditions':[],'notes':[],'unreadable':'no explica qué hay que corregir.'})
    return {'checks':result}


def relevant(log,limit=12000):
    """The lines around each error; the rest of a CI log is installation noise."""
    lines=[re.sub(r'^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ?|\x1b\[[0-9;]*[A-Za-z]','',v)[:400] for v in log.splitlines()]
    chosen=set()
    for i,line in enumerate(lines):
        if re.search(r'##\[error\]|\bERROR\b|\bFAIL(ED|URE)?\b|\berror\b.{0,12}:|\w(Error|Exception)\b|✕|✗|×',line):chosen.update(range(max(0,i-3),min(len(lines),i+9)))
    text='\n'.join(lines[i] for i in sorted(chosen)) or '\n'.join(lines[-80:])
    return text if len(text)<=limit else text[:limit//2]+'\n…\n'+text[-limit//2:]
