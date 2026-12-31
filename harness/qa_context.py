"""Small, per-review handoffs. Changed paths guide QA; they never certify reuse.

The only evidence that survives a correction is a criterion whose own files did not change, and
only while the controller can account for every change since the review that passed it.
"""
import json
import re

REVIEWED='qa-reviewed.json'
# A change here can reach any screen, whatever the criteria declare.
EVERYWHERE=('acceso, sesión, permisos o seguridad','dependencias','configuración, compilación o despliegue')


def capture(h, s):
    path = h.jobdir(s['id'])/'qa-baseline.json'
    previous = json.loads(path.read_text()) if path.exists() else {}
    current = {name:h.verification_module().files(h, tree)
               for name,tree in h.repository_roots(s).items()}
    changes = {}
    for name in set(current) | set(previous.get('files', {})):
        before, after = previous.get('files', {}).get(name, {}), current.get(name, {})
        changes[name] = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    objects=snapshots(h,s,current)
    delta=write_delta(h,s,previous.get('objects',{}),objects,s['qaVersion'])
    runtime = {k:s.get(k) for k in ('containerId','snapshotSha256','migrationAfter','ports')}
    runtime['artifacts'] = {name:row.get('artifactsVersion') for name,row in s.get('previews', {}).items()}
    context = {'cycle':s['cycles'], 'version':s['qaVersion'], 'previousVersion':previous.get('version'),
               'mode':'delta' if previous else 'initial', 'changedFiles':changes,
               'testDelta':delta, 'checkpoint':checkpoint_brief(h,s),
               'scopeDecisions':s.get('scopeDecisions',[]),
               'runtimeChanged':not previous or previous.get('runtime') != runtime,
               'liveEvidenceRequired':True, 'reviewPlan':plan(h, s, current),
               'note':'Las rutas orientan el alcance; no validan datos vivos ni autorizan reutilizar evidencias.'}
    artifact = h.jobdir(s['id'])/'artifacts'/('qa-context-'+s['qaVersion']+'.json')
    h.atomic(artifact, context)
    h.atomic(path, {'version':s['qaVersion'], 'files':current, 'objects':objects, 'runtime':runtime})
    s['qaContext'] = {k:v for k,v in context.items() if k != 'changedFiles'}
    s['qaContext']['changedFileCount'] = sum(map(len, changes.values()))
    s['qaContext']['path'] = str(artifact)
    s['qaContext']['changedFiles'] = {name:paths[:30] for name,paths in changes.items()}


def surroundings(h, s):
    """What every criterion depends on, apart from the files that implement it."""
    status=h.runtime_module('spec_status')
    return h.verification_module().digest({'bases':h.repositories_module().bases(h,s), 'specs':{p:status.fingerprint(h,s,p) for p in s.get('specs',[])},
            'decisions':[v.get('text') for v in s.get('scopeDecisions',[])], 'controller':h.controller_version(),
            **{k:s.get(k) for k in ('migrationAfter','containerId','snapshotSha256','testAccount')}})


def named(files):
    """Paths as people read them: the repository first, unless there is only the main one."""
    from pathlib import Path
    return {path if name=='main' else str(Path(name)/path):(name,path,entry) for name,rows in files.items() for path,entry in rows.items()}


def product(h, rows):
    """Tests prove and documents explain; neither changes what the user sees."""
    lane=h.runtime_module('lane')
    try:rules=lane.rules(h)
    except (h.Blocked,KeyError,TypeError,ValueError):rules=None
    def test(name,path):
        row={'repo':name,'path':path}
        return lane.tested(rules,row,lane.located(rules,row)[1]) if rules else lane.test_file(path)
    return sorted(shown for shown,(name,path,_) in rows.items() if not h.documentation_path(path) and not test(name,path))


def forget(h, s):
    (h.jobdir(s['id'])/REVIEWED).unlink(missing_ok=True)


def record(h, s, report, bounded):
    """What this review passed and the files that it says implement each criterion."""
    target=h.jobdir(s['id'])/REVIEWED;baseline=h.jobdir(s['id'])/'qa-baseline.json'
    if report.get('status') not in {'pass','fail'}:return
    known=json.loads(baseline.read_text()) if baseline.exists() else {}
    if bounded or known.get('version')!=s['qaVersion']:return forget(h,s)
    broken=[re.findall(r'AC-[0-9]+',json.dumps(row.get('criteria'))) if isinstance(row,dict) else [] for row in report['findings']]
    # A finding without a criterion could belong to any of them.
    if not all(broken):return forget(h,s)
    broken={v for row in broken for v in row};files=set(product(h,named(known['files'])))
    criteria={row['id']:{'evidence':row['evidence'],'covers':row['covers'],'from':row.get('keptFrom') or s['qaVersion']}
              for row in listed(report) if row.get('status')=='pass' and row.get('evidence') and set(row.get('covers') or []) & files and row.get('id') not in broken}
    # A rejected criterion also says which files are its own: correcting them does not reach the others.
    claimed=sorted({v for row in listed(report) for v in row.get('covers') or []})
    h.atomic(target,{'version':s['qaVersion'],'files':known['files'],'surroundings':surroundings(h,s),'criteria':criteria,'claimed':claimed})


