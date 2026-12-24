"""Per-job verification receipts. Unknown inputs default to the whole repository."""
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time


# Only while the version is being checked or reviewed may a suite be left for the end.
OWING={'checking','ready_for_qa','qa'}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def validate(h):
    cfg = h.config(); seen = set(); owners = []
    for phase in ('setup', 'checks', 'build'):
        for step in cfg.get(phase, []):
            if 'id' not in step:
                h.require(not any(step.get(v) for v in ('cache','dependsOn','defer')), 'cache/dependsOn/defer requiere id estable.')
                continue
            name = step['id']
            h.require(isinstance(name,str) and re.fullmatch(r'[a-z][a-z0-9_-]*',name) and name not in seen, 'ID de comprobación inválido o repetido.')
            h.require(isinstance(step.get('cache', False), bool), 'cache debe ser booleano.')
            h.require(isinstance(step.get('defer', False), bool), 'defer debe ser booleano.')
            h.require(not step.get('defer') or phase=='checks' and not step.get('outputs') and not dependents(h,name),
                      'defer solo vale en un paso de checks sin outputs y del que no dependa otro: '+name)
            h.require(set(step.get('dependsOn',[])) <= seen, 'dependsOn debe referir a grupos anteriores; no ciclos.')
            scopes=step.get('inputs', [{'repo':step.get('repo')}])
            roots=[str(h.repository_root(None,v.get('repo'))) for v in scopes]
            h.require(len(roots)==len(set(roots)), 'Un repositorio no puede repetirse en inputs.')
            for scope in scopes:
                tree=h.repository_root(None,scope.get('repo'))
                for pattern in scope.get('exclude',[]):h.safe_path(tree,pattern)
                h.require('include' not in scope, 'Se incluye todo salvo exclusiones explícitas para cubrir archivos desconocidos.')
            h.require(step.get('inputs', [1]), 'inputs no puede estar vacío.')
            for path in step.get('outputs',[])+step.get('outputExcludes',[]):h.safe_path(h.repository_root(None,step.get('repo')),path)
            for tool in step.get('tools',[]):
                h.require(isinstance(tool,str) and tool and not tool.startswith('-'), 'Herramienta inválida.')
            if phase=='checks':owners.extend(step.get('reports',[]))
            seen.add(name)
    if any(step.get('cache') or step.get('defer') for step in cfg['checks']):
        h.require(len(owners)==len(set(owners)) and set(owners)==set(cfg['testReports']),
                  'Cada informe debe pertenecer exactamente a un check mediante reports.')


def considered(name, excludes=()):
    """Controller files and documentation are never inputs of a check."""
    if name.startswith(('harness/','.claude/','.harness/','graphify-out/','docs/','specs/')) or name in {'CLAUDE.md','CLAUDE.MD'}:return False
    return not any(fnmatch.fnmatchcase(name,p) for p in excludes)


def files(h, tree, excludes=()):
    tree=Path(tree)
    names=h.run(['git','ls-files','-z','--cached','--others','--exclude-standard'],cwd=tree).split('\0')
    result={}
    for name in sorted(set(names)):
        if not name or not considered(name,excludes):continue
        p=tree/name
        if p.is_symlink():
            # Include target content too when internal; external links cannot be cached.
            h.require(p.resolve().is_relative_to(tree.resolve()), 'Entrada enlazada fuera del repo; no se reutiliza.')
            value=['link',os.readlink(p),h.sha(p) if p.is_file() else None]
        elif p.is_file():value=['file',h.sha(p),p.stat().st_mode & 0o777]
        else:value=['missing']
        result[name]=value
    return result


def inputs(h,s,step):
    scopes=step.get('inputs') or [{'repo':step.get('repo')}]
    return {str(h.repository_root(s,v.get('repo'))): files(h,h.repository_root(s,v.get('repo')),v.get('exclude',[])) for v in scopes}


