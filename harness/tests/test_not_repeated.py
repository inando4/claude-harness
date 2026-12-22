"""Checks whose inputs match the base are not run, never pass, and come back with any doubt."""
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import unittest
from unittest.mock import patch
import test_synchronization as synchronization
import test_verification as verification
h=verification.h
BUNDLE=Path(__file__).resolve().parents[1]


class NotRepeatedTests(unittest.TestCase):
    """The two-repository verification fixture, with a committed base for each repository."""

    def setUp(self):
        self.fixture=verification.VerificationTests();self.fixture.setUp()
        self.root,self.front,self.s=self.fixture.root,self.fixture.front,self.fixture.s
        self.git(self.front,'config','user.email','test@example.invalid');self.git(self.front,'config','user.name','Test')
        self.git(self.front,'add','.');self.git(self.front,'commit','-qm','Base')
        self.git(self.root,'add','-A');self.git(self.root,'commit','-qm','Base')
        for name in ('metrics.py','qa-report.example.json'):shutil.copy2(BUNDLE/name,self.root/'harness'/name)
        self.s['repositories']={'main':{'base':self.head(self.root)},'front':{'base':self.head(self.front)}}
        self.module=h.verification_module();self.ctx=h.CoreContext()

    def tearDown(self):self.fixture.tearDown()

    def git(self,tree,*args):return subprocess.run(['git',*args],cwd=tree,check=True,capture_output=True,text=True).stdout.strip()
    def head(self,tree):return self.git(tree,'rev-parse','HEAD')
    def write(self,cfg):self.fixture.fixture.write_config(cfg)
    def ran(self):return [(p/'target/count').read_text() if (p/'target/count').exists() else None for p in (self.root,self.front)]
    def status(self,name='backend'):return self.s['receipts'][name]['status']

    def checks(self,force=False):
        self.s['forceVerification']=force
        h.begin_attempt(self.s,'test')
        try:return h.adapter_call('checks',self.s)
        finally:h.end_attempt(self.s);self.s.pop('forceVerification')

    def test_only_the_changed_side_runs_and_the_other_is_stated_not_passed(self):
        (self.front/'src/app.js').write_text('visible change')
        summary=self.checks()
        self.assertEqual(self.ran(),[None,'1']);self.assertEqual(list(summary),['frontend'])
        self.assertEqual(self.s['receipts']['backend'],{'status':'not_repeated','bases':{'main':self.head(self.root)},
                         'definition':self.module.digest(h.config()['checks'][0]),'attempt':1})
        self.assertEqual([(v['id'],v['status']) for v in self.s['steps']],
                         [('backend','not_repeated'),('frontend','running'),('frontend','passed')])
        self.assertIn(self.head(self.root)[:12],self.s['steps'][0]['reason'])
        self.module.validate_receipts(self.ctx,self.s)
        value=h.brief(self.s)
        self.assertEqual(value['checks']['backend'],{'status':'not_repeated','summary':None,'attempt':1})
        self.assertEqual(value['notRepeatedChecks'],[{'id':'backend','bases':{'main':self.head(self.root)}}])
        row=h.runtime_module('metrics').summarize(self.ctx,self.s)['attempts'][-1]
        self.assertEqual((row['executed'],row['notRepeated']),(['frontend'],['backend']))
        # Repeating verify keeps both answers without running anything.
        self.checks();self.assertEqual(self.ran(),[None,'1']);self.assertEqual(self.status(),'not_repeated')

    def test_template_and_setup_record_state_what_was_not_repeated(self):
        self.checks();self.s.update(stage='qa',qaVersion='v1')
        with patch('builtins.print') as out:h.qa_template(self.s)
        report=json.loads(Path(out.call_args.args[0]).read_text())
        self.assertEqual([v['id'] for v in report['notRepeatedChecks']],['backend','frontend'])
        h.atomic(h.STORE/'setup.json',{'configSha256':h.sha(self.root/'harness/config.json')})
        h.setup_module().record_runtime(self.ctx,self.s)
        self.assertEqual(json.loads((h.STORE/'setup.json').read_text())['runtimeValidation']['notRepeated'],['backend','frontend'])

    def test_every_kind_of_input_change_runs_the_check(self):
        app=self.root/'src/main/app.txt'
        def hidden():app.write_text('hidden');self.git(self.root,'update-index','--assume-unchanged','src/main/app.txt')
        def staged():app.write_text('staged');self.git(self.root,'add','.')
        def committed():app.write_text('committed');self.git(self.root,'commit','-qam','Local commit')
        def nested():subprocess.run(['git','init','-q',str(self.root/'vendored')],check=True);(self.root/'vendored/code').write_text('x')
        def ignored():(self.root/'.gitignore').write_text((self.root/'.gitignore').read_text()+'extra\n')
        base=self.head(self.root);self.checks();self.assertEqual(self.status(),'not_repeated')
        covered=lambda:self.module.untouched(self.ctx,self.s,h.config()['checks'][0],'checks')
        for name,change in {'edited':lambda:app.write_text('new'),'untracked':lambda:(self.root/'src/new file.txt').write_text('new'),
                            'deleted':app.unlink,'git rm':lambda:self.git(self.root,'rm','-q','src/main/app.txt'),
                            'mode':lambda:app.chmod(0o755),'link':lambda:(self.root/'src/link').symlink_to('main/app.txt'),
                            'hidden from git diff':hidden,'staged':staged,'committed':committed,'nested repository':nested,'ignore rules':ignored}.items():
            with self.subTest(change=name):
                self.assertTrue(covered())
                change();self.assertIsNone(covered())
                with self.assertRaisesRegex(h.Blocked,'no se repitió y sus entradas ya no son iguales'):self.module.validate_receipts(self.ctx,self.s)
                self.git(self.root,'update-index','--no-assume-unchanged',*(['src/main/app.txt'] if name=='hidden from git diff' else []))
                self.git(self.root,'reset','-q','--hard',base);self.git(self.root,'clean','-qffd','-e','harness','-e','.harness')
        app.write_text('new');self.checks();self.assertEqual(self.status(),'passed')
        self.assertEqual(next(v['reason'] for v in self.s['steps'] if v['id']=='backend'),'cambiaron sus entradas respecto de la base')

    def test_declared_exclusions_documentation_and_controller_files_do_not_count(self):
        for path in ('docs/readme.md','specs/feature.md','e2e/new.js','harness/other.py','CLAUDE.md'):
            target=self.root/path;target.parent.mkdir(exist_ok=True);target.write_text('changed')
        self.checks();self.assertEqual(self.ran(),[None,None])

    def test_force_runs_everything_and_its_evidence_is_reused_afterwards(self):
        self.checks();self.assertEqual(self.ran(),[None,None])
        self.checks(force=True);self.assertEqual(self.ran(),['1','1']);self.assertEqual(self.status(),'passed')
        self.checks();self.assertEqual(self.ran(),['1','1']);self.assertEqual(self.status(),'passed')

    def test_going_back_to_the_base_does_not_keep_the_report_of_another_version(self):
        (self.root/'src/main/app.txt').write_text('first idea');self.checks();self.assertEqual(self.ran(),['1',None])
        self.git(self.root,'checkout','-q','--','src/main/app.txt');self.checks()
        self.assertEqual(self.status(),'not_repeated');self.assertFalse((self.root/'target/junit.xml').exists())

    def test_incomplete_declarations_always_run(self):
        original=h.config()
        for name,edit in {'without inputs':lambda s:s.pop('inputs'),'unknown database use':lambda s:s.pop('usesDatabase'),
                          'live database':lambda s:s.update(usesDatabase=True),'not reusable':lambda s:s.update(cache=False),
                          'its output is used':lambda s:s.update(outputs=['target/junit.xml'])}.items():
            with self.subTest(step=name):
                cfg=json.loads(json.dumps(original));edit(cfg['checks'][0]);self.write(cfg);self.s['receipts']={}
                self.checks();self.assertEqual(self.status(),'passed')
        cfg=json.loads(json.dumps(original));cfg['checks'][1]['dependsOn']=['backend'];self.write(cfg);self.s['receipts']={}
        self.checks();self.assertEqual((self.status(),self.status('frontend')),('passed','not_repeated'))

    def test_a_changed_dependency_runs_its_dependents(self):
        cfg=h.config();install={'id':'install','repo':'front','command':[sys.executable,'-c','pass'],'cache':True,'usesDatabase':False,
                                'inputs':[{'repo':'front','exclude':['src/**']}]}
        cfg['setup']=[install];cfg['checks'][1].update(dependsOn=['install'],inputs=[{'repo':'front','exclude':['e2e/**','lock.json']}])
        self.write(cfg);self.checks()
        # Setup always runs: later steps need what it installs.
        self.assertEqual((self.status('install'),self.status('frontend')),('passed','not_repeated'))
        (self.front/'lock.json').write_text('{}');self.checks();self.assertEqual(self.status('frontend'),'passed')

    def test_setup_and_build_are_never_left_out(self):
        cfg=h.config();step=dict(cfg['checks'].pop(0),reports=[]);cfg['testReports'].pop('backend')
        for phase in ('setup','build'):
            with self.subTest(phase=phase):
                self.write(dict(cfg,**{phase:[step]}));self.s['receipts']={};self.checks();self.assertEqual(self.status(),'passed')

    def test_unknown_or_unreadable_base_runs_the_check(self):
        for value in (None,'0'*40):
            with self.subTest(base=value):
                self.s['repositories']['main']['base']=value;self.s['receipts']={}
                self.checks();self.assertEqual(self.status(),'passed')

    def test_a_moved_base_is_compared_again(self):
        self.checks();recorded=self.head(self.root)
        (self.root/'docs/readme.md').write_text('upstream docs');self.git(self.root,'commit','-qam','Docs')
        self.s['repositories']['main']['base']=self.head(self.root)
        self.module.validate_receipts(self.ctx,self.s)  # Same inputs at the new base: the record stays as it was.
        self.assertEqual(self.s['receipts']['backend']['bases'],{'main':recorded})
        (self.root/'src/main/app.txt').write_text('upstream code');self.git(self.root,'commit','-qam','Code')
        with self.assertRaisesRegex(h.Blocked,'Resultado invalidado: backend'):self.module.validate_receipts(self.ctx,self.s)
        self.s['repositories']['main']['base']=self.head(self.root)
        self.checks();self.assertEqual(self.s['receipts']['backend']['bases'],{'main':self.head(self.root)})

    def test_a_changed_definition_is_not_covered_by_the_record(self):
        self.checks();cfg=h.config();cfg['checks'][0]['command'][-1]+='\n# stricter';self.write(cfg)
        with self.assertRaisesRegex(h.Blocked,'Resultado invalidado: backend'):self.module.validate_receipts(self.ctx,self.s)

    def test_line_counts_cover_what_git_diff_would_not_list(self):
        (self.front/'src/app.js').write_text('one\ntwo\n');(self.front/'src/new.js').write_text('a\nb\nc')
        (self.front/'e2e/test.js').unlink();(self.front/'src/logo.png').write_bytes(b'\x89PNG\0\0')
        rows={v['path']:(v['added'],v['deleted'],v['mode']) for v in h.repositories_module().changes(self.ctx,self.s,'front')}
        self.assertEqual(rows,{'src/app.js':(2,1,'100644'),'src/new.js':(3,0,'100644'),'e2e/test.js':(0,1,'100644'),
                               'src/logo.png':(None,None,'100644')})
        objects=self.git(self.front,'count-objects');h.repositories_module().changes(self.ctx,self.s,'front')
        self.assertEqual(self.git(self.front,'count-objects'),objects)


