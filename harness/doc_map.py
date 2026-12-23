"""Which documents describe what a job changed, from the map the user confirmed in setup.

The controller reads the real diff and gives the exact list; an agent only writes. The map is a
guide, not a gate: a stated reason always settles a document, so a wrong rule cannot trap a
delivery. A rule without paths describes something no diff shows (a pending task was solved): it is
handed over to be judged and never demanded. Without a map nothing here acts.
"""
from collections import Counter
import hashlib
from pathlib import Path,PurePosixPath
import re
import subprocess
import time

SHOWN=12
HISTORY=200
# A commit that touches everything says nothing about which document goes with which file.
HUGE=300
# Folders of tests, outside the sources: inside them, a screen called tests is product.
TESTS=set('test tests __tests__ __snapshots__ __mocks__ e2e cypress playwright'.split())
QUIET=re.compile(r'''(package-lock|npm-shrinkwrap)\.json|pnpm-lock\.ya?ml|(yarn|bun|deno|poetry|uv|cargo|gemfile|composer|mix|podfile|pubspec)\.lock|bun\.lockb|go\.sum|gradle\.lockfile
    |\.gitignore|\.gitattributes|\.gitkeep|test_.*\.py|.*_test\.(go|py|rb)|conftest\.py''',re.X)
BEFORE={'implementing','checking','ready_for_qa','qa','awaiting_human_approval','documenting','paused','blocked'}
FIELDS={'rules','writing','ignore','importedFrom'}


def quiet(lane,path):
    """Tests, images and lockfiles need no document, unless a rule names them on purpose."""
    p=PurePosixPath(path);folders=[v.lower() for v in p.parts[:-1]];code=folders.index('src') if 'src' in folders else len(folders)
    return bool(p.parts) and bool(QUIET.fullmatch(p.name.lower()) or p.suffix.lower() in lane.ASSETS or lane.test_file(path) or
                TESTS&set(folders[:code]) or folders[code:code+2]==['src','test'])


def split(value):
    """docs/api.md#Clients: a document and one of its sections."""
    path,_,section=value.partition('#');return re.sub(r'^(\./)+','',path.strip()),section.strip()


def places(rows,field,repo):
    return [(v.get('repo') or repo,v[field]) if isinstance(v,dict) else (repo,v) for v in rows]


def read(h):
    """The map with every repository spelled out; None when the project has none."""
    own=h.config().get('documentation')
    if own is None:return None
    primary=h.repositories_module().primary(h);rules=[]
    for rule in own.get('rules',[]):
        repo=rule.get('repo') or primary
        rules.append({'repo':repo,'when':places(rule.get('when') or [],'glob',repo),'why':rule['why'],
                      'update':[(name,*split(path)) for name,path in places(rule['update'],'path',repo)]})
    return {'rules':rules,'writing':own.get('writing',[]),'ignore':places(own.get('ignore',[]),'glob',primary),
            'importedFrom':[dict(v,repo=v.get('repo') or primary) for v in own.get('importedFrom',[])]}


