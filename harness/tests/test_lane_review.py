"""Bounded QA of the fast lane, how a job leaves that lane, and what people read about it."""
import json
import os
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import patch
import test_conversation as conversation
import test_harness as core
import test_publication as publication
h=core.h
BUNDLE=core.MODULE.parent
sys.path.insert(0,str(BUNDLE))
import lane

SID=conversation.SID


def png(width,height=800):return b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR'+width.to_bytes(4,'big')+height.to_bytes(4,'big')


def jpeg(width,height=800,marker=0xc0):
    return b'\xff\xd8\xff\xe0\0\x10'+b'JFIF'.ljust(14,b'\0')+bytes([0xff,marker])+b'\0\x11\x08'+height.to_bytes(2,'big')+width.to_bytes(2,'big')+b'\0'*10


def fast(**values):
    return dict({'name':'fast','reasons':[],'failedRounds':0,'lines':12,'files':1,'limit':150,'fileCount':1,'changedFiles':{'main':['src/main/app.txt']}},**values)


class ReviewFixture(unittest.TestCase):
    def setUp(self):
        self.fixture=core.HarnessTests();self.fixture.setUp()
        self.root,self.s,self.ctx=self.fixture.root,self.fixture.s,h.CoreContext()
        for name in ('qa-report.example.json','qa-report-fast.example.json','qa-report-fast-api.example.json','metrics.py'):shutil.copy2(BUNDLE/name,self.root/'harness'/name)
        (self.root/'specs/feature.md').write_text('# Feature\n\n- AC-1: One\n- AC-2: Two\n')
        self.s.update(stage='qa',qaVersion='v1',specs=['specs/feature.md'],lane=fast());h.save(self.s,'fixture')
        self.artifacts=h.jobdir(self.s['id'])/'artifacts';self.artifacts.mkdir()

    def tearDown(self):self.fixture.tearDown()

    def report(self,**changes):
        for name,data in (('desk.png',png(1280)),('phone.png',png(390)),('icon.png',png(48))):(self.artifacts/name).write_bytes(data)
        return dict({'version':'v1','status':'pass','findings':[],'browser':'chrome','headed':True,'visualInspection':True,
                     'criteria':[{'id':v,'status':'pass','evidence':'desk.png'} for v in ('AC-1','AC-2')],'artifacts':['desk.png','phone.png'],
                     'exploration':{'tool':'playwright-mcp','scenarios':['Requested case','Empty list'],'evidence':['desk.png','phone.png']},
                     'captures':{'desktop':['desk.png'],'phone':['phone.png']}},**changes)

    def submit(self,report):
        path=self.artifacts/'report.json';path.write_text(json.dumps(report))
        with patch.object(h,'version',return_value=self.s['qaVersion']),patch.object(h,'preview_valid'),patch('builtins.print') as out:h.qa_result(self.s,path)
        return json.loads(out.call_args.args[0])

    def rejected(self,finding='media',status='fail'):
        return {'version':self.s['qaVersion'],'status':status,'findings':[{'id':'QA-1','title':'Broken','severity':finding}]}