class PublishedNotRepeatedTests(unittest.TestCase):
    """The same rule on a job that publishes: overlays, upstream changes and approval evidence."""

    def setUp(self):
        self.fx=synchronization.SynchronizationTests();self.fx.setUp()
        self.s,self.ctx=self.fx.s,self.fx.ctx;self.root,self.back,self.web=self.fx.fx.root,self.fx.fx.back,self.fx.fx.web
        cfg=h.config();cfg.update(checks=[],testReports={})
        for repo,name,ignored in (('back','backend','target'),('front','frontend','node_modules')):
            script=f"from pathlib import Path\nPath('{ignored}').mkdir(exist_ok=True)\nPath('{ignored}/junit.xml').write_text('<testsuite tests=\"1\"/>')"
            cfg['checks'].append({'id':name,'repo':repo,'command':[sys.executable,'-c',script],'cache':True,'usesDatabase':False,
                                  'reports':[name],'inputs':[{'repo':repo,'exclude':['e2e/**']}]})
            cfg['testReports'][name]={'repo':repo,'glob':ignored+'/junit.xml'}
        self.fx.fx.fixture.write_config(cfg)
        (self.back/'src/main/app.txt').write_text('initial');self.checks=lambda:NotRepeatedTests.checks(self)

    def tearDown(self):self.fx.tearDown()

    def changes(self,name='back'):return [v['path'] for v in h.repositories_module().changes(self.ctx,self.s,name)]

    def test_controller_overlays_are_not_changes_but_edits_to_them_are(self):
        self.assertEqual(self.changes(),['e2e/test.js']);self.assertEqual(self.changes('front'),['app.txt'])
        ignore=self.back/'.gitignore';ignore.write_text('generated/\n'+ignore.read_text())
        self.assertEqual(self.changes(),['.gitignore','e2e/test.js'])

    def test_after_an_upstream_change_the_new_base_is_the_reference(self):
        self.checks();self.assertEqual(self.s['receipts']['backend']['status'],'not_repeated')
        new=self.fx.advance('back','src/main/remote.txt','remote backend')
        self.assertEqual(self.fx.mod.sync(self.ctx,self.s)['status'],'integrated')
        self.assertEqual(h.brief(self.s)['bases']['back'],new)
        self.checks();self.assertEqual(self.s['receipts']['backend'],dict(self.s['receipts']['backend'],status='not_repeated',bases={'back':new}))
        self.assertEqual(self.s['receipts']['frontend']['status'],'passed')

    def test_approval_evidence_accepts_the_record_and_detects_its_alteration(self):
        self.checks();self.s.update(qa={'status':'pass'},approval={'version':'v'},approvedCandidate='v')
        h.atomic(h.jobdir(self.s['id'])/'qa.json',self.s['qa'])
        evidence=self.fx.fx.pub.evidence(self.ctx,self.s)
        self.s['receipts']['backend']['bases']={'back':'other'}
        self.assertNotEqual(self.fx.fx.pub.evidence(self.ctx,self.s),evidence)
        self.s['receipts']['backend']['bases']={}
        with self.assertRaisesRegex(h.Blocked,'no repetida'):self.fx.fx.pub.evidence(self.ctx,self.s)


