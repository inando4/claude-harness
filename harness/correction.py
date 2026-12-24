"""Corrections inside an already published PR, once the user confirms their exact content.

Two origins: edits in the job worktree, which the controller commits and pushes, and commits that
someone already pushed to the PR branch. Neither repeats verify or QA: the PR's CI stays mandatory.
"""
import getpass
import hashlib
import json
from pathlib import Path
import secrets
import sys
import tempfile
import time

WAITING={'awaiting_ci','awaiting_merge'}
# Needed only until the correction reaches its PR; the record keeps what changed, from/to and who confirmed.
TRANSIENT=('previous','writes','overlays')
SCOPE={
    'worktree':'Añade al mismo PR un commit con exactamente este contenido.',
    'pull_request':'Acepta estos commits tal como están en el PR y actualiza el worktree del trabajo.',
    'ci':' No repite verify ni QA y no consume un ciclo: el CI del PR sigue siendo obligatorio y después el cierre espera tu merge y limpia. '
         'No fusiona el PR. La vista previa local sigue mostrando la versión anterior.',
    'full':' Como cambian migraciones, el trabajo vuelve a implementación para repetir verify, QA y tu aprobación, y consume un ciclo.'}


def printable(value,limit=160):
    """Commit messages and paths are written by others: never let them drive the terminal."""
    return ''.join(c if c.isprintable() else '?' for c in value)[:limit]


def consent_file(h,s):return h.jobdir(s['id'])/'correction-consent.json'


def void(h,s):
    s.pop('correctionRequest',None);consent_file(h,s).unlink(missing_ok=True)


def gate(h,s):
    pub=s.get('publication') or {};phase=pub.get('phase')
    h.require(any(v.get('pr') for v in pub.get('repos',{}).values()),'Este trabajo no tiene un PR publicado que corregir.')
    h.require(s['stage'] not in h.DONE and phase not in {'cleaning','completed'},
              'El PR ya se fusionó o el trabajo terminó: lo que falte corregir necesita otro trabajo.')
    h.require(not (s.get('synchronization') or {}).get('transaction'),'Hay una integración de la base sin terminar: continúa con sync '+s['id']+'.')
    h.require(phase!='publishing','La publicación no terminó: retómala con finalize '+s['id']+' antes de corregir.')
    h.require(phase in WAITING and s['stage'] in WAITING|{'blocked'},
              'El trabajo volvió al flujo normal ('+s['stage']+'): corrige ahí y, tras verify, QA y aprobación, se publica en el mismo PR. '
              'Si alguien subió commits al PR abierto mientras tanto, llévalos a otra rama y deja la del PR en '+
              ', '.join(v['publishedCommit'][:12]+(' ('+n+')' if len(pub['repos'])>1 else '') for n,v in pub['repos'].items() if v.get('publishedCommit'))+
              '. Si el PR ya se fusionó, lleva lo pendiente a otro trabajo y cierra este con cancel.')
    h.finalization_module().authorized(h,s)


def head_of(h,item):return h.publication_module().out(h,item['worktree'],'rev-parse','HEAD')


def on_branch(h,item):
    h.require(h.publication_module().out(h,item['worktree'],'symbolic-ref','--short','HEAD')==item['branch'],'Cambió la rama del worktree.')


def observe(h,s,name):
    """Live state of a published PR and the commit it holds now."""
    mod=h.publication_module();item=s['publication']['repos'][name];policy=s['publication']['policy']['repositories'][name]
    for flags in ((),('--push',)):
        h.require(mod.out(h,item['worktree'],'remote','get-url','--all',*flags,policy['remote'])==item['github']['remoteUrl'],'Cambió el remoto de publicación.')
    state,head=h.github_module().position(h,item,policy)
    h.require(state!='open' or mod.remote_head(h,item,policy)==head,'GitHub todavía no muestra en el PR el último commit de su rama: repite en unos segundos.')
    h.require(state=='open' or head==item['commit'],
              'El PR de '+name+' se fusionó con commits que este trabajo no publicó ('+head[:12]+', esperado '+item['commit'][:12]+'): ya no se pueden incorporar. '
              'Se conserva todo; revisa si queda algo pendiente y cierra el trabajo con cancel.')
    return state,head