class BoundedReportTests(ReviewFixture):
    def test_a_complete_bounded_report_passes_without_new_suites(self):
        self.assertEqual(h.report_errors(self.report(),self.s),[])
        value=self.submit(self.report());self.assertEqual((value['stage'],value['lane']['name']),('awaiting_human_approval','fast'))

    def test_each_missing_piece_is_rejected(self):
        exploration=self.report()['exploration'];(self.artifacts/'text.png').write_text('not an image')
        for name,changes,message in (
            ('another version',{'version':'v0'},'otra versión'),('open finding',{'findings':[{'severity':'baja'}]},'hallazgos pendientes'),
            ('hidden browser',{'headed':False},'Chrome visible'),('no visual inspection',{'visualInspection':False},'inspección visual'),
            ('a criterion left out',{'criteria':self.report()['criteria'][:1]},'Faltan criterios en el reporte: AC-2'),
            ('no criteria',{'criteria':[]},'Faltan criterios en el reporte: AC-1, AC-2'),
            ('criterion without evidence',{'criteria':[{'id':v,'status':'pass','evidence':''} for v in ('AC-1','AC-2')]},'status pass y evidencia'),
            ('no scenarios',{'exploration':dict(exploration,scenarios=[])},'Playwright MCP'),
            ('evidence out of artifacts',{'exploration':dict(exploration,evidence=['other.png'])},'deben aparecer en artifacts'),
            ('no captures',{'captures':None},'Falta en captures.desktop'),
            ('no desktop capture',{'captures':{'phone':['phone.png']}},'Falta en captures.desktop'),
            ('no phone capture',{'captures':{'desktop':['desk.png']}},'Falta en captures.phone'),
            ('desktop shown as phone',{'captures':{'desktop':['desk.png'],'phone':['desk.png']}},'Falta en captures.phone'),
            ('icon shown as phone',{'artifacts':['desk.png','phone.png','icon.png'],'captures':{'desktop':['desk.png'],'phone':['icon.png']}},'Falta en captures.phone'),
            ('phone shown as desktop',{'captures':{'desktop':['phone.png'],'phone':['phone.png']}},'Falta en captures.desktop'),
            ('capture not listed',{'captures':{'desktop':['desk.png'],'phone':['text.png']}},'La captura text.png debe existir'),
            ('capture that is not an image',{'artifacts':['desk.png','phone.png','text.png'],'captures':{'desktop':['desk.png'],'phone':['text.png']}},'Falta en captures.phone'),
            ('missing file',{'artifacts':['desk.png','phone.png','gone.png']},'Evidencia ausente'),
            ('empty optional evidence',{'integration':''},'integration es opcional'),('invalid optional suite',{'repeatableE2E':{'framework':'playwright'}},'son opcionales'),
        ):
            with self.subTest(case=name):
                errors=h.report_errors(self.report(**changes),self.s);self.assertTrue(any(message in v for v in errors),errors)
                with self.assertRaises(h.Blocked):self.submit(self.report(**changes))
        self.assertEqual(self.s['stage'],'qa')

    def test_captures_must_belong_to_this_review(self):
        report=self.report();self.s['qaStartedAt']=h.time.time();self.assertEqual(h.report_errors(report,self.s),[])
        old=self.s['qaStartedAt']-60;os.utime(self.artifacts/'phone.png',(old,old))
        self.assertIn('La captura phone.png es anterior a esta revisión: vuelve a tomarla.',h.report_errors(report,self.s))

    def test_optional_evidence_counts_only_when_valid(self):
        (self.artifacts/'e2e.xml').write_text('<testsuite tests="1"/>')
        suite={'framework':'playwright','runner':'playwright-test','command':['npx','playwright','test'],'testFiles':['e2e/a.spec.ts'],'exitCode':0,'passed':1,'report':'e2e.xml'}
        report=self.report(artifacts=['desk.png','phone.png','e2e.xml'],repeatableE2E=suite,integration='checks.log')
        self.assertEqual(h.report_errors(report,self.s),[])
        for change in ({'exitCode':1},{'passed':0},{'report':'other.xml'}):
            with self.subTest(change=change):self.assertTrue(h.report_errors(dict(report,repeatableE2E=dict(suite,**change)),self.s))

    def test_image_sizes_come_from_the_file(self):
        for data,expected in ((png(412),412),(jpeg(390),390),(jpeg(1440,marker=0xc2),1440),(b'\xff\xd8\xff\xe0\0\x02\xff',None),(b'GIF89a'+b'\0'*30,None),(b'',None)):
            (self.artifacts/'x').write_bytes(data);self.assertEqual(lane.width(self.artifacts/'x'),expected)

    def test_the_full_lane_keeps_its_requirements(self):
        for value in (None,lane.initial(),lane.initial(True)):
            with self.subTest(lane=value and value['name']):
                self.s['lane']=value;self.assertFalse(lane.fast(self.s))
                errors=' '.join(h.report_errors(self.report(),self.s))
                for text in ('migraciones','Falta evidencia de integración/E2E','E2E repetibles'):self.assertIn(text,errors)
                self.assertNotIn('captures',errors);self.assertNotIn('opcional',errors)
                self.assertEqual(h.report_errors({'version':'v1','status':'fail','findings':[{'id':'QA-1'}]},self.s),[])

    def test_template_depends_on_the_lane_and_escalating_gives_the_full_one(self):
        def template():
            with patch('builtins.print') as out:h.qa_template(self.s)
            return Path(out.call_args.args[0])
        short=template();value=json.loads(short.read_text())
        self.assertEqual((short.name,value['version'],[v['id'] for v in value['criteria']],value['captures']),('qa-report-v1-fast.json','v1',['AC-1','AC-2'],{'desktop':[],'phone':[]}))
        self.assertNotIn('repeatableE2E',value);self.assertTrue(h.report_errors(dict(value,status='pass'),self.s))
        self.assertEqual(h.brief(self.s)['qaReportTemplate'],'harness/qa-report-fast.example.json')
        lane.escalate(self.ctx,self.s,'full','Hay más pantallas afectadas');full=template()
        self.assertEqual((full.name,self.s['stage'],self.s['qaVersion']),('qa-report-v1.json','qa','v1'));self.assertIn('repeatableE2E',json.loads(full.read_text()))
        self.assertEqual(h.brief(self.s)['qaReportTemplate'],'harness/qa-report.example.json')
        self.assertTrue(h.report_errors(self.report(),self.s))

    def test_starting_qa_says_the_lane_and_dates_the_review(self):
        self.s.update(stage='ready_for_qa',checkedVersion=h.job_fingerprint(self.s))
        with patch.object(h,'preview_valid'),patch('builtins.print') as out:h.qa_start(self.s)
        self.assertEqual(out.call_args.args,('Carril:','rápido'));self.assertAlmostEqual(self.s['qaStartedAt'],h.time.time(),delta=60)


