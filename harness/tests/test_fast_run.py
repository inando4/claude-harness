"""Whole jobs with the real installer, command line, prompt hook and processes.

Only GitHub, Graphify and the desktop tools are fake. The backend holds the controller and the
frontend is another repository; both have a bare remote behind their GitHub address. The first job
stays in the fast lane until it is cleaned up. The second is cut in the middle, goes up to the full
lane and ends up touching both repositories. The third is a small change in the backend, reviewed
with real calls, that then needs the interface too and stays fast. What the agents would do is written by the test.
"""
import fcntl
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from test_lane_review import png

BUNDLE=Path(__file__).resolve().parents[1]
FIRST,SECOND,THIRD='22222222-2222-4222-8222-222222222222','33333333-3333-4333-8333-333333333333','44444444-4444-4444-8444-444444444444'
GRAPHIFY='''#!/bin/sh
[ "$1" = . ] && mkdir -p graphify-out && echo '{"nodes":[]}' > graphify-out/graph.json
exit 0
'''
SSH='''#!/bin/sh
# git@github.com:owner/name.git is a bare repository next to this script.
cd "$(dirname "$0")/../remotes" && exec sh -c "git ${2#git-}"
'''
GH='''#!PYTHON -B
import json,subprocess,sys
from pathlib import Path
from urllib.parse import parse_qs,unquote,urlsplit
root=Path(__file__).resolve().parents[1];db=root/'github.json';state=json.loads(db.read_text());args=sys.argv[1:]
def git(repo,*command):return subprocess.run(['git','-C',str(root/'remotes'/(repo+'.git')),*command],check=True,capture_output=True,text=True).stdout.strip()
def pull(row):
    head={'sha':git(row['repo'],'rev-parse','refs/heads/'+row['branch']),'ref':row['branch'],'repo':{'id':1}}
    return dict(row,head=head,base={'ref':'main','repo':{'full_name':row['repo']}},html_url='https://github.com/'+row['repo']+'/pull/'+str(row['number']))
if args[:2]==['pr','create']:
    option=dict(zip(args[2::2],args[3::2]))
    state['pulls'].append({'repo':option['--repo'],'branch':option['--head'],'number':len(state['pulls'])+1,'title':option['--title'],
                           'body':Path(option['--body-file']).read_text(),'state':'open','merged':False,'created_at':'2026-01-01T00:00:00Z'})
    db.write_text(json.dumps(state));sys.exit()
assert args[:3]==['api','--method','GET'],args
url=urlsplit(args[3]);query={k:v[0] for k,v in parse_qs(url.query).items()}
_,owner,name,*rest=unquote(url.path).split('/');repo=owner+'/'+name;rest='/'.join(rest)
pulls=[pull(v) for v in state['pulls'] if v['repo']==repo]
if not rest:answer={'permissions':{'push':True},'archived':False}
elif rest.startswith('branches/'):answer={}
elif rest.startswith('rules/') or rest.endswith('/statuses'):answer=[]
elif rest.endswith('/check-runs'):answer={'check_runs':[]}
elif rest.endswith('/runs'):
    # As GitHub does, a merged PR loses the association with its runs.
    answer={'workflow_runs':[{'id':v['number'],'head_sha':v['head']['sha'],'status':'completed','conclusion':'success','event':'pull_request',
                              'pull_requests':[] if v['merged'] else [{'number':v['number']}]} for v in pulls if v['head']['sha']==query['head_sha']]}
elif rest.startswith('actions/workflows/'):answer={'state':'active'}
elif rest=='pulls':answer=[v for v in pulls if owner+':'+v['branch']==query['head']]
elif rest.startswith('pulls/'):answer=next(v for v in pulls if str(v['number'])==rest[6:])
elif rest.startswith('compare/'):
    merge=rest[8:].split('...')[0];answer={'status':'identical' if merge==git(repo,'rev-parse','main') else 'ahead','merge_base_commit':{'sha':git(repo,'merge-base',merge,'main')}}
else:sys.exit('Unknown endpoint '+rest)
print(json.dumps(answer))
'''
ORDERS='''def answer():
    return {'items': []}
'''
API='''import http.server,json,sys
from src.orders import answer
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200);self.end_headers();self.wfile.write(json.dumps(answer()).encode())
    def log_message(self,*_):pass
http.server.ThreadingHTTPServer(('127.0.0.1',int(sys.argv[1])),Handler).serve_forever()
'''
WEB='''import http.server,os,sys,urllib.request
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body=open('src/index.html','rb').read()+urllib.request.urlopen(os.environ['API_URL']).read()
        self.send_response(200);self.end_headers();self.wfile.write(body)
    def log_message(self,*_):pass
http.server.ThreadingHTTPServer(('127.0.0.1',int(sys.argv[1])),Handler).serve_forever()
'''
# Leaves a mark per run; with a "cut" file it hangs, so that the test can pull the plug.
CHECKS='''import pathlib,sys,time
mark=pathlib.Path(sys.argv[1]);cut=mark.with_name('cut')
if cut.exists():
    cut.unlink();mark.with_name('hanging').touch();time.sleep(60)
with mark.open('a') as f:f.write('x')
report=pathlib.Path('.harness/reports/junit.xml');report.parent.mkdir(parents=True,exist_ok=True);report.write_text('<testsuite tests="1" failures="0" errors="0" skipped="0"/>')
'''


class FastLaneRunTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(prefix='harness-fast-');self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)/'with spaces';self.back,self.front=self.root/'backend',self.root/'frontend'
        for name in ('bin','home','runs','remotes/owner'):(self.root/name).mkdir(parents=True)
        (self.root/'github.json').write_text('{"pulls":[]}')
        tools=dict.fromkeys(('claude','node','npx','google-chrome'),'#!/bin/sh\necho synthetic\n')
        for name,text in dict(tools,graphify=GRAPHIFY,ssh=SSH,gh=GH.replace('PYTHON',sys.executable)).items():
            (self.root/'bin'/name).write_text(text);(self.root/'bin'/name).chmod(0o755)
        self.env={'PATH':str(self.root/'bin')+os.pathsep+os.environ['PATH'],'HOME':str(self.root/'home'),'DISPLAY':':0','LANG':'C.UTF-8'}
        (self.root/'home/.gitconfig').write_text('[user]\n\tname = Harness Test\n\temail = harness@example.invalid\n[init]\n\tdefaultBranch = main\n')
        self.addCleanup(self.stop)
        self.write(self.back,{'api.py':API,'src/orders.py':ORDERS,'checks.py':CHECKS,'docs/guide.md':'# Guide\n'})
        self.write(self.front,{'web.py':WEB,'checks.py':CHECKS,'src/index.html':'<h1>Clients</h1><button>Save</button>\n','src/list.css':'button { width: 900px }\n','.gitignore':'.harness/\ngraphify-out/\n'})
        self.git(self.back,'init','-q');self.process(sys.executable,'-B',BUNDLE/'install.py',self.back,cwd=BUNDLE);self.configure()
        for tree in (self.back,self.front):
            if tree!=self.back:self.git(tree,'init','-q')
            bare=self.root/'remotes/owner'/(tree.name+'.git');self.git(tree,'add','.');self.git(tree,'commit','-qm','Synthetic project');self.git(tree,'clone','-q','--bare','.',bare)
            self.git(tree,'remote','add','origin','git@github.com:owner/'+tree.name+'.git')
            self.git(tree,'config','core.sshCommand',shlex.quote(str(self.root/'bin/ssh')));self.git(tree,'config','ssh.variant','simple')
        self.assertIn('"status": "ready"',self.cli('setup','--validate'))

    def write(self,tree,files):
        for name,text in files.items():(tree/name).parent.mkdir(parents=True,exist_ok=True);(tree/name).write_text(text)

    def configure(self):
        def check(repo):return {'id':repo+'-tests','repo':repo,'command':[sys.executable,'-B','checks.py',str(self.root/'runs'/repo)],'cache':True,'usesDatabase':False,'reports':[repo],'inputs':[{'repo':repo}]}
        def service(name,repo,**extra):return dict({'name':name,'repo':repo,'command':[sys.executable,'-B',name+'.py','${PORT_'+name.upper()+'}'],'healthPath':'/','inputs':[{'repo':repo}]},**extra)
        policy={'remote':'origin','base':'main','workflows':['ci.yml'],'requiredChecks':[],'disposablePaths':['graphify-out','.harness/reports']}
        path=self.back/'harness/config.json'
        path.write_text(json.dumps(dict(json.loads(path.read_text()),needsConfiguration=False,requiredTools=['python3'],setup=[],build=[],checks=[check('backend'),check('frontend')],
            testReports={repo:{'repo':repo,'glob':'.harness/reports/junit.xml'} for repo in ('backend','frontend')},
            primaryRepository='backend',repositories={'backend':{'path':'.'},'frontend':{'path':'../frontend'}},
            documentation={'rules':[{'when':['src/**'],'update':['docs/guide.md'],'why':'The guide lists the fields'}]},
            services=[service('api','backend'),service('web','frontend',env={'API_URL':'${URL_API}'})],previewService='web',
            publication={'enabled':True,'pollSeconds':5,'timeoutSeconds':60,'repositories':{'backend':dict(policy,disposablePaths=policy['disposablePaths']+['harness/__pycache__']),'frontend':policy}})))

    def process(self,*args,cwd,code=0,**kwargs):
        result=subprocess.run([str(v) for v in args],cwd=cwd,env=self.env,text=True,capture_output=True,timeout=120,**kwargs)
        self.assertEqual(result.returncode,code,result.stdout+result.stderr);return result.stdout if code==0 else result.stderr

    def git(self,tree,*args):return self.process('git',*args,cwd=tree).strip()
    def cli(self,*args,**kwargs):return self.process(sys.executable,'-B','harness/harness.py',*args,cwd=self.back,**kwargs)
    def brief(self,job):return json.loads(self.cli('brief',job))
    def state(self,job):return json.loads((self.back/'.harness/runs'/job/'state.json').read_text())
    def pulls(self):return json.loads((self.root/'github.json').read_text())['pulls']
    def runs(self):return {p.name:len(p.read_text()) for p in (self.root/'runs').iterdir()}

    def say(self,sid,text):
        """The command that the installer registered, run as Claude runs it."""
        command=json.loads((self.back/'.claude/settings.local.json').read_text())['hooks']['UserPromptSubmit'][0]['hooks'][0]['command']
        answer=self.process('sh','-c',command,cwd=self.back,input=json.dumps({'hook_event_name':'UserPromptSubmit','session_id':sid,'prompt':text}))
        return json.loads(answer)['hookSpecificOutput']['additionalContext'] if answer else ''

    def start(self,sid,words,title,*extra):
        self.say(sid,'/harness '+words);value=json.loads(self.cli('start','--request','--title',title,'--session-id',sid,*extra))
        self.assertEqual((value['stage'],value['lane']['name'],value['internalSpec']),('implementing','pending',True));return value

    def inspect(self,job,**changes):
        """What the QA agent would leave behind: captures of the live preview and the report of its lane."""
        self.cli('qa-start',job);path=Path(self.cli('qa-template',job).strip());report=json.loads(path.read_text())
        for name,width in (('desk.png',1280),('phone.png',390)):(path.parent/name).write_bytes(png(width))
        report.update(status='pass',visualInspection=True,artifacts=['desk.png','phone.png'],criteria=[dict(v,status='pass',evidence='desk.png') for v in report['criteria']],
                      exploration={'tool':'playwright-mcp','scenarios':['Requested case','Empty list'],'evidence':['desk.png','phone.png']},**changes)
        path.write_text(json.dumps(report));return path

    def approve(self,job,sid):
        shown=json.loads(self.cli('review',job,'--session-id',sid));self.assertIn('El usuario confirmó',self.say(sid,shown['reply']))
        self.assertEqual(json.loads(self.cli('accept-review',job))['stage'],'documenting');return shown['summary']

    def wait(self,job,stage):
        for _ in range(600):
            s=self.state(job)
            if s['stage']==stage:return s
            self.assertNotEqual(s['stage'],'blocked',s.get('finalizationError'));time.sleep(.1)
        self.fail(job+' did not reach '+stage+' from '+s['stage'])

    def merge(self,job):
        """The user merges every open PR on GitHub, between two polls of the closure."""
        with (self.back/'.harness'/('job-'+job+'.lock')).open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX);pulls=self.pulls()
            for row in (v for v in pulls if not v['merged']):
                bare=self.root/'remotes'/(row['repo']+'.git')
                commit=self.git(bare,'commit-tree',row['branch']+'^{tree}','-p','main','-m','Squash');self.git(bare,'update-ref','refs/heads/main',commit)
                row.update(state='closed',merged=True,merged_at='2026-01-02T00:00:00Z',merge_commit_sha=commit)
            (self.root/'github.json').write_text(json.dumps({'pulls':pulls}))

    def stop(self):
        """Only what a failed run left alive: its own previews, commands and closure."""
        for path in (self.back/'.harness/runs').glob('*/state.json'):
            s=json.loads(path.read_text());command=(s.get('currentCommand') or {}).get('identity')
            for row in [*s.get('previews',{}).values(),(s.get('publication') or {}).get('worker'),command]:
                if row and self.alive(row):os.killpg(row['pid'],signal.SIGKILL)

    def alive(self,row):
        try:fields=Path(f'/proc/{row["pid"]}/stat').read_text().rsplit(')',1)[1].split()
        except OSError:return False
        return fields[19]==row['start'] and fields[0]!='Z'

    def published(self,before):
        """Every branch, commit message, path and line that reached a remote since then, and every PR."""
        return '\n'.join([self.git(self.root/'remotes/owner'/(name+'.git'),'log','--all','^'+commit,'-p','--decorate','--format=%D %B') for name,(_,commit) in before.items()]+[v['title']+v['body'] for v in self.pulls()])

    def test_a_small_change_and_one_that_grows(self):
        before={tree.name:(self.git(tree,'status','--porcelain'),self.git(tree,'rev-parse','HEAD')) for tree in (self.back,self.front)}
        backend=self.git(self.root/'remotes/owner/backend.git','for-each-ref')

        # From the chat to the approval: one repository, one check and a bounded review.
        value=self.start(FIRST,'fast En el celular de Rosa no se ve el botón Guardar','Botón visible en pantallas pequeñas');job=value['id']
        self.assertIn('> En el celular de Rosa no se ve el botón Guardar\n',Path(value['specs'][0]).read_text())
        Path(value['worktrees']['frontend'],'src/list.css').write_text('button { max-width: 100% }\n')
        self.cli('verify',job);value=self.brief(job)
        self.assertEqual((value['stage'],value['lane']['name'],value['lane']['lines'],self.runs()),('ready_for_qa','fast',2,{'frontend':1}))
        self.assertEqual([v['id'] for v in value['notRepeatedChecks']],['backend-tests'])
        self.assertIn('<button>',urllib.request.urlopen(value['url']).read().decode())
        report=self.inspect(job,captures={'desktop':['desk.png'],'phone':['phone.png']})
        self.assertEqual(json.loads(self.cli('qa-check',job,report)),{'valid':True,'errors':[]});self.cli('qa-result',job,report)
        summary=self.approve(job,FIRST)
        self.assertNotIn('Fusiona',summary)
        for text in ('Carril rápido. Solo cambia la interfaz: 2 líneas','- frontend/src/list.css','no se repitieron','backend-tests ('):self.assertIn(text,summary)

        # No document describes the change, so it goes straight to a single PR and to the user's merge.
        self.cli('finish',job);previews=self.wait(job,'awaiting_merge')['previews'];pull,=self.pulls()
        self.assertEqual((pull['repo'],pull['title']),('owner/frontend','Botón visible en pantallas pequeñas'));self.assertIn('Carril rápido.',pull['body']);self.assertIn('sin cambios de documentación',pull['body'])
        self.assertTrue(all(self.alive(v) for v in previews.values()));self.merge(job);s=self.wait(job,'completed')
        self.assertFalse(any(self.alive(v) for v in previews.values()) or any(Path(v).exists() for v in s['worktrees'].values()))
        self.assertEqual((backend,json.loads(self.cli('metrics',job))['lane']['name']),(self.git(self.root/'remotes/owner/backend.git','for-each-ref'),'fast'))
        self.assertTrue((self.back/'.harness/runs'/job/'request.md').is_file())

        # The second one starts from that merge, and the power goes off during its first check.
        value=self.start(SECOND,'fast Avisa a Rosa cuando la lista está vacía','Aviso de lista vacía','--clarification','Solo en la lista de clientes');job=value['id'];web,api=(Path(value['worktrees'][v]) for v in ('frontend','backend'))
        self.assertEqual((web/'src/list.css').read_text(),'button { max-width: 100% }\n')
        with (web/'src/index.html').open('a') as f:f.write('<p>No clients yet</p>\n')
        (self.root/'runs/cut').touch();running=subprocess.Popen([sys.executable,'-B','harness/harness.py','verify',job],cwd=self.back,env=self.env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(300):
            if (self.root/'runs/hanging').exists():break
            time.sleep(.1)
        running.kill();running.wait();command=self.state(job)['currentCommand']['identity'];os.killpg(command['pid'],signal.SIGKILL);(self.root/'runs/hanging').unlink()
        while self.alive(command):time.sleep(.05)
        execution=json.loads(self.cli('show',job))['execution'];self.assertEqual((execution['status'],execution['next']),('interrupted','verify'))
        self.cli('verify',job);value=self.brief(job);self.assertEqual((value['stage'],value['lane']['name'],value['cycles'],self.runs()),('ready_for_qa','fast',0,{'frontend':2}))

        # A serious finding takes it up, and the correction needs the backend as well.
        self.cli('qa-start',job);report=Path(self.cli('qa-template',job).strip())
        report.write_text(json.dumps(dict(json.loads(report.read_text()),status='fail',findings=[{'id':'QA-1','severity':'alta','title':'The notice hides the list'}])))
        value=json.loads(self.cli('qa-result',job,report));self.assertEqual((value['stage'],value['lane']['name']),('implementing','full'))
        (api/'api.py').write_text(API.replace("answer()","dict(answer(),empty=True)"));self.cli('verify',job);value=self.brief(job)
        self.assertEqual((value['notRepeatedChecks'],value['checks']['backend-tests']['status'],self.runs()),([],'passed',{'frontend':2,'backend':1}))
        self.assertIn('"empty": true',urllib.request.urlopen(value['url']).read().decode())
        short=self.inspect(job,captures={'desktop':['desk.png'],'phone':['phone.png']});self.assertIn('Falta evidencia de integración/E2E',self.cli('qa-result',job,short,code=2))
        (short.parent/'e2e.xml').write_text('<testsuite tests="1"/>');report=json.loads(short.read_text())
        report.update(integration='junit.xml',e2e='e2e.xml',migrationVerified=True,artifacts=['desk.png','phone.png','e2e.xml'],
                      repeatableE2E={'framework':'playwright','runner':'playwright-test','command':['npx','playwright','test'],'testFiles':['e2e/list.spec.ts'],'exitCode':0,'passed':1,'report':'e2e.xml'})
        short.write_text(json.dumps(report));self.cli('qa-result',job,short);summary=self.approve(job,SECOND)
        for text in ('Carril completo.','Fusiona primero el PR de backend y después el de frontend','QA encontró un hallazgo grave.','Cambia archivos que no son código de la interfaz ni del backend: backend/api.py.'):self.assertIn(text,summary)
        self.cli('finish',job);self.wait(job,'awaiting_merge')
        self.assertRegex(json.loads(self.cli('show',job))['publication']['mergeOrder'],r'^Fusiona primero el PR de backend \(https://github.com/owner/backend/pull/2\) y después el de frontend \(https://github.com/owner/frontend/pull/3\)')
        self.assertEqual([(v['repo'],v['title']) for v in self.pulls()[1:]],[('owner/backend','Aviso de lista vacía'),('owner/frontend','Aviso de lista vacía')])
        self.assertTrue(all('Carril completo. QA encontró un hallazgo grave. Cambia archivos que no son código de la interfaz ni del backend.' in v['body'] for v in self.pulls()[1:]))
        self.merge(job);self.wait(job,'completed')

        # Nobody's words left the computer, and the user's checkouts are as they were.
        public=self.published(before)
        self.assertEqual([v for v in ('max-width','No clients yet','empty=True','feat/aviso-de-lista-vacia') if v not in public],[])
        self.assertEqual([v for v in ('Rosa','Avisa a','Solo en la lista','Se cumple el pedido','request.md','specs/') if v in public],[])
        self.assertEqual(before,{tree.name:(self.git(tree,'status','--porcelain'),self.git(tree,'rev-parse','HEAD')) for tree in (self.back,self.front)})

    def test_a_small_change_in_the_backend_that_also_needs_the_interface(self):
        value=self.start(THIRD,'fast La lista debe decir cuántos clientes hay','Total de clientes en la lista');job=value['id'];web,api=(Path(value['worktrees'][v]) for v in ('frontend','backend'))
        (api/'src/orders.py').write_text(ORDERS.replace("'items': []","'items': [], 'total': 0"));self.cli('verify',job);value=self.brief(job)
        self.assertEqual((value['stage'],value['lane']['name'],value['lane']['review'],value['lane']['sides'],self.runs()),('ready_for_qa','fast','api',['backend'],{'backend':1}))

        # QA calls the real API of the job; screens alone would not do.
        report=self.inspect(job,captures={'desktop':['desk.png'],'phone':['phone.png']});self.assertIn('Falta en api.cases',self.cli('qa-result',job,report,code=2))
        address=value['services']['api']['url'];self.assertTrue(Path(value['services']['api']['log']).is_file())
        def call(kind,name,path):
            with urllib.request.urlopen(address+path) as answer:text=f'GET {path} HTTP/1.1\n\nHTTP/1.1 {answer.status}\n{answer.headers}\n{answer.read().decode()}\n'
            (report.parent/name).write_text(text);return {'kind':kind,'method':'GET','path':path,'status':200,'evidence':name}
        cases=[call('requested','list.txt','/'),call('invalid','unknown.txt','/?page=x')];(report.parent/'api.log').write_text('No errors\n');self.assertIn('"total": 0',(report.parent/'list.txt').read_text())
        value=dict(json.loads(report.read_text()),artifacts=['desk.png','phone.png','list.txt','unknown.txt','api.log'],
                   api={'cases':cases,'withoutPermissions':'A public list','serverLog':'api.log','withoutScreens':'The list does not show it yet'})
        report.write_text(json.dumps(value));self.assertEqual(json.loads(self.cli('qa-check',job,report)),{'valid':True,'errors':[]})
        report.write_text(json.dumps(dict(value,status='fail',findings=[{'id':'QA-1','severity':'media','title':'Nobody can see the total'}])));self.cli('qa-result',job,report)

        # The interface joins the same job: one limit, one version and the review of the screens.
        with (web/'src/index.html').open('a') as f:f.write('<p>Total</p>\n')
        self.cli('verify',job);value=self.brief(job);self.assertEqual((value['lane']['name'],value['lane']['review'],value['lane']['lines']),('fast','screen',3))
        self.assertEqual((value['notRepeatedChecks'],self.runs()),([],{'backend':1,'frontend':1}))
        body=urllib.request.urlopen(value['url']).read().decode();self.assertIn('<p>Total</p>',body);self.assertIn('"total": 0',body)
        self.cli('qa-result',job,self.inspect(job,captures={'desktop':['desk.png'],'phone':['phone.png']}));summary=self.approve(job,THIRD)
        for text in ('Carril rápido. Cambia la interfaz y el backend: 3 líneas','- backend/src/orders.py','Fusiona primero el PR de backend y después el de frontend'):self.assertIn(text,summary)
        # The map asks for the guide: finish says so, a reason is enough, and only the PR of its repository mentions it.
        self.assertEqual([v['document'] for v in value['documentation']['documents'] if v['status']=='pending'],['backend/docs/guide.md'])
        self.assertRegex(self.cli('finish',job,code=2),r'backend/docs/guide\.md, por backend/src/orders\.py')
        out=self.cli('finish',job,'--unchanged','backend/docs/guide.md','La guía no detalla los campos');self.assertRegex(out,'Fusiona primero el PR de backend .*/pull/1. y después el de frontend .*/pull/2');self.wait(job,'awaiting_merge')
        self.assertEqual([(v['repo'],'- docs/guide.md: sin cambios; La guía no detalla los campos' in v['body'],'guide' in v['body']) for v in self.pulls()],[('owner/backend',True,True),('owner/frontend',False,False)]);self.assertRegex(self.brief(job)['publication']['mergeOrder'],'^Fusiona primero el PR de backend .*/pull/1')
        self.assertTrue(all('Carril rápido.' in v['body'] for v in self.pulls()));self.merge(job);self.wait(job,'completed');self.assertNotIn('mergeOrder',json.loads(self.cli('show',job))['publication'])


if __name__=='__main__':unittest.main()