def incoming(h,s,name,head):
    """Bring the PR commits into the local repository without moving any branch."""
    mod=h.publication_module();item=s['publication']['repos'][name];policy=s['publication']['policy']['repositories'][name]
    ref=h.runtime_module('synchronization').ref(s['id'],name+'-pr');tree=item['worktree']
    mod.git(h,tree,'fetch','--no-tags','--no-write-fetch-head',policy['remote'],'+refs/heads/'+item['branch']+':'+ref)
    try:h.require(mod.out(h,tree,'rev-parse',ref+'^{commit}')==head,'La rama del PR cambió durante la revisión: repite review-correction.')
    finally:mod.git(h,tree,'update-ref','-d',ref)
    h.require(mod.git(h,tree,'merge-base','--is-ancestor',item['commit'],head,check=False).returncode==0,
              'La rama del PR de '+name+' se reescribió y ya no contiene el commit publicado '+item['commit'][:12]+': no se acepta. '
              'Vuelve a dejar ese commit en la rama y añade los cambios encima.')


def changes(h,tree,before,after):
    mod=h.publication_module();scope=('--no-renames','-z',before,after);counts={}
    for row in mod.git(h,tree,'diff','--numstat',*scope).stdout.decode().split('\0')[:-1]:
        added,deleted,path=row.split('\t',2);counts[path]=f' (+{added} -{deleted})' if added!='-' else ' (binario)'
    status=mod.git(h,tree,'diff','--name-status',*scope).stdout.decode().split('\0')[:-1]
    return {path:(kind,counts.get(path,'')) for kind,path in zip(status[::2],status[1::2])}


def migrations_changed(h,s,rows):
    """Ask the project adapter, showing it only the changed files before and after."""
    sync=h.runtime_module('synchronization');versions=[]
    with tempfile.TemporaryDirectory(prefix='harness-correction-') as directory:
        for side in ('from','tree'):
            roots={}
            for name in h.repository_roots(s):
                root=Path(directory)/side/name;root.mkdir(parents=True);roots[name]=str(root)
                for path in rows.get(name,{}).get('paths',()):
                    content,_=sync.blob(h,Path(s['publication']['repos'][name]['worktree']),rows[name][side],path)
                    if content is None:continue
                    target=root/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(content)
            candidate=dict(s,worktree=roots[h.config().get('primaryRepository','main')])
            if s.get('worktrees'):candidate['worktrees']=roots
            versions.append(h.migrations_version(candidate))
    return versions[0]!=versions[1]