CALL='> GET /orders?day=1 HTTP/1.1\n> Host: 127.0.0.1\n> Authorization: [oculto]\n\n< HTTP/1.1 200\n< Content-Type: application/json\n\n{"id":1,"token":null}\n'


class ApiReportTests(ReviewFixture):
    """Only the backend changed: real calls take the place of the screens."""

    def setUp(self):
        super().setUp();self.s['lane']=fast(sides=['backend']);h.save(self.s,'fixture')
        (h.jobdir(self.s['id'])/'secrets.json').write_text(json.dumps({'password':'clone-pass-9'}))

    def files(self,**changes):
        texts=dict({'one.txt':CALL,'empty.txt':CALL.replace('day=1','day=x').replace('HTTP/1.1 200','HTTP/1.1 400'),'other.txt':CALL.replace('HTTP/1.1 200','HTTP/1.1 403'),'server.log':'GET /orders 200\n'},**changes)
        for name,text in texts.items():(self.artifacts/name).write_text(text)
        (self.artifacts/'screen.png').write_bytes(png(1280))

    def case(self,kind,status,evidence,path='/orders?day=1',method='GET'):return {'kind':kind,'method':method,'path':path,'status':status,'evidence':evidence}

    def report(self,api=None,**changes):
        value={'cases':[self.case('requested',200,'one.txt'),self.case('invalid',400,'empty.txt','/orders?day=x'),self.case('forbidden',403,'other.txt')],'serverLog':'server.log','withoutScreens':'No screen reads this figure yet'}
        return dict({'version':'v1','status':'pass','findings':[],'criteria':[{'id':v,'status':'pass','evidence':'one.txt'} for v in ('AC-1','AC-2')],
                     'artifacts':['one.txt','empty.txt','other.txt','server.log','screen.png'],'api':dict(value,**(api or {}))},**changes)

    def test_real_calls_are_enough_when_only_the_backend_changed(self):
        self.files();self.assertEqual(h.report_errors(self.report(),self.s),[])
        self.assertEqual(self.submit(self.report())['stage'],'awaiting_human_approval')

    def test_the_controller_chooses_the_form_not_the_agent(self):
        self.files();screens=super().report()
        self.assertTrue(any('Falta en api.cases' in v for v in h.report_errors(screens,self.s)))
        for sides in (['interface'],['interface','backend'],None):
            with self.subTest(sides=sides):
                self.s['lane']=fast(sides=sides);errors=' '.join(h.report_errors(self.report(),self.s))
                for text in ('Chrome visible','captures.desktop','captures.phone','Playwright MCP'):self.assertIn(text,errors)
                self.assertEqual(h.report_errors(screens,self.s),[])
        # With both sides the calls are optional, but what is declared has to be real.
        both=dict(screens,artifacts=screens['artifacts']+['one.txt'],api={'cases':[self.case('requested',200,'one.txt')]});self.assertEqual(h.report_errors(both,self.s),[])
        self.assertTrue(h.report_errors(dict(both,api={'cases':[self.case('requested',204,'one.txt')]}),self.s))

    def test_each_missing_or_invented_piece_is_rejected(self):
        cases=self.report()['api']['cases']
        for name,api,message in (
            ('nothing',{'cases':[]},'(kind: requested)'),('without the invalid case',{'cases':[cases[0],cases[2]]},'(kind: invalid)'),('without another role',{'cases':cases[:2]},'api.withoutPermissions'),
            ('an open door',{'cases':cases[:2]+[self.case('forbidden',200,'other.txt')]},'debe terminar rechazado'),('another status',{'cases':[self.case('requested',201,'one.txt')]+cases[1:]},'reales'),
            ('another path',{'cases':[self.case('requested',200,'one.txt','/orders')]+cases[1:]},'reales'),('another method',{'cases':[self.case('requested',200,'one.txt',method='POST')]+cases[1:]},'reales'),
            ('the same file',{'cases':[cases[0],self.case('invalid',200,'one.txt'),cases[2]]},'se repite'),('missing file',{'cases':[self.case('requested',200,'gone.txt')]+cases[1:]},'gone.txt debe existir'),
            ('incomplete case',{'cases':[{'kind':'requested'}]+cases[1:]},'declara kind'),('not a case',{'cases':['one.txt']+cases[1:]},'declara kind'),('strange evidence',{'cases':[self.case('requested',200,['one.txt'])]+cases[1:]},'debe existir'),
            ('no server log',{'serverLog':''},'El registro del servidor'),('no word about screens',{'withoutScreens':' '},'api.withoutScreens'),('screen in a hidden browser',{'screens':['screen.png']},'Chrome visible'),
        ):
            with self.subTest(case=name):
                self.files();errors=h.report_errors(self.report(api),self.s);self.assertTrue(any(message in v for v in errors),errors)
                with self.assertRaises(h.Blocked):self.submit(self.report(api))
        self.assertEqual(h.report_errors(self.report({'cases':cases[:2],'withoutPermissions':'Public catalogue'}),self.s),[])
        self.assertEqual(h.report_errors(self.report({'screens':['screen.png'],'withoutScreens':''},browser='chrome',headed=True),self.s),[])
        self.assertTrue(any('PNG o JPEG' in v for v in h.report_errors(self.report({'screens':['one.txt']},browser='chrome',headed=True),self.s)))

    def test_evidence_belongs_to_this_review_and_says_something(self):
        self.files();self.s['qaStartedAt']=h.time.time();old=self.s['qaStartedAt']-60;os.utime(self.artifacts/'one.txt',(old,old))
        self.assertIn('La evidencia one.txt es anterior a esta revisión: vuelve a tomarla.',h.report_errors(self.report(),self.s))
        self.files(**{'server.log':' \n'});self.assertTrue(any('server.log está vacía' in v for v in h.report_errors(self.report(),self.s)))

    def test_no_credential_stays_in_the_evidence(self):
        for text in ('> Authorization: Bearer abcdefgh12345678','> authorization: Basic dXNlcjpwYXNz','< Set-Cookie: session=abc; Path=/','> Cookie: a=b','{"accessToken":"abcd1234"}','{"password": "Secret1"}',
                     'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.x','?api_key=abcdef','x clone-pass-9 x'):
            for name in ('one.txt','server.log'):
                with self.subTest(text=text,file=name):
                    self.files();(self.artifacts/name).write_text((self.artifacts/name).read_text()+text+'\n');errors=h.report_errors(self.report(),self.s)
                    self.assertTrue(any(name+' contiene una credencial' in v for v in errors),errors);self.assertFalse(any('clone-pass-9' in v or 'abcd1234' in v for v in errors))
        self.files();hidden='> Authorization: Bearer [oculto]\n> Cookie: [oculto]\n{"token":"[oculto]","tokens":3,"password":null}\n';(self.artifacts/'one.txt').write_text(CALL+hidden)
        self.assertEqual(h.report_errors(self.report(),self.s),[])

    def test_its_own_template_starts_invalid(self):
        with patch('builtins.print') as out:h.qa_template(self.s)
        path=Path(out.call_args.args[0]);value=json.loads(path.read_text())
        self.assertEqual((path.name,[v['kind'] for v in value['api']['cases']],[v['id'] for v in value['criteria']]),('qa-report-v1-fast-api.json',['requested','invalid','forbidden'],['AC-1','AC-2']))
        for field in ('captures','browser','repeatableE2E'):self.assertNotIn(field,value)
        self.assertTrue(h.report_errors(dict(value,status='pass'),self.s))