def tool_versions(h,s,step):
    values={}
    names=step.get('tools') or h.config().get('requiredTools',[])
    for name in dict.fromkeys([step['command'][0],*names]):
        if Path(name).is_absolute():
            path=Path(name)
        elif '/' in name:
            path=h.safe_path(h.repository_root(s,step.get('repo')), str(Path(step.get('cwd','.'))/name))
        else:path=Path(shutil.which(name) or name)
        if not path.is_file():raise h.InfrastructureBlocked('Herramienta ausente: '+name)
        # Version probe once per attempt; executable hash detects replacements.
        cache_key=str(path.resolve())+h.sha(path)
        cache=h._tool_versions
        if cache_key not in cache:
            cache[cache_key]=h.run([str(path.resolve()),'--version'],env=h.clean_env(),timeout=20)
        values[name]=[str(path.resolve()),cache_key,cache[cache_key]]
        if Path(name).name=='docker':
            if 'docker-context' not in cache:cache['docker-context']=h.preflight_module().docker_identity(h)
            values[name].append(cache['docker-context'])
    return values


def evidence(h,s,step,reports):
    result={}
    for name,pattern in reports.items():
        for p in h.adapter_call('matching',s,pattern):result[str(p)]=h.sha(p)
        h.require(h.adapter_call('matching',s,pattern),'Falta informe: '+name)
    for name in step.get('outputs',[]):
        root=h.repository_root(s,step.get('repo'));p=h.safe_path(root,name)
        h.require(p.exists(),'Falta artefacto: '+name)
        result[str(p)]=h.artifact_version(root,[name],step.get('outputExcludes',[]))
    return result


def components(h,s,step):
    dependency={name:s.get('receipts',{}).get(name) for name in step.get('dependsOn',[])}
    h.require(all(dependency.values()), 'Falta resultado de una dependencia.')
    db=None
    if h.has_database() and step.get('usesDatabase',True):
        db={k:s.get(k) for k in ('containerId','dbPort','database','schema','snapshotSha256')}
        db['config']=h.database_config()
    values = {'job':s['id'],'inputs':inputs(h,s,step),'step':step,'dependencies':dependency,
                   'specs':{p:h.runtime_module('spec_status').fingerprint(h,s,p) for p in s.get('specs',[])},
                   'tools':tool_versions(h,s,step),'env':h.config().get('env',{}),'processEnv':h.clean_env(),
                   'db':db,'ports':s.get('ports'),'executor':h.controller_version()}
    return {name: digest(value) for name, value in values.items()}


def key(h,s,step):
    return digest(components(h,s,step))


def dependents(h,name):
    return [v['id'] for phase in ('setup','checks','build') for v in h.config().get(phase,[]) if name in v.get('dependsOn',[])]


def untouched(h,s,step,phase):
    """Commits that already hold every input of a check, or None when it has to run.

    Only a complete declaration qualifies, and any doubt runs it: setup and build make what the
    previews need, and a declared output or a dependent group needs this very run.
    """
    if s.get('forceVerification') or phase!='checks' or not step.get('cache') or step.get('usesDatabase') is not False:return None
    if not step.get('inputs') or step.get('outputs'):return None
    steps={v['id']:v for name in ('setup','checks','build') for v in h.config().get(name,[]) if 'id' in v}
    if dependents(h,step['id']):return None
    pending=[step];scopes=[]
    while pending:
        current=pending.pop();scopes+=current.get('inputs') or [{'repo':current.get('repo')}]
        pending+=[steps[name] for name in current.get('dependsOn',[])]
    module=h.repositories_module();known=module.bases(h,s);changed={};result={}
    try:
        for scope in scopes:
            name=scope.get('repo') or module.primary(h)
            if name not in known:return None
            if name not in changed:changed[name]=[row['path'] for row in module.changes(h,s,name)]
            if any(considered(path,scope.get('exclude',[])) for path in changed[name]):return None
            result[name]=known[name]
    except (h.Blocked,OSError,ValueError,subprocess.TimeoutExpired):return None
    return result