def plan(h,s):
    """Exactly what a confirmation would deliver now. Changes no branch, worktree or state."""
    mod=h.publication_module();sync=h.runtime_module('synchronization');pub=s['publication'];states={};edited={};heads={};rows={}
    for name,item in pub['repos'].items():
        states[name],head=observe(h,s,name) if item['changed'] else (None,item['commit'])
        edits=mod.drift(h,item)
        if head!=item['commit']:
            incoming(h,s,name,head);heads[name]=head
            # Pushing from this same worktree leaves the PR content on disk: that is not a second origin.
            target=dict(item,tree=mod.out(h,item['worktree'],'rev-parse',head+'^{tree}'))
            edits=[p for p in edits if not mod.as_frozen(h,Path(item['worktree']),target,p)]
        if edits:edited[name]=edits
        on_branch(h,item)
        h.require(head_of(h,item) in {item['commit'],head},'Hay commits locales sin subir en '+item['worktree']+'. Deshazlos sin perder su contenido con git -C '+
                  item['worktree']+' reset --soft '+item['commit']+' y repite review-correction.')
    detail='; '.join(pub['repos'][n]['worktree']+': '+', '.join(v[:5]) for n,v in edited.items())
    h.require(edited or heads,'No hay nada que corregir: ni cambios en el worktree ni commits nuevos en el PR.')
    h.require(not (edited and heads),'Hay commits nuevos en el PR ('+', '.join(n+' '+v[:12] for n,v in heads.items())+') y además cambios sin subir en '+detail+
              '. Se acepta un origen por vez: guarda esos cambios fuera del worktree, deja los archivos como se publicaron, acepta los commits del PR y vuelve a aplicarlos después.')
    origin='worktree' if edited else 'pull_request'
    if edited and 'merged' not in states.values():sync.guard(h,s)
    for name in edited or heads:
        item=pub['repos'][name];tree=Path(item['worktree']);disposable=pub['policy']['repositories'][name].get('disposablePaths',[])
        row={'pr':item.get('pr'),'from':item['commit']}
        if edited:
            h.require(states[name],'El repositorio '+name+' no tiene PR en esta entrega: registra ese cambio con feedback.')
            h.require(states[name]=='open','El PR de '+name+' ya se fusionó: ese cambio necesita otro trabajo. Guárdalo aparte y deja los archivos como se publicaron para que finalize pueda limpiar.')
            h.finalization_module().ignored_ready(h,s,name)
            row['to']=row['tree']=mod.out(h,tree,'write-tree',env=mod.build_index(h,s,name,freeze=False))
        else:
            row.update(to=heads[name],tree=mod.out(h,tree,'rev-parse',heads[name]+'^{tree}'))
            try:mod.assert_history(h,tree,row['from'],disposable,row['to'])
            except h.Blocked as error:
                raise h.Blocked(str(error)+' Quita esos commits de la rama del PR sin tocar '+row['from'][:12]+' y repite review-correction.')
            row['commits']=[printable(v) for v in mod.out(h,tree,'log','--first-parent','--format=%h %an: %s',row['from']+'..'+row['to']).splitlines()]
        h.require(row['tree']!=mod.out(h,tree,'rev-parse',item['base']+'^{tree}'),'La corrección deja el PR de '+name+' sin cambios respecto de su base: ciérralo o usa feedback.')
        row['paths']=changes(h,tree,row['from'],row['to'])
        # An empty commit pushed to run the CI again still has to be adopted: the PR already holds it.
        h.require(row['paths'] or heads,'La corrección de '+name+' no cambia el contenido publicado.')
        lost=[p for p,(kind,_) in row['paths'].items() if kind=='D' and str(tree)==str(s['worktree']) and p in h.spec_paths(s)]
        h.require(not lost,'La corrección elimina la spec del trabajo ('+', '.join(lost)+'), que el cierre necesita: restáurala '+('en el worktree.' if edited else 'con otro commit en el PR.'))
        if heads:
            for path,(kind,_) in row['paths'].items():
                h.require(kind=='D' or not mod.PRIVATE_KEY.search(sync.blob(h,tree,row['to'],path)[0]),'Clave privada en un commit del PR: '+path)
            row['writes'],row['overlays']=sync.planned_writes(h,item,row['from'],row['to'])
        rows[name]=row
    full=migrations_changed(h,s,rows)
    if full and 'merged' in states.values() and sync.enabled(s):
        raise h.Blocked('La corrección cambia migraciones y exige repetir QA, pero otro PR de este trabajo ya se fusionó y la entrega no se puede rehacer: necesita otro trabajo. '+
                        ('Guárdala aparte y deja los archivos como se publicaron.' if edited else
                         'Lleva esos commits a otra rama y deja la del PR en '+', '.join(r['from'][:12]+' ('+n+')' for n,r in rows.items())+'.'))
    h.require(not (full and edited),'La corrección cambia migraciones y este camino no repite QA. Regístrala con feedback: conserva el worktree y se publica en el mismo PR.')
    digest=hashlib.sha256(json.dumps([origin,{n:[r['from'],r['to']] for n,r in rows.items()}],sort_keys=True).encode()).hexdigest()
    for name,row in rows.items():
        path=h.safe_path(h.jobdir(s['id']),'artifacts/corrections/'+digest[:12]+'/'+name+'.diff');path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        path.write_bytes(mod.git(h,pub['repos'][name]['worktree'],'diff','--no-renames','--no-color','--no-ext-diff','--no-textconv',row['from'],row['to']).stdout)
        path.chmod(0o600);row['diff']=str(path);row['files']=[kind+' '+printable(p)+count for p,(kind,count) in row['paths'].items()]
    return {'origin':origin,'review':'full' if full else 'ci','digest':digest,'repos':rows}