class EscalationTests(ReviewFixture):
    def test_command_line_only_goes_up_and_needs_a_reason(self):
        def cli(*args):
            with patch.object(sys,'argv',['harness.py','lane',self.s['id'],*args]),patch('builtins.print') as out:h.main()
            return json.loads(out.call_args.args[0])
        for args in (('fast','quiero rápido'),('pending','quiero rápido'),('full',' ')):
            with self.subTest(args=args),self.assertRaises(h.Blocked):cli(*args)
        self.assertEqual(h.load(self.s['id'])['lane']['name'],'fast')
        value=cli('full','También cambia\n  el menú.')
        self.assertEqual(value['lane']['reasons'],['Lo pidió quien coordina o revisa el trabajo: También cambia el menú.'])
        self.assertEqual(h.load(self.s['id'])['lane']['name'],'full')
        self.assertEqual(cli('full','Otra vez')['lane']['reasons'],value['lane']['reasons'])

    def test_every_open_stage_can_go_up_keeping_its_resources(self):
        kept={'worktree':self.s['worktree'],'container':'local-only','receipts':{'frontend':{'status':'passed'}},'cycles':0}
        for stage in ('implementing','ready_for_qa','qa','blocked','paused','checking'):
            with self.subTest(stage=stage):
                self.s.update(kept,stage=stage,lane=lane.initial());lane.escalate(self.ctx,self.s,'full','Motivo')
                self.assertEqual((self.s['stage'],self.s['lane']['name']),(stage,'full'));self.assertEqual({k:self.s[k] for k in kept},kept)

    def test_a_bounded_pass_does_not_certify_the_full_lane(self):
        self.submit(self.report());self.s['reviewRequest']={'version':'v1','token':'0'*8}
        lane.escalate(self.ctx,self.s,'full','Falta revisar otra pantalla')
        self.assertEqual(self.s['stage'],'ready_for_qa')
        for key in ('qa','approvedCandidate','reviewRequest','userConsent'):self.assertNotIn(key,self.s)

    def test_after_the_approval_the_way_back_is_feedback(self):
        for stage in ('documenting','awaiting_ci','blocked','completed'):
            with self.subTest(stage=stage):
                self.s.update(stage=stage,approval={'version':'v1'},lane=fast())
                with self.assertRaisesRegex(h.Blocked,'usa feedback'):lane.escalate(self.ctx,self.s,'full','Motivo')
        self.s['stage']='documenting';h.feedback(self.s,'Falta algo');lane.escalate(self.ctx,self.s,'full','Motivo');self.assertEqual(self.s['lane']['name'],'full')

    def test_old_jobs_already_are_full(self):
        del self.s['lane'];lane.escalate(self.ctx,self.s,'full','Motivo');self.assertNotIn('lane',self.s)

    def test_a_serious_finding_escalates_at_once(self):
        for severity in ('alta','Crítica','BLOQUEANTE','high'):
            for status in ('fail','blocked'):
                with self.subTest(severity=severity,status=status):
                    self.s.update(stage='qa',cycles=0,lane=fast(),earlierFindings=[]);value=self.submit(self.rejected(severity,status))
                    self.assertEqual((value['stage'],value['lane']['name']),('implementing' if status=='fail' else 'blocked','full'))
                    self.assertEqual(value['lane']['reasons'],['QA encontró un hallazgo grave.']);self.assertEqual(h.load(self.s['id'])['lane']['name'],'full')

    def test_the_second_rejection_escalates_and_one_minor_one_does_not(self):
        value=self.submit(self.rejected('baja'));self.assertEqual((value['lane']['name'],value['lane']['failedRounds']),('fast',1))
        self.s['stage']='qa';self.submit({'version':'v1','status':'blocked','findings':[]});self.assertEqual(self.s['lane']['name'],'fast')
        self.s['stage']='qa';other=self.rejected('media');other['findings'][0].update(id='QA-2',repeats=[]);value=self.submit(other)
        self.assertEqual((value['lane']['name'],value['lane']['reasons']),('full',['QA rechazó el cambio dos veces.']))

    def test_the_controller_needs_to_know_how_serious_it_is(self):
        for finding in ({'id':'QA-1'},{'severity':'mucha'},{'severity':3},'QA-1'):
            report={'version':'v1','status':'fail','findings':[finding]}
            with self.subTest(finding=finding):self.assertTrue(any('declara severity' in v for v in h.report_errors(report,self.s)))
        self.assertIn('Un fail del carril rápido necesita al menos un hallazgo.',h.report_errors({'version':'v1','status':'fail','findings':[]},self.s))
        self.s['lane']=lane.initial(True);self.submit({'version':'v1','status':'fail','findings':[{'id':'QA-1'}]});self.assertEqual(self.s['lane']['failedRounds'],0)