def not_repeated(s):
    """Checks without a run of their own: the base already holds the same inputs. Never a pass."""
    return [{'id':name,'bases':row['bases']} for name,row in s.get('receipts',{}).items() if row.get('status')=='not_repeated']


def deferrable(h,step):
    """Nothing before the approval needs this very run. A live database needs the project to say so."""
    if step.get('defer') is False or step.get('outputs') or dependents(h,step['id']):return False
    return step.get('defer') is True or bool(step.get('cache')) and step.get('usesDatabase') is False


def complete_run(h,s,step):
    """What a complete pass of this job proves; integrating upstream or another definition starts again."""
    return {'definition':digest(step),'bases':h.repositories_module().bases(h,s)}


def postponed(h,s,step,identifier,phase):
    """Correction rounds leave a suite that already passed complete in this job for one last run."""
    if s.get('forceVerification') or phase!='checks' or not step.get('id') or not deferrable(h,step):return False
    run=complete_run(h,s,step)
    # Without a recorded base nobody would notice that another one was integrated.
    return bool(run['bases']) and s.get('completeRuns',{}).get(identifier)==run


def deferred(s):
    """Suites this version still owes: never a pass, and nobody can approve while one is left."""
    return [{'id':name,'repos':row['repos']} for name,row in s.get('receipts',{}).items() if row.get('status')=='deferred']


def cold(h,s,service):
    """The preview compiles its repository from scratch when the check that did it did not run."""
    name=service.get('repo') or h.repositories_module().primary(h)
    return any(name in row['bases'] for row in not_repeated(s)) or any(name in row['repos'] for row in deferred(s))


def reusable(h,step):
    """Live database checks must always execute; Testcontainers-only suites declare usesDatabase:false."""
    return bool(step.get('cache')) and (not h.has_database() or step.get('usesDatabase',True) is False)


def group(h,s,step,identifier,reports,execute,phase=None,final=False):
    eligible=reusable(h,step)
    before=key(h,s,step) if eligible else None
    receipts=s.setdefault('receipts',{})
    old=receipts.get(identifier)
    reason='sin resultado vigente'
    if s.get('forceVerification'):reason='forzado'
    elif not eligible:reason='comprobación no reutilizable'
    elif old and old.get('key')==before:
        try:
            valid=evidence(h,s,step,reports)==old['evidence']
            valid=valid and Path(old['log']).is_relative_to(h.jobdir(s['id'])) and h.sha(old['log'])==old['logSha256']
            valid=valid and old.get('status')=='passed' and archives_valid(h,s,old)
        except (OSError,KeyError,h.Blocked):valid=False
        if valid:
            h.step_event(s,identifier,'reused','entradas y evidencia vigentes',0)
            return old.get('summary',{})
        reason='evidencia ausente o modificada'
    elif old and old.get('status')=='not_repeated':reason='cambiaron sus entradas respecto de la base'
    elif old and old.get('status')=='deferred':reason='pendiente de las rondas de corrección'
    elif old:reason='cambiaron entradas, herramientas o dependencias'
    bases=untouched(h,s,step,phase)
    if bases:
        # An older report would read as evidence of this version.
        for pattern in reports.values():
            for p in h.adapter_call('matching',s,pattern):p.unlink()
        receipts[identifier]={'status':'not_repeated','bases':bases,'definition':digest(step),'attempt':s.get('attempt')}
        h.step_event(s,identifier,'not_repeated','sus entradas son iguales a la base '+', '.join(n+' '+v[:12] for n,v in bases.items()),0)
        return {}
    if not final and postponed(h,s,step,identifier,phase):
        for pattern in reports.values():
            for p in h.adapter_call('matching',s,pattern):p.unlink()
        repos=[v.get('repo') or h.repositories_module().primary(h) for v in step.get('inputs') or [{'repo':step.get('repo')}]]
        receipts[identifier]={'status':'deferred','repos':repos,'definition':digest(step),'attempt':s.get('attempt')}
        h.step_event(s,identifier,'deferred','ya pasó completa en este trabajo; se repite una vez, cuando QA acepte la versión',0)
        return {}
    receipts.pop(identifier,None)
    s.get('completeRuns',{}).pop(identifier,None)
    h.step_event(s,identifier,'running',reason,0)
    started=time.monotonic()
    for pattern in reports.values():
        for p in h.adapter_call('matching',s,pattern):p.unlink()
    try:
        log=execute()
        summary=h.adapter_call('read_reports',s,reports)
        outputs=evidence(h,s,step,reports)
        if eligible:h.require(key(h,s,step)==before,'Cambiaron entradas durante '+identifier)
        # Immutable receipt: no timestamps change when reused, preserving dependent keys.
        receipts[identifier]={'key':before,'status':'passed','evidence':outputs,'summary':summary,
                              'log':str(log),'logSha256':h.sha(log),'attempt':s.get('attempt'),
                              'definition':digest(step),'archives':archive_reports(h,s,identifier,reports)}
        if eligible: receipts[identifier]['components'] = components(h,s,step)
        if phase=='checks' and step.get('id') and deferrable(h,step):s.setdefault('completeRuns',{})[identifier]=complete_run(h,s,step)
        h.step_event(s,identifier,'passed',reason,time.monotonic()-started)
        return summary
    except BaseException as error:
        receipts.pop(identifier,None)
        h.step_event(s,identifier,'failed',reason,time.monotonic()-started)
        if phase=='setup' and isinstance(error,Exception):
            raise h.InfrastructureBlocked('Falló preparación de dependencias: '+identifier) from error
        raise