def view(s,value):
    rows={}
    for name,row in value['repos'].items():
        rows[name]={'pr':row['pr']['url'],'from':row['from'],'fileCount':len(row['files']),'files':row['files'][:40],'diff':row['diff']}
        if row.get('commits'):rows[name].update(to=row['to'],commitCount=len(row['commits']),commits=row['commits'][:20])
    return {'job':s['id'],'origin':value['origin'],'repositories':rows,'scope':SCOPE[value['origin']]+SCOPE[value['review']]}


def prepare(h,s):
    """Content to confirm now. An interrupted worktree correction is taken back first, keeping its edits."""
    record=h.pending_correction(s)
    h.runtime_module('auto_fix').recover(h,s)
    if record:
        h.finalization_module().authorized(h,s)
        h.require(record['origin']=='worktree','Estos commits del PR ya se confirmaron y falta terminar de incorporarlos: ejecuta finalize '+s['id']+'.')
        withdraw(h,s,record)
        s['publication']['phase']='awaiting_ci'
        s.update(stage='blocked',blockedPhase='awaiting_ci',finalizationError='La corrección '+record['id']+(' ya estaba en su PR; retoma con finalize '+s['id']+'.' if record['status']=='published'
                 else ' se retiró para revisarla de nuevo; sus cambios siguen en el worktree.'))
        h.save(s,'correction_withdrawn')
    gate(h,s)
    return plan(h,s)


def review(h,s,sid=None):
    chat=s.get('conversation')
    if chat:h.require(sid==chat['sessionId'],h.runtime_module('conversation').mismatch(s) if sid else 'Indica --session-id de la conversación del trabajo, o confirma en una terminal con approve-correction '+s['id']+'.')
    value=prepare(h,s);shown=view(s,value)
    if not chat:return dict(shown,confirm='El usuario ejecuta en una terminal: python3 harness/harness.py approve-correction '+s['id'])
    if (s.get('correctionRequest') or {}).get('digest')!=value['digest']:
        void(h,s);s['correctionRequest']={'digest':value['digest'],'token':secrets.token_hex(4),'at':time.time()}
        h.save(s,'correction_review_requested')
    token=s['correctionRequest']['token'];h.runtime_module('consent').shown(h,sid,'correction',s['id'],token)
    return dict(shown,reply='sí',code='CORREGIR '+token)


def accept(h,s):
    """Deliver only what the user confirmed in this conversation, recomputed now."""
    request=s.get('correctionRequest') or {};path=consent_file(h,s)
    consent=json.loads(path.read_text()) if path.is_file() else {}
    h.require(s.get('conversation') and request.get('token') and consent.get('source')=='UserPromptSubmit' and
              consent.get('sessionId')==s['conversation']['sessionId'] and consent.get('token')==request['token'] and
              consent.get('digest')==request['digest'] and consent.get('at',0)>=request['at'],
              'Falta confirmación explícita del usuario en esta conversación para la corrección mostrada.')
    h.runtime_module('consent').verify(h,consent['sessionId'],consent.get('proof'),'CORREGIR '+request['token'],[request['digest'][:12]])
    value=prepare(h,s)
    if value['digest']!=request['digest']:
        void(h,s);h.save(s,'correction_confirmation_expired')
        raise h.Blocked('El contenido cambió después de mostrarlo: la confirmación ya no vale. Repite review-correction y muestra el nuevo contenido.')
    deliver(h,s,value,{'source':consent['source'],'sessionId':consent['sessionId'],'at':consent['at']})