def listed(report):
    rows=report.get('criteria')
    return [v for v in rows if isinstance(v,dict) and isinstance(v.get('id'),str)] if isinstance(rows,list) else []


def plan(h, s, current):
    """Which criteria this review has to check again. Any doubt means all of them."""
    lane=h.runtime_module('lane');ids=h.criteria_ids(s);path=h.jobdir(s['id'])/REVIEWED
    if lane.fast(s) or not ids or not path.exists():return None
    last=json.loads(path.read_text());before,after=named(last['files']),named(current)
    differ={v:after.get(v) or before[v] for v in set(before)|set(after) if (before.get(v) or (None,)*3)[2]!=(after.get(v) or (None,)*3)[2]}
    changed=product(h,differ);claimed=set(last['claimed']);reasons=[]
    if any(len(named(v))!=sum(map(len,v.values())) for v in (last['files'],current)):reasons.append('Hay rutas iguales en dos repositorios.')
    if last['surroundings']!=surroundings(h,s):reasons.append('Cambió la base, la spec, una decisión de alcance, las migraciones, el clon o el harness.')
    bases=h.repositories_module().bases(h,s);roots=h.repository_roots(s)
    def everywhere(name,path):
        return lane.migration(path) or set(lane.sensitive(path)) & set(EVERYWHERE) or lane.content(h,roots[name],bases[name],{'path':path}).get('access')
    wide=[v for v in changed if everywhere(*differ[v][:2])]
    unknown=[v for v in changed if v not in claimed]
    for text,rows in (('Cambiaron archivos que pueden afectar a todo: ',wide),('Cambiaron archivos que ningún criterio declaró: ',unknown)):
        if rows:reasons.append(text+', '.join(rows[:5])+(f' y {len(rows)-5} más' if len(rows)>5 else '')+'.')
    kept=[v for v in ids if not reasons and v in last['criteria'] and not set(last['criteria'][v]['covers']) & set(differ)]
    return {'since':last['version'],'changedProductFiles':changed[:30],'review':[v for v in ids if v not in kept],
            'keep':[{'id':v,'from':last['criteria'][v]['from']} for v in kept],'reasons':reasons}


def kept(h, s):
    """The exact rows that this review may repeat from an earlier one."""
    rows=((s.get('qaContext') or {}).get('reviewPlan') or {}).get('keep') or [];path=h.jobdir(s['id'])/REVIEWED
    if not rows or not path.exists():return {}
    last=json.loads(path.read_text())['criteria']
    return {v['id']:{'id':v['id'],'status':'pass','evidence':last[v['id']]['evidence'],'covers':last[v['id']]['covers'],'keptFrom':v['from']} for v in rows if v['id'] in last}


def prefill(h, s, report):
    if h.runtime_module('lane').fast(s):return
    rows=kept(h,s)
    report['criteria']=[rows.get(v['id']) or dict(v,covers=[]) for v in report['criteria']]


def report_errors(h, s, report):
    """The full lane may keep a criterion, but only the ones the controller offered and as they were."""
    errors=[];rows=listed(report);allowed=kept(h,s);path=h.jobdir(s['id'])/'qa-baseline.json'
    known=named(json.loads(path.read_text()).get('files',{})) if path.exists() else {}
    for row in rows:
        if 'keptFrom' in row and {k:row.get(k) for k in ('id','status','evidence','covers','keptFrom')}!=allowed.get(row['id']):
            errors.append(row['id']+' no se puede conservar así: compruébalo en esta versión y quita keptFrom.');continue
        covers=row.get('covers',[])
        if not isinstance(covers,list) or not all(isinstance(v,str) for v in covers):errors.append('covers de '+row['id']+' debe ser una lista de archivos.')
        elif 'keptFrom' not in row and known and set(covers)-set(known):
            errors.append('covers de '+row['id']+' nombra archivos que no existen: '+', '.join(sorted(set(covers)-set(known))[:3])+'. Usa rutas exactas'+(', con el repositorio delante' if any(v[0]!='main' for v in known.values()) else '')+'.')
    if report.get('status')=='pass' and (s.get('qaContext') or {}).get('reviewPlan'):
        missing=[v for v in h.criteria_ids(s) if v not in {row['id'] for row in rows}]
        if missing:errors.append('Faltan criterios en el reporte: '+', '.join(missing)+'.')
    return errors