def validate(h):
    """Only a project that declares a map can get it wrong; a document that no longer exists is a notice."""
    own=h.config().get('documentation')
    if own is None:return
    text=lambda v:isinstance(v,str) and bool(v.strip())
    def listed(rows,field,also=()):
        return isinstance(rows,list) and bool(rows) and all(text(v) or isinstance(v,dict) and set(v)<={'repo',field,*also} and all(map(text,v.values())) and field in v for v in rows)
    h.require(isinstance(own,dict) and set(own)<=FIELDS,'documentation solo admite '+', '.join(sorted(FIELDS))+'.')
    h.require(isinstance(own.get('rules'),list) and own['rules'],'documentation.rules necesita al menos una regla; sin mapa, quita la sección documentation.')
    for number,rule in enumerate(own['rules'],1):
        label=f'Regla {number} de documentation: '
        h.require(isinstance(rule,dict) and set(rule)<={'repo','when','update','why'},label+'solo admite repo, when, update y why.')
        h.require(text(rule.get('why')) and len(rule['why'])<=200,label+'why explica el motivo en un texto de hasta 200 caracteres.')
        h.require('when' not in rule or listed(rule['when'],'glob'),label+'when es una lista de rutas o de {repo, glob}; sin when, la regla se juzga por su motivo.')
        h.require(listed(rule.get('update'),'path'),label+'update es una lista de documentos o de {repo, path}.')
        h.require('repo' not in rule or text(rule['repo']),label+'repo es el nombre de un repositorio.')
    h.require('writing' not in own or isinstance(own['writing'],list) and all(map(text,own['writing'])),'documentation.writing es una lista de textos.')
    h.require('ignore' not in own or listed(own['ignore'],'glob'),'documentation.ignore es una lista de rutas o de {repo, glob}.')
    h.require('importedFrom' not in own or listed(own['importedFrom'],'path',('version',)) and all(isinstance(v,dict) for v in own['importedFrom']),
              'documentation.importedFrom es una lista de {path, version}, con repo si hace falta.')
    value=read(h)
    for repo,path in [*value['ignore'],*(v for rule in value['rules'] for v in rule['when']),*((name,path) for rule in value['rules'] for name,path,_ in rule['update']),
                      *((v['repo'],split(v['path'])[0]) for v in value['importedFrom'])]:h.safe_path(h.repository_root(None,repo),path)


def found(tree,path):
    """The document, or the last one when its name changes with the date: docs/log-*.md."""
    if '*' not in path:return path if (Path(tree)/path).is_file() else None
    return max((str(p.relative_to(tree)) for p in Path(tree).glob(path) if p.is_file()),default=None)


def plain(lane,text):return ' '.join(lane.words(text))


def section(lane,text,title):
    """Lines under a heading, up to the next one of its level; None when no heading says it."""
    lines=text.splitlines();level=start=None;fenced=False
    for i,line in enumerate(lines):
        if line.lstrip().startswith(('```','~~~')):fenced=not fenced
        heading=None if fenced else re.match(r'(#{1,6})\s+(.*)',line)
        if not heading:continue
        if start is not None and len(heading[1])<=level:return '\n'.join(lines[start:i])
        if start is None and plain(lane,title) in plain(lane,heading[2]):start,level=i,len(heading[1])
    return None if start is None else '\n'.join(lines[start:])


def origin(h,lane,tree,item):
    """What the imported rules say today, so that the map and its source do not drift apart in silence."""
    path,title=split(item['path']);file=Path(tree)/path
    if not file.is_file():return None
    text=file.read_text(errors='replace');text=section(lane,text,title) if title else text
    return None if text is None else hashlib.sha256(text.strip().encode()).hexdigest()[:12]


def notices(h,s=None,patterns=False):
    """What no longer matches the project. Never an error: the user decides what to do with it."""
    value=read(h);lane=h.runtime_module('lane');result=[]
    roots=h.repository_roots(s)
    for repo,path,title in dict.fromkeys(v for rule in value['rules'] for v in rule['update']):
        tree=roots[repo];name=found(tree,path)
        if name is None:result.append('El mapa apunta a '+lane.shown(repo,path)+', que ya no existe: se movió, cambió de nombre o se borró.')
        elif title and section(lane,(Path(tree)/name).read_text(errors='replace'),title) is None:result.append('No encuentro la sección «'+title+'» en '+lane.shown(repo,name)+'.')
    for item in value['importedFrom']:
        now=origin(h,lane,roots[item['repo']],item);label=lane.shown(item['repo'],item['path'])
        if now is None:result.append('Las reglas se importaron de '+label+', que ya no existe.')
        elif now!=item.get('version'):
            result.append(('Las reglas de '+label+' cambiaron después de importarlas: compáralas con el mapa y' if item.get('version') else 'Falta la versión de '+label+':')+' guarda version "'+now+'".')
    if patterns:
        for repo in dict.fromkeys(repo for rule in value['rules'] for repo,_ in rule['when']):
            files=h.run(['git','ls-files','-z','--cached','--others','--exclude-standard'],cwd=roots[repo]).split('\0')
            result+=['Ningún archivo coincide con '+lane.shown(repo,pattern)+'.' for name,pattern in dict.fromkeys(v for rule in value['rules'] for v in rule['when'])
                     if name==repo and not any(v and lane.matches(pattern,v) for v in files)]
    return result