def approve(h,s):
    h.require(sys.stdin.isatty(),'La corrección se confirma por el usuario en una terminal interactiva.')
    value=prepare(h,s);shown=view(s,value)
    for name,row in shown['repositories'].items():
        print(name+': '+row['pr'])
        for line in row.get('commits',[])+row['files']:print('  '+line)
        if row['fileCount']>len(row['files']):print(f'  … {row["fileCount"]} archivos en total')
        print('  Diff completo: '+row['diff'])
    print(shown['scope'])
    h.human_confirmation(s,'CORREGIR')
    h.require(plan(h,s)['digest']==value['digest'],'El contenido cambió mientras confirmabas: repite approve-correction.')
    deliver(h,s,value,{'source':'terminal','at':time.time()})


def deliver(h,s,value,confirmed):
    mod=h.publication_module();pub=s['publication'];history=s.setdefault('corrections',[])
    record={'id':f'C-{len(history)+1}','origin':value['origin'],'review':value['review'],'status':'publishing',
            'confirmed':{'user':getpass.getuser(),**confirmed},'repos':{}}
    for name,row in value['repos'].items():
        item=pub['repos'][name]
        part={'pr':row['pr']['number'],'from':row['from'],'to':None,'files':row['files'][:200],'fileCount':len(row['files'])}
        if value['origin']=='worktree':
            part['previous']={k:item.get(k) for k in ('tree','inventory','headBefore')}
            item.update(tree=row['tree'],headBefore=row['from'],inventory=mod.inventory(h,Path(item['worktree'])))
            for key in ('commit','pushed','ci','prState','optionalChecks'):item.pop(key,None)
        else:part.update(to=row['to'],commits=row['commits'][:50],writes=row['writes'],overlays=row['overlays'])
        record['repos'][name]=part
    history.append(record);s.pop('correctionRequest',None)
    pub['phase']='publishing';s['stage']='publishing'
    for key in ('blockedPhase','finalizationError'):s.pop(key,None)
    h.save(s,'correction_confirmed');void(h,s)
    try:mod.publish(h,s)
    except Exception as error:
        s['stage']='blocked'
        if s.get('blockedPhase')!='upstream':s['blockedPhase']=pub['phase']
        s['finalizationError']=str(error);h.save(s,'publication_blocked');raise


def accepts(h,s,name):
    """Whether the PR still takes this correction. False when an interrupted run already delivered it."""
    item=s['publication']['repos'][name];policy=s['publication']['policy']['repositories'][name]
    before=h.pending_correction(s)['repos'][name]['from'];head=head_of(h,item)
    state,current=h.github_module().position(h,item,policy)
    if head!=before and current==head:return False
    h.require(state=='open','El PR de '+name+' se fusionó antes de recibir la corrección. Repite review-correction: la retira y conserva tus cambios.')
    return True


def resume(h,s):
    """Continue a confirmed correction. False when nothing is left to push: its commits were already in the PR."""
    record=h.pending_correction(s);pub=s['publication']
    if record['origin']=='worktree':
        # Before comparing bases: merging this PR is also what moves them.
        for name in record['repos']:
            item=pub['repos'][name]
            if item.get('pushed') or accepts(h,s,name):continue
            head=head_of(h,item);item.update(commit=head,publishedCommit=head,pushed=True)
            h.save(s,'publication_pushed_'+name)
        return True
    adopt(h,s,record);settle(h,s)
    if record['review']=='full':
        try:h.feedback(s,'Se incorporaron commits del PR que cambian migraciones ('+record['id']+'): revísalos y repite la verificación completa.')
        except h.Blocked as error:
            # Another PR merged after the review: there is no full lane left, and these commits are already in the PR.
            pub['phase']='awaiting_ci';h.save(s,'correction_published')
            raise h.Blocked(str(error)+' Los commits confirmados siguen en el PR y sus migraciones no pasaron QA en este trabajo: revísalos antes de fusionar.')
        return False
    pub['phase']='awaiting_ci';s['stage']='awaiting_ci'
    for key in ('blockedPhase','finalizationError'):s.pop(key,None)
    h.save(s,'correction_published')
    return False