def archive_reports(h,s,identifier,reports):
    result={}
    for pattern in reports.values():
        for source in h.adapter_call('matching',s,pattern):
            dest=h.attempt_path(s,'evidence')/identifier/(digest(str(source))+'.xml')
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,dest)
            result[str(dest)]=h.sha(dest)
    return result


def archives_valid(h,s,receipt):
    return all(Path(p).resolve().is_relative_to(h.jobdir(s['id']).resolve()) and
               Path(p).is_file() and h.sha(p)==v for p,v in receipt.get('archives',{}).items())


def validate_receipts(h,s):
    """Gate QA/review on the evidence actually produced for every reusable group."""
    for phase in ('setup','checks','build'):
        for step in h.config().get(phase,[]):
            if s.get('receipts',{}).get(step.get('id'),{}).get('status')=='deferred':
                h.require(s['stage'] in OWING,'Falta la pasada completa de '+step['id']+': se ejecuta al registrar un pase de QA, antes de tu aprobación.')
                h.require(s['receipts'][step['id']]['definition']==digest(step),'Resultado invalidado: '+step['id']+' (cambió su definición).')
                continue
            if not reusable(h,step):continue
            old=s.get('receipts',{}).get(step['id'],{})
            if old.get('status')=='not_repeated':
                h.require(old.get('definition')==digest(step) and untouched(h,s,step,phase),
                          'Resultado invalidado: '+step['id']+' (no se repitió y sus entradas ya no son iguales a la base). Revisa la causa antes de recheck/verify.')
                continue
            reports={name:h.config()['testReports'][name] for name in step.get('reports',[])}
            reason = 'evidencia, informe o log ausente/modificado'
            try:
                now = components(h,s,step)
                changed = [k for k in now if now[k] != old.get('components',{}).get(k)]
                if old.get('key') != digest(now): reason = 'cambiaron: ' + ', '.join(changed)
                valid=(old.get('status')=='passed' and old.get('key')==digest(now) and
                       evidence(h,s,step,reports)==old['evidence'] and archives_valid(h,s,old) and
                       Path(old['log']).resolve().is_relative_to(h.jobdir(s['id']).resolve()) and
                       h.sha(old['log'])==old['logSha256'])
            except (OSError,KeyError,h.Blocked):valid=False
            h.require(valid,'Resultado invalidado: '+step['id']+' ('+reason+'). Revisa la causa antes de recheck/verify.')