def target(value,repo,path,lane):
    """A document of the map, also when its name changes with the date."""
    return any(name==repo and (path==v or '*' in v and lane.matches(v,path)) for rule in value['rules'] for name,v,_ in rule['update'])


def described(h):
    """For the lane: a mapped Markdown is documentation wherever it lives, except the texts a model reads."""
    value=read(h);lane=h.runtime_module('lane')
    return lambda repo,path:path.lower().endswith('.md') and not {'prompt','prompts'}&set(lane.words(path)) and target(value,repo,path,lane)


def apply(value,rows,lane,documentation):
    """Pure: the documents of a diff with the files that caused each one, and product files no rule covers."""
    documents={};uncovered=[]
    for v in rows:
        place=(v['repo'],v['path']);silent=quiet(lane,v['path'])
        if documentation(v['path']) or target(value,*place,lane):continue
        hits=[rule for rule in value['rules'] if any(repo==v['repo'] and lane.matches(p,v['path']) and (not silent or quiet(lane,p)) for repo,p in rule['when'])]
        # Any other Markdown is a text already: it may cause something, but nobody has to document it.
        if not (hits or silent or v['path'].lower().endswith('.md') or lane.covered(v,value['ignore'])):uncovered.append(place)
        for rule in hits:
            for repo,path,title in rule['update']:
                row=documents.setdefault((repo,path),{'sections':[],'why':[],'causes':[]})
                for field,item in (('sections',title),('why',rule['why']),('causes',place)):
                    if item and item not in row[field]:row[field].append(item)
    return documents,uncovered


def compute(h,s):
    """The documents of this job and how each one stands."""
    value=read(h);lane=h.runtime_module('lane');roots=h.repository_roots(s)
    rows=[dict(row,repo=name) for name in roots for row in h.repositories_module().changes(h,s,name)]
    documents,uncovered=apply(value,rows,lane,h.documentation_path);reasons=(s.get('documentation') or {}).get('reasons',{});result=[]
    for (repo,path),row in documents.items():
        name=found(roots[repo],path);label=lane.shown(repo,path);causes=[lane.shown(*v) for v in row['causes']];given=reasons.get(label)
        written=[v['path'] for v in rows if v['repo']==repo and (v['path']==path or '*' in path and lane.matches(path,v['path'])) and (Path(roots[repo])/v['path']).is_file()]
        status='updated' if written else 'missing' if name is None else 'explained' if given and set(causes)<=set(given['causes']) else 'pending'
        result.append({'document':label,'repo':repo,'path':written[0] if written else name or path,'sections':row['sections'],'why':row['why'],'causes':causes,'status':status,
                       'by':'documenter' if h.documentation_path(path) else 'implementer',**({'reason':given['text']} if status=='explained' else {})})
    return {'documents':result,'uncovered':[lane.shown(*v) for v in uncovered]}


def capped(rows):return {'count':len(rows),'files':rows[:SHOWN]}


def repeated(h,s,uncovered):
    """Folders that other jobs also left without a document: worth a rule, if the user wants one."""
    folders=lambda rows:{str(PurePosixPath(v).parent) for v in rows};times=Counter()
    for path in (h.STORE/'runs').glob('*/state.json'):
        if path.parent.name!=s['id']:times.update(folders((h.load(path.parent.name).get('documentation') or {}).get('uncovered',[])))
    return [v for v in sorted(folders(uncovered)) if times[v]>1]