def adopt(h,s,record):
    """Move each worktree to the confirmed PR commit. Idempotent after any interruption."""
    mod=h.publication_module();sync=h.runtime_module('synchronization')
    for name,part in record['repos'].items():
        if 'writes' not in part:continue
        item=s['publication']['repos'][name];tree=Path(item['worktree']);head=head_of(h,item);on_branch(h,item)
        h.require(head in {part['from'],part['to']},'Cambió HEAD en '+str(tree)+' mientras se incorporaban los commits del PR.')
        for path,write in part['writes'].items():
            current=sync.disk(h.safe_path(tree,path))
            if current in (write['before'],write['after']):continue
            # Restoring with Git may drop a local overlay or permissions: that is still the published content.
            h.require(any(mod.as_frozen(h,tree,dict(item,tree=part[side]),path) for side in ('from','to')),
                      'Se editó '+printable(path)+' en '+str(tree)+' antes de terminar de incorporar los commits confirmados. Guarda ese cambio aparte, '
                      'deja el archivo como se publicó (con git checkout HEAD, o bórralo si es nuevo) y ejecuta finalize '+s['id']+'.')
            write['before']=current
        sync.write_files(h,s,item,part['writes'])
        mod.git(h,tree,'update-ref','refs/heads/'+item['branch'],part['to'],head);mod.git(h,tree,'read-tree',part['to'])
        item['overlays'].update(part['overlays'])
        # Files that these commits stopped ignoring were not delivered: leave them out, so the closure reports them instead of deleting them.
        delivered=set(mod.git(h,tree,'ls-tree','-r','-z','--name-only',part['to']).stdout.decode().split('\0'))
        item.update(commit=part['to'],publishedCommit=part['to'],pushed=True,headBefore=part['from'],tree=mod.out(h,tree,'rev-parse',part['to']+'^{tree}'),
                    inventory={p:v for p,v in mod.inventory(h,tree).items() if p in delivered})
        for key in ('ci','prState','optionalChecks'):item.pop(key,None)
        for key in TRANSIENT:part.pop(key,None)
        h.save(s,'correction_adopted_'+name)


def settle(h,s):
    """The caller saves this together with the next phase."""
    record=h.pending_correction(s)
    for name,part in record['repos'].items():
        part['to']=s['publication']['repos'][name]['commit']
        for key in TRANSIENT:part.pop(key,None)
    record.update(status='published',publishedAt=time.time())
    # A later documentation-only integration compares against the corrected product.
    s['productBaseline']=h.job_fingerprint(s,True);s['docsBaseline']=h.job_inventory(s)


def withdraw(h,s,record):
    """Return to what each PR holds, keeping the edits on disk. Commits that did reach a PR stay delivered."""
    mod=h.publication_module();pub=s['publication'];delivered=False
    for name,part in record['repos'].items():
        item=pub['repos'][name];tree=item['worktree'];policy=pub['policy']['repositories'][name];before=part['from'];head=head_of(h,item)
        if head!=before and (item.get('publishedCommit')==head or reached(h,item,policy,head)):
            item.update(commit=head,publishedCommit=head,pushed=True);part['to']=head;delivered=True
        else:
            if head!=before and mod.out(h,tree,'rev-parse',head+'^')==before:
                mod.git(h,tree,'update-ref','refs/heads/'+item['branch'],before,head);mod.git(h,tree,'read-tree',before)
            item.update(part.get('previous',{}),commit=before,publishedCommit=before,pushed=True);part.update(to=None,withdrawn=True)
        for key in TRANSIENT:part.pop(key,None)
    record['status']='published' if delivered else 'withdrawn'


def reached(h,item,policy,head):
    if h.publication_module().remote_head(h,item,policy)==head:return True
    # The branch may be gone because the PR was merged right after the push.
    try:return h.github_module().position(h,item,policy)==('merged',head)
    except h.Blocked:return False


def release(h,s):
    """The full lane takes over: void an unused confirmation and leave nothing half delivered."""
    record=h.pending_correction(s)
    if record:
        record['review']='full'
        if record['origin']=='worktree':withdraw(h,s,record)
        else:adopt(h,s,record);record['status']='published'
    void(h,s)