def repeat_errors(s, report):
    """From the second rejection on, each finding says whether an earlier one had the same cause."""
    known={v['id'] for v in s.get('earlierFindings',[])};errors=[]
    if not known or not isinstance(report.get('findings'),list):return errors
    for row in report['findings']:
        name=row.get('id') if isinstance(row,dict) else None
        if not isinstance(name,str) or not name:errors.append('Cada hallazgo necesita un id.');continue
        same=row.get('repeats')
        if not isinstance(same,list) or not all(isinstance(v,str) for v in same):
            errors.append(name+' debe declarar repeats: los id de hallazgos anteriores con la misma causa, o [] si es nueva.')
        elif set(same)-known:errors.append('repeats de '+name+' nombra hallazgos que no existen: '+', '.join(sorted(set(same)-known))+'.')
        elif name in known and name not in same:errors.append(name+' ya se usó en una revisión anterior: decláralo en repeats si es la misma causa o usa otro id.')
    return errors


def remember(s, report):
    """The same cause twice means that the approach fails, not the last correction."""
    found=[v for v in report['findings'] if isinstance(v,dict) and isinstance(v.get('id'),str) and v['id']]
    again=[{k:v[k] for k in ('id','title','criteria','repeats') if k in v} for v in found if v.get('repeats')]
    if again:s['repeatedCause']=again
    known=s.setdefault('earlierFindings',[]);ids={v['id'] for v in known}
    known.extend({k:v[k] for k in ('id','title','criteria') if k in v} for v in found if v['id'] not in ids)


def settled(h, s):
    h.require(not s.get('repeatedCause'),'QA encontró otra vez la misma causa ('+', '.join(v['id'] for v in s.get('repeatedCause') or [])+
              '): no sigas corrigiendo igual. Propón al usuario otro enfoque o un límite con decision '+s['id']+' y espera su respuesta.')


def test_source(path):
    from pathlib import Path
    p=Path(path)
    return (p.suffix in {'.ts','.tsx','.js','.jsx','.py','.java','.kt','.json'} and
            (any(v.lower() in {'tests','test','e2e','__tests__','pruebas'} for v in p.parts) or
             '.test.' in p.name or '.spec.' in p.name or p.name.startswith('test_') or p.stem.endswith(('Test','Tests','IT'))))


def snapshots(h, s, current):
    """Private content-addressed test snapshots, including untracked files."""
    result={};root=h.jobdir(s['id'])/'qa-test-objects';root.mkdir(exist_ok=True,mode=0o700)
    for name,files in current.items():
        result[name]={};tree=h.repository_root(s,name)
        for relative,entry in files.items():
            p=tree/relative
            if not test_source(relative) or entry[0]!='file' or p.is_symlink() or p.stat().st_size>262144:continue
            raw=p.read_bytes()
            try:raw.decode('utf-8')
            except UnicodeDecodeError:continue
            import hashlib
            sha=hashlib.sha256(raw).hexdigest()
            h.require(sha==entry[1],'Cambió test durante checkpoint de QA: '+relative)
            obj=root/sha
            if not obj.exists():obj.write_bytes(raw);obj.chmod(0o600)
            result[name][relative]=sha
    return result


def write_delta(h,s,before,after,label):
    import difflib
    root=h.jobdir(s['id'])/'qa-test-objects';parts=[]
    for repo in sorted(set(before)|set(after)):
        for path in sorted(set(before.get(repo,{}))|set(after.get(repo,{}))):
            a=before.get(repo,{}).get(path);b=after.get(repo,{}).get(path)
            if a==b:continue
            old=(root/a).read_text() if a else '';new=(root/b).read_text() if b else ''
            parts.extend(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile=repo+'/'+path,tofile=repo+'/'+path))
    target=h.jobdir(s['id'])/'artifacts'/('qa-test-delta-'+label+'.patch')
    target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    target.write_text(''.join(parts));target.chmod(0o600)
    return str(target)


def checkpoint(h,s,report):
    from pathlib import Path
    h.require(s['stage']=='qa','Checkpoint solo durante QA.')
    path=Path(report).resolve();artifacts=(h.jobdir(s['id'])/'artifacts').resolve()
    h.require(path.is_relative_to(artifacts) and path.is_file(),'Reporte de avance fuera de artifacts.')
    value=json.loads(path.read_text())
    h.require(value.get('version')==s['qaVersion'],'Reporte de otra versión.')
    current={n:h.verification_module().files(h,t) for n,t in h.repository_roots(s).items()}
    objects=snapshots(h,s,current)
    target=artifacts/('qa-progress-'+s['qaVersion']+'.json');h.atomic(target,value)
    receipt={'version':s['qaVersion'],'report':str(target),'objects':objects,'note':'Avance parcial: no acredita pase ni vigencia del clon.'}
    h.atomic(h.jobdir(s['id'])/'qa-checkpoint.json',receipt)
    return checkpoint_brief(h,s)


def checkpoint_brief(h,s):
    path=h.jobdir(s['id'])/'qa-checkpoint.json'
    if not path.exists():return None
    value=json.loads(path.read_text())
    return {k:value.get(k) for k in ('version','report','note')}