def brief(h,s):
    """For the coordinator and its agents; the same list that finish validates."""
    value=read(h);saved=s.get('documentation') or {}
    lane=h.runtime_module('lane')
    try:
        now=compute(h,s) if s['stage'] in BEFORE else {'documents':saved.get('documents',[]),'uncovered':saved.get('uncovered',[])}
        extra=notices(h,s) if s['stage'] in BEFORE else []
    except (h.Blocked,OSError,ValueError,KeyError,subprocess.TimeoutExpired) as error:return {'error':'No se pudo aplicar el mapa: '+str(error)[:200],'writing':value['writing']}
    # What the documenter could not edit after the approval is known before the first line of code.
    early=[{'document':lane.shown(repo,path),**({'when':[lane.shown(*v) for v in rule['when']]} if rule['when'] else {}),'why':rule['why']}
           for rule in value['rules'] for repo,path,_ in rule['update'] if not h.documentation_path(path)]
    judged=[{'document':lane.shown(repo,path)+('#'+title if title else ''),'why':rule['why']} for rule in value['rules'] if not rule['when'] for repo,path,title in rule['update']]
    folders=Counter(str(PurePosixPath(v).parent) for v in now['uncovered'])
    return {'documents':[dict(v,causes=capped(v['causes'])) for v in now['documents']],'toJudge':judged,
            'uncovered':dict(capped(now['uncovered']),folders=[f'{k} ({n})' for k,n in folders.most_common(SHOWN)]),
            'documenter':bool(now['uncovered']) or any(v['status']=='pending' and v['by']=='documenter' for v in now['documents']),
            'writing':value['writing'],'implementerDocuments':early,'notices':extra,'suggestRules':repeated(h,s,now['uncovered'])}


def explain(h,s,rows):
    """A reason settles a document while the files that asked for it are the same."""
    h.require(h.has_document_map(),'Este proyecto no tiene mapa de documentación.');h.require(s['stage'] in BEFORE,'La documentación de este trabajo ya está cerrada.')
    lane=h.runtime_module('lane');now=compute(h,s)
    listed={v['document']:v for v in now['documents']};kept=s.setdefault('documentation',{}).setdefault('reasons',{})
    for name,text in rows:
        text=' '.join(text.split());h.require(name in listed,'Este trabajo no pide '+name+'. Pide: '+(', '.join(listed) or 'ninguno')+'.')
        h.require(10<=len(text)<=300,'Explica por qué '+name+' no necesita cambios en un texto de 10 a 300 caracteres.')
        h.require(not lane.SECRET.search(text),'El motivo de '+name+' parece contener una credencial y se publica en el PR.')
        kept[name]={'text':text,'causes':listed[name]['causes'],'at':time.time()}
    h.save(s,'documentation_explained')


def missing(rows,command,advice):
    """Exactly what is left and the two ways out."""
    return ('Faltan documentos del mapa: '+'; '.join(v['document']+(' ('+', '.join(v['sections'])+')' if v['sections'] else '')+', por '+', '.join(v['causes'][:3])+
            (f' y {len(v["causes"])-3} más' if len(v['causes'])>3 else '') for v in rows)+'. '+advice+' o explica por qué no hace falta: '+command+' --unchanged "<documento>" "<motivo>".')


def before_checks(h,s):
    """The documenter cannot edit these after the approval, so they are settled before spending on checks."""
    rows=[v for v in compute(h,s)['documents'] if v['status']=='pending' and v['by']=='implementer']
    h.require(not rows,missing(rows,'verify '+s['id'],'El implementador los actualiza antes de verificar') if rows else '')


def close(h,s):
    """Before publishing: every document is updated or has its reason, and the PR will say it."""
    now=compute(h,s);rows=[v for v in now['documents'] if v['status']=='pending']
    late=any(v['by']=='implementer' for v in rows)
    h.require(not rows,missing(rows,'finish '+s['id'],'Actualízalos'+(' (los que están fuera de docs/ ya solo admiten un motivo)' if late else '')) if rows else '')
    s['documentation']=dict(s.get('documentation') or {},**now);h.save(s,'documentation_settled')


def published(s,repo):
    """For the PR of a repository, which can be public: no paths of the others."""
    rows=(s.get('documentation') or {}).get('documents',[]);own=[v for v in rows if v['repo']==repo and v['status'] in {'updated','explained'}]
    # An annotation such as @Name would notify a stranger.
    lines=['- '+v['path']+(': actualizado' if v['status']=='updated' else ': sin cambios; '+v['reason'].replace('@','@\u200b')) for v in own]
    return '\nDocumentación:\n'+'\n'.join(lines)+'\n' if lines else ''


def history(h,tree):
    """Files of the last merged changes, newest first: one row per commit of the main line."""
    text=h.run(['git','log','--first-parent','-m','--no-renames','--name-only','-z','--format=%x01',f'-n{HISTORY}'],cwd=tree)
    commits=[{v for v in part.replace('\n','').split('\0') if v} for part in text.split('\x01')]
    return [v for v in commits if 0<len(v)<=HUGE]