class ColdPreviewTests(unittest.TestCase):
    """Skipping a suite leaves its preview to compile: more time to start, no mercy for a broken one."""

    def setUp(self):
        self.fixture=verification.VerificationTests();self.fixture.setUp()
        self.s=self.fixture.s;self.process={'pid':1,'start':'1','log':'preview.log'};self.service={'name':'api','port':1}
        cfg=h.config();cfg['previewTimeoutSeconds']=5;self.fixture.fixture.write_config(cfg)

    def tearDown(self):self.fixture.tearDown()

    def wait(self,cold,listens=None,healthy=None,dies=None):
        """Simulated clock: the second the port opens, the service answers or the process dies."""
        clock=[0]
        def health(*_):
            if dies is not None and clock[0]>=dies:raise h.Blocked('Servicio detenido: api')
            return healthy is not None and clock[0]>=healthy
        with patch.object(h,'health_ok',side_effect=health),patch.object(h,'group_owns_listener',side_effect=lambda *_:listens is not None and clock[0]>=listens),\
             patch.object(h.time,'sleep',side_effect=lambda seconds:clock.__setitem__(0,clock[0]+seconds)):
            try:h.wait_healthy(self.s,self.service,self.process,cold)
            except h.Blocked as error:return clock[0],str(error)
        return clock[0],None

    def test_only_a_cold_service_may_take_longer_to_listen(self):
        self.assertEqual(self.wait(True,listens=200,healthy=203),(203,None))
        self.assertEqual(self.wait(False,listens=3,healthy=4),(4,None))
        self.assertIn('no quedó saludable: api. Log: preview.log',self.wait(False,listens=200,healthy=203)[1])

    def test_a_service_that_really_fails_is_not_hidden(self):
        seconds,error=self.wait(True,listens=40);self.assertEqual(seconds,45);self.assertIn('arranque en frío',error)
        self.assertEqual(self.wait(True,dies=30),(30,'Servicio detenido: api'))
        seconds,error=self.wait(True);self.assertEqual(seconds,h.COLD_START_SECONDS+5);self.assertTrue(error)

    def test_real_service_that_compiles_first_starts_only_when_its_suite_was_not_repeated(self):
        with socket.socket() as probe:probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
        cfg=h.config();cfg['previewTimeoutSeconds']=1
        cfg['services']=[{'name':'web','command':[sys.executable,'-c','import http.server,time;time.sleep(2);http.server.ThreadingHTTPServer(("127.0.0.1",'+str(port)+
                          '),http.server.SimpleHTTPRequestHandler).serve_forever()'],'healthPath':'/'}]
        self.fixture.fixture.write_config(cfg);self.s.update(ports={'web':port},migrationAfter='none')
        h.begin_attempt(self.s,'preview')
        with self.assertRaisesRegex(h.Blocked,'no quedó saludable'):h.preview(self.s)
        self.s['receipts']={'other':{'status':'not_repeated','bases':{'front':'x'}}}
        self.assertFalse(h.verification_module().cold(h.CoreContext(),self.s,cfg['services'][0]))
        self.s['receipts']={'backend':{'status':'not_repeated','bases':{'main':'x'}}}
        try:
            h.preview(self.s);self.assertIn('en frío',self.s['steps'][-1]['reason'])
        finally:h.stop_preview(self.s)


if __name__=='__main__':unittest.main()