class ReviewTextTests(unittest.TestCase):
    """The person who approves reads the lane, its reason, the files and what was not repeated."""

    def setUp(self):
        self.fx=conversation.ConversationTests();self.fx.setUp();self.s,self.ctx=self.fx.s,self.fx.ctx
        self.s.update(lane=fast(changedFiles={'web':['src/Lista.tsx','src/Lista.css']},fileCount=2),receipts={'backend':{'status':'not_repeated','bases':{'main':'a'*40}}})

    def tearDown(self):self.fx.tearDown()

    def test_chat_review_states_everything(self):
        value=self.fx.request()
        self.assertEqual(value['summary'],'Carril rápido. Solo cambia la interfaz: 12 líneas de producto en 1 archivo (máximo 150), sin migraciones ni zonas sensibles.\n'
                         'Archivos cambiados (2):\n- web/src/Lista.tsx\n- web/src/Lista.css\n'
                         'Comprobaciones que no se repitieron, porque sus archivos son iguales a los de la base: backend (aaaaaaaaaaaa).')
        self.assertEqual((value['lane']['name'],value['notRepeatedChecks']),('fast',[{'id':'backend','bases':{'main':'a'*40}}]))
        self.assertRegex(value['code'],r'^APROBAR [a-f0-9]{8}$')

    def test_two_repositories_say_which_one_is_merged_first(self):
        cfg=dict(h.config(),services=[{'name':'api','command':['true'],'healthPath':'/'},{'name':'site','repo':'web','command':['true'],'healthPath':'/'}],previewService='site')
        note='\nFusiona primero el PR de main y después el de web: la interfaz usa lo que sirve el backend.';self.s['lane']=fast(sides=['interface','backend'],changedFiles={'web':['src/a.tsx'],'main':['src/a.ts']},fileCount=2)
        with patch.object(self.ctx,'config',return_value=cfg),patch.object(self.ctx,'repositories_module') as repositories:
            repositories.return_value.primary.return_value='main';self.s['publication']={'repos':{}};self.assertTrue(lane.summary(self.ctx,self.s).endswith(note))
            self.s['lane']['changedFiles'].pop('main');self.assertNotIn('Fusiona',lane.summary(self.ctx,self.s))
            self.s['lane']['changedFiles']['main']=['src/a.ts'];self.s.pop('publication');self.assertNotIn('Fusiona',lane.summary(self.ctx,self.s))

    def test_terminal_approval_reads_the_same(self):
        with patch('sys.stdin.isatty',return_value=True),patch('builtins.input',return_value='APROBAR '+self.s['id']),patch('builtins.print') as out:h.approve(self.s,'version')
        self.assertEqual(out.call_args_list[0].args[0],lane.summary(self.ctx,self.s))

    def test_full_and_old_jobs_and_long_lists(self):
        value=lane.initial(True);value.update(changedFiles={'main':[f'src/{n}.ts' for n in range(60)]},fileCount=75);self.s.update(lane=value,receipts={})
        text=self.fx.request()['summary'];self.assertTrue(text.startswith('Carril completo. Lo pidió el usuario.\nArchivos cambiados (75):\n- src/0.ts'));self.assertTrue(text.endswith('- src/19.ts\n- y 55 más'))
        self.s['lane']=dict(lane.initial(),at=1,lines=0,files=0,changedFiles={'main':['docs/a.md']},fileCount=1)
        self.assertEqual(lane.summary(self.ctx,self.s),'Carril completo. El cambio no toca archivos de producto.\nArchivos cambiados (1):\n- docs/a.md')
        del self.s['lane'];self.assertEqual(lane.summary(self.ctx,self.s),'Carril completo. Trabajo anterior al carril rápido.')