def kinds(path):
    """The groups a file belongs to: each of its folders, and names that end alike (*Controller.java)."""
    p=PurePosixPath(path);parts=p.parts[:-1];name=re.search(r'([A-Z][a-z]+|[._-][a-z]+)(\.\w+)$',p.name)
    return {'/'.join(parts[:i])+'/**' for i in range(1,len(parts)+1)}|({'*'+name[1]+name[2]} if name and name.start() else set())


def survey(h):
    """Read-only help for setup: documents, what usually changes with each one and how the map would have done."""
    lane=h.runtime_module('lane');value=read(h);result={'map':h.config().get('documentation'),'notices':notices(h,patterns=True) if value else [],'repositories':{}};pub=h.publication_module()
    for repo,tree in h.repository_roots().items():
        files=[v for v in h.run(['git','ls-files','-z'],cwd=tree).split('\0') if v]
        def document(path):return path.lower().endswith('.md') and not path.startswith('specs/') and not any(v.startswith('.') for v in PurePosixPath(path).parts) and not pub.internal(path)
        documents=[v for v in files if document(v)];commits=[{v for v in names if not pub.internal(v)} for names in history(h,tree)]
        product=[{v for v in names if not v.lower().endswith('.md') and not h.documentation_path(v) and not quiet(lane,v)} for names in commits]
        groups=[{k for v in names for k in kinds(v)} for names in product];seen=Counter(k for row in groups for k in row);rows=[]
        for path in documents:
            own=[i for i,names in enumerate(commits) if path in names and product[i]];both=Counter(k for i in own for k in groups[i])
            # The best guesses: groups that ask for the document at least half of the times.
            best=sorted((k for k,n in both.items() if n>2 and n*2>=seen[k]),key=lambda k:(-both[k]**2/seen[k],-len(k)));kept={}
            for k in best:kept.setdefault((both[k],seen[k]),k)
            title=re.search(r'(?m)^#\s+(.+)',(Path(tree)/path).read_text(errors='replace')) if (Path(tree)/path).is_file() else None
            rows.append({'path':path,'title':title[1][:100] if title else None,'updated':len(own),
                         'usuallyWith':[f'{k} ({n} de {of})' for (n,of),k in list(kept.items())[:5]]})
        rows.sort(key=lambda v:(-v['updated'],v['path']))
        result['repositories'][repo]={'changesRead':sum(map(bool,product)),'documentCount':len(rows),'documents':rows[:60],**({'replay':replay(h,value,lane,repo,commits)} if value else {})}
    return result


def replay(h,value,lane,repo,commits):
    """The same matching over what was already merged: a rule that asks too much shows here."""
    asked,right,missed,folders=Counter(),Counter(),Counter(),Counter();changes=0;judged=0
    known={path:False for rule in value['rules'] for name,path,_ in rule['update'] if name==repo}
    known.update({path:True for rule in value['rules'] if rule['when'] for name,path,_ in rule['update'] if name==repo})
    for names in commits:
        documents,left=apply(value,[{'repo':repo,'path':v} for v in names],lane,h.documentation_path);listed={path for name,path in documents if name==repo}
        if not (documents or left):continue
        changes+=1;folders.update({str(PurePosixPath(v).parent) for _,v in left})
        for path,demanded in known.items():
            done=any(path==v or '*' in path and lane.matches(path,v) for v in names)
            asked[path]+=path in listed;right[path]+=done and path in listed;missed[path]+=demanded and done and path not in listed;judged+=done and not demanded
    total=sum(asked.values())
    return {'changes':changes,'askedPerChange':round(total/changes,1) if changes else 0,'asked':total,'askedAndUpdated':sum(right.values()),'updatedWithoutAsking':sum(missed.values()),'updatedByJudgement':judged,
            'documents':[{'path':v,'asked':asked[v],'updated':right[v],'missed':missed[v]} if demanded else {'path':v,'toJudge':True} for v,demanded in sorted(known.items())],'uncoveredFolders':folders.most_common(10)}