class PullRequestTests(unittest.TestCase):
    def setUp(self):
        self.fx=publication.PublicationTests();self.fx.setUp();self.s=self.fx.s
        for name in ('back','front'):self.fx.pub.commit(h.CoreContext(),self.s,name)

    def tearDown(self):self.fx.tearDown()

    def body(self):
        github=h.runtime_module('github');commands=[];real=h.run
        self.s['publication']['repos']['front']['github']={'repository':'owner/repo','base':'main'}
        (h.jobdir(self.s['id'])/'publication/front').mkdir(parents=True,exist_ok=True)
        def run(argv,**kwargs):return commands.append(argv) if argv[0]=='gh' else real(argv,**kwargs)
        with patch.object(github,'pages',side_effect=lambda *_:[{'number':7}] if commands else []),patch.object(github,'validate_pr'),patch.object(h,'run',side_effect=run),\
             patch.object(github,'api',return_value={'number':7,'html_url':'https://example.invalid/7'}):github.ensure_pr(h.CoreContext(),self.s,'front')
        return Path(commands[0][commands[0].index('--body-file')+1]).read_text()

    def test_fast_lane_is_stated_with_what_was_not_repeated(self):
        self.s.update(lane=fast(changedFiles={'back':['src/private/plan.txt']}),receipts={'backend':{'status':'not_repeated','bases':{'back':'b'*40}}})
        text=self.body()
        for expected in ('Carril rápido. Solo cambia la interfaz','backend (bbbbbbbbbbbb)','QA acotado','sin cambios de documentación'):self.assertIn(expected,text)
        self.assertNotIn('documentación actualizada',text);self.assertNotIn('plan.txt',text)

    def test_the_api_review_is_stated_as_what_it_was(self):
        self.s['lane']=fast(sides=['backend'],changedFiles={'back':['src/a.ts']});text=self.body()
        for expected in ('Carril rápido. Solo cambia el backend','QA acotado a la API cambiada, con llamadas reales al backend'):self.assertIn(expected,text)
        self.assertNotIn('pantallas',text)

    def test_documentation_is_only_claimed_when_it_changed(self):
        self.s['lane']=fast()
        # The documenter keeps docs/; the implementer updates a document outside it, such as DESIGN.md.
        for path in ('docs/guide.md','DESIGN.md'):
            with self.subTest(path=path):
                document=self.fx.web/path;document.parent.mkdir(exist_ok=True);document.write_text('New behaviour');self.fx.refreeze()
                for name in ('back','front'):self.fx.pub.commit(h.CoreContext(),self.s,name)
                self.assertIn('documentación actualizada',self.body());document.unlink()

    def test_full_lane_gives_generic_reasons_without_anyones_words(self):
        value=lane.initial();lane.raised(value,lane.evaluate([{'repo':'back','path':'src/pagos/plan.ts','added':900,'deleted':0,'mode':'100644'}],
                                      {'repo':'front','cwd':'','paths':[('front','')],'excluded':[],'backends':[],'limit':150,'sensitive':[],'migrations':[],'tests':[],'blocked':None})['reasons'])
        lane.raised(value,[lane.reason('requested','Lo pidió quien coordina o revisa el trabajo','El cliente ACME lo exige')]);self.s['lane']=value
        text=self.body();self.assertIn('Carril completo. Cambia archivos que no son código de la interfaz ni del backend. Cambia 900 líneas de producto y el máximo es 150. Toca pagos. Lo pidió quien coordina o revisa el trabajo.',text)
        self.assertIn('Validación local aprobada por QA y revisión humana; documentación actualizada.',text)
        for private in ('plan.ts','ACME','pagos/'):self.assertNotIn(private,text)
        self.s.pop('lane');self.assertIn('\n\nCarril completo. Trabajo anterior al carril rápido.\n\n',self.body())


if __name__=='__main__':unittest.main()
