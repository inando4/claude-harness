"""Correction rounds: what waits for the end, what QA may keep, and every doubt that brings it back."""
import json
import sys
import unittest
from unittest.mock import patch
import test_not_repeated as base
h=base.h

# Counts its runs, breaks when the sources say so, and once when a file outside Git asks for it.
SCRIPT="""from pathlib import Path
p=Path('target');p.mkdir(exist_ok=True)
c=p/'count';c.write_text(str(int(c.read_text())+1 if c.exists() else 1))
flaky=p/'flaky'
if flaky.exists():flaky.unlink();raise SystemExit(3)
if any('broken' in v.read_text() for v in Path('src').rglob('*') if v.is_file()):raise SystemExit(2)
(p/'junit.xml').write_text('<testsuite tests="1"/>')
"""


class Rounds(unittest.TestCase):
    """Real repositories, commands and reports; only the services and the graph are left out."""

    def setUp(self):
        self.fx=base.NotRepeatedTests();self.fx.setUp()
        self.root,self.front,self.s,self.ctx,self.module=self.fx.root,self.fx.front,self.fx.s,self.fx.ctx,self.fx.module
        cfg=h.config()
        for step in cfg['checks']:step['command']=[sys.executable,'-c',SCRIPT]
        self.write(cfg)
        self.app=self.root/'src/main/app.txt';self.web=self.front/'src/app.js'
        (self.root/'specs/feature.md').write_text('# Feature\n\n- AC-1: Server\n- AC-2: Screen\n- AC-3: Both\n')
        self.fx.git(self.root,'commit','-qam','Spec');self.s['repositories']['main']['base']=self.fx.head(self.root)
        self.s.update(specs=['specs/feature.md'],cycles=0)
        self.artifacts=h.jobdir(self.s['id'])/'artifacts';self.artifacts.mkdir(exist_ok=True)
        (self.artifacts/'proof.txt').write_text('proof')
        def valid(s):self.module.validate_receipts(self.ctx,s)
        self.stopped=[];patches=[patch.object(h,'graph'),patch.object(h,'preview'),patch.object(h,'preview_valid',side_effect=valid),
                                 patch.object(h,'stop_preview',side_effect=lambda s:self.stopped.append(s['stage'])),patch('builtins.print')]
        for value in patches:value.start();self.addCleanup(value.stop)

    def tearDown(self):self.fx.tearDown()

    def write(self,cfg):self.fx.write(cfg)
    def status(self,name='backend'):return self.s['receipts'][name]['status']
    def runs(self,tree=None):return int(((tree or self.root)/'target/count').read_text())
    def step(self,name='backend'):return next(v for v in h.config()['checks'] if v['id']==name)

    def change(self,text,web=None):
        self.app.write_text(text)
        if web:self.web.write_text(web)

    def review(self):
        h.verify(self.s);h.qa_start(self.s);return (self.s['qaContext'] or {}).get('reviewPlan')

    def template(self):
        with patch('builtins.print') as out:h.qa_template(self.s)
        return json.loads(open(out.call_args.args[0]).read())

    def report(self,status='pass',covers=None,findings=(),**changes):
        """The generated report, completed as a real review would."""
        value=self.template();covers=covers or {}
        for row in value['criteria']:
            if 'keptFrom' not in row:row.update(status='pass',evidence='Checked '+row['id'],covers=covers.get(row['id'],[]))
        value.update(status=status,findings=list(findings),visualInspection=True,migrationVerified=True,integration='ok',e2e='ok',artifacts=['proof.txt'],
                     exploration={'tool':'playwright-mcp','scenarios':['Main'],'evidence':['proof.txt']},
                     repeatableE2E={'framework':'playwright','runner':'playwright-test','command':['npx'],'testFiles':['a.spec.ts'],'exitCode':0,'passed':1,'report':'proof.txt'})
        return dict(value,**changes)

    def submit(self,value):
        path=self.artifacts/'report.json';path.write_text(json.dumps(value));h.qa_result(self.s,path)

    def reject(self,*repeats,**values):
        """Another defect each time, unless it names the earlier ones with the same cause."""
        name='QA-'+str(len(self.s.get('earlierFindings',[]))+1)
        self.submit(self.report('fail',findings=[{'id':name,'title':'Defect '+name,'criteria':['AC-1'],'repeats':list(repeats)}],**values))


class RepeatedCauseTests(Rounds):
    """The same cause twice stops the corrections until the user chooses."""

    def errors(self,**finding):return h.report_errors(self.report('fail',findings=[dict({'criteria':['AC-1']},**finding)]),self.s)

    def again(self):
        self.change('first');self.review();self.reject()
        self.change('second');self.review();self.reject('QA-1')

    def test_different_defects_never_stop_the_corrections(self):
        for text in ('first','second','third'):
            self.change(text);self.review();self.reject()
        self.assertNotIn('repeatedCause',self.s);self.change('fourth');self.review()
        self.assertEqual([v['id'] for v in h.brief(self.s)['earlierFindings']],['QA-1','QA-2','QA-3'])

    def test_the_same_cause_waits_for_the_user_without_using_a_cycle(self):
        self.again();self.change('third');runs=self.runs()
        self.assertEqual(h.brief(self.s)['repeatedCause'],[{'id':'QA-2','title':'Defect QA-2','criteria':['AC-1'],'repeats':['QA-1']}])
        self.assertIn('repeatedCause',h.public(self.s))
        for action in (h.verify,h.recheck):
            with self.assertRaisesRegex(h.Blocked,'misma causa'):action(self.s)
        self.assertEqual((self.s['cycles'],self.s['stage'],self.runs()),(2,'implementing',runs))
        h.record_decision(self.s,'AC-1: only the closed list counts')
        self.assertNotIn('repeatedCause',h.load(self.s['id']));self.review();self.assertEqual(self.s['stage'],'qa')

    def test_a_cause_found_two_reviews_ago_also_counts(self):
        self.change('first');self.review();self.reject();self.change('second');self.review();self.reject()
        self.change('third');self.review();self.reject('QA-1');self.assertTrue(self.s['repeatedCause'])

    def test_the_first_review_declares_nothing_and_the_next_ones_must(self):
        self.change('first');self.review();self.assertEqual(self.errors(id='QA-1'),[]);self.reject();self.change('second');self.review()
        for finding,text in (({'id':'QA-2'},'debe declarar repeats'),({'id':'QA-2','repeats':'QA-1'},'debe declarar repeats'),
                             ({'id':'QA-2','repeats':['QA-9']},'no existen: QA-9'),({'id':'QA-1','repeats':[]},'ya se usó'),({'repeats':[]},'necesita un id')):
            self.assertIn(text,' '.join(self.errors(**finding)))
        for finding in ({'id':'QA-2','repeats':[]},{'id':'QA-1','repeats':['QA-1']}):self.assertEqual(self.errors(**finding),[])

    def test_a_later_pass_is_not_affected_by_earlier_findings(self):
        self.change('first');self.review();self.reject();self.change('second');self.review();self.submit(self.report())
        self.assertEqual(self.s['stage'],'awaiting_human_approval')


class LastRunTests(Rounds):
    def test_the_suite_runs_at_the_start_and_once_for_the_accepted_version(self):
        self.change('first');self.review();self.assertEqual((self.status(),self.runs()),('passed',1));self.reject()
        for text in ('second','third','fourth'):
            self.change(text);self.review()
            self.assertEqual((self.status(),self.runs()),('deferred',1));self.assertFalse((self.root/'target/junit.xml').exists())
            self.assertNotIn('backend',self.s['tests'])
            self.assertEqual(h.brief(self.s)['deferredChecks'],[{'id':'backend','repos':['main']}])
            self.assertEqual(self.template()['deferredChecks'],[{'id':'backend','repos':['main']}])
            if text!='fourth':self.reject()
        self.submit(self.report())
        self.assertEqual((self.s['stage'],self.status(),self.runs()),('awaiting_human_approval','passed',2))
        self.assertEqual(self.s['tests']['backend']['tests'],1);self.assertEqual(self.s['approvedCandidate'],h.version(self.s))
        self.assertNotIn('finalChecks',self.s);self.assertEqual(h.brief(self.s)['deferredChecks'],[])
        self.assertEqual(self.stopped[-1],'checking')
        rows=h.runtime_module('metrics').summarize(self.ctx,self.s)['attempts']
        self.assertEqual([v['deferred'] for v in rows],[[],['backend'],['backend'],['backend'],[]]);self.assertEqual(rows[-1]['executed'],['backend'])

    def test_a_job_without_corrections_behaves_as_before(self):
        self.change('first');self.review();self.submit(self.report())
        self.assertEqual((self.s['stage'],self.runs(),len(self.s['steps'])),('awaiting_human_approval',1,3))

    def test_nobody_can_approve_what_is_still_owed(self):
        self.change('first');self.review();self.reject();self.change('second');self.review()
        for stage in ('awaiting_human_approval','documenting','blocked','implementing'):
            with self.subTest(stage=stage),self.assertRaisesRegex(h.Blocked,'Falta la pasada completa de backend'):
                self.module.validate_receipts(self.ctx,dict(self.s,stage=stage))
        self.s.update(qa={'status':'pass'},approval={'version':'v'},approvedCandidate='v')
        with self.assertRaisesRegex(h.Blocked,'Evidencia de checks alterada o ausente: backend'):h.publication_module().evidence(self.ctx,self.s)

    def test_a_failure_at_the_end_goes_back_to_implementation_and_the_next_verify_runs_it(self):
        self.change('first');self.review();self.reject();self.change('broken');self.review();cycles=self.s['cycles']
        with self.assertRaises(h.Blocked):self.submit(self.report())
        self.assertEqual((self.s['stage'],self.s['blockedPhase'],self.s['cycles']),('blocked','checks',cycles+1))
        self.change('fixed');h.verify(self.s)
        self.assertEqual((self.s['stage'],self.status(),self.runs()),('ready_for_qa','passed',3));self.assertNotIn('qa',self.s)

    def test_an_unchanged_version_only_repeats_the_suite(self):
        self.change('first');self.review();self.reject();self.change('second');self.review();(self.root/'target/flaky').write_text('')
        with self.assertRaises(h.Blocked):self.submit(self.report())
        h.verify(self.s);self.assertEqual((self.s['stage'],self.runs()),('awaiting_human_approval',3))

    def test_an_interruption_keeps_the_review(self):
        for name in ('killed','ctrl-c'):
            with self.subTest(case=name):self.interrupted(name=='killed')

    def interrupted(self,killed):
        self.s.update(stage='implementing',receipts={},completeRuns={});(self.root/'target/count').unlink(missing_ok=True)
        self.change('first');self.review();self.reject();self.change('second');self.review()
        report=self.report();call=h.adapter_call
        def cut(method,*args,**values):
            if method=='final_checks':raise KeyboardInterrupt
            return call(method,*args,**values)
        with patch.object(h,'adapter_call',side_effect=cut),self.assertRaises(KeyboardInterrupt):self.submit(report)
        self.assertEqual(h.load(self.s['id'])['stage'],'blocked')
        if killed:self.s.update(stage='checking',executionOwner={'boot':'previous'});self.s.pop('operationFinishedAt')
        h.verify(self.s);self.assertEqual((self.s['stage'],self.status(),self.runs()),('awaiting_human_approval','passed',2))

    def test_the_pass_of_qa_does_not_survive_another_scope_lane_or_order(self):
        def lane():self.s['lane']={'name':'fast','reasons':[],'failedRounds':0}
        def spec():
            (self.root/'specs/feature.md').write_text((self.root/'specs/feature.md').read_text()+'- AC-9: Added\n')
        (self.root/'.git/info/exclude').write_text('specs/\n');self.fx.git(self.root,'rm','-q','--cached','specs/feature.md')
        changes={'spec outside Git':spec,'decision':lambda:self.s.update(scopeDecisions=[{'id':'D-1','text':'Less'}]),'lane':lane,'feedback':lambda:h.feedback(self.s,'more'),'force':lambda:None}
        for name,change in changes.items():
            with self.subTest(change=name):
                self.s.pop('scopeDecisions',None);self.s.pop('lane',None);self.s['receipts']={};self.s['completeRuns']={};self.s['stage']='implementing'
                self.change('first '+name);self.review();self.reject();self.change('second '+name);self.review();(self.root/'target/flaky').write_text('')
                with self.assertRaises(h.Blocked):self.submit(self.report())
                change();h.verify(self.s,force=name=='force');self.assertEqual(self.s['stage'],'ready_for_qa')

    def test_what_the_suite_cleans_is_built_again(self):
        cfg=h.config();build=[sys.executable,'-c',"from pathlib import Path;Path('target/app.jar').write_text('built')"]
        for name,extra in {'cached':{'cache':True,'usesDatabase':False,'inputs':[{'repo':'main'}],'outputs':['target/app.jar']},'always':{}}.items():
            with self.subTest(build=name):
                cfg['build']=[dict({'id':'package','command':build},**extra)];cfg['checks'][0]['command']=[sys.executable,'-c',SCRIPT+"(p/'app.jar').write_text('from the suite')"]
                self.write(cfg);h.validate_config();self.s.update(stage='implementing',receipts={},completeRuns={})
                self.change('first '+name);self.review();self.reject();self.change('second '+name);self.review();self.assertEqual(self.status(),'deferred')
                self.submit(self.report());self.assertEqual((self.s['stage'],(self.root/'target/app.jar').read_text()),('awaiting_human_approval','built'))

    def test_another_check_that_lost_its_evidence_runs_again_at_the_end(self):
        self.change('first','screen');self.review();self.reject();self.change('second');self.review();(self.root/'target/flaky').write_text('')
        self.assertEqual(self.status('frontend'),'passed')
        with self.assertRaises(h.Blocked):self.submit(self.report())
        (self.front/'target/junit.xml').unlink();before=self.runs(self.front);h.verify(self.s)
        self.assertEqual((self.s['stage'],self.runs(self.front)),('awaiting_human_approval',before+1))

    def test_an_upstream_change_is_noticed_before_spending_the_time(self):
        self.change('first');self.review();self.reject();self.change('second');self.review()
        report=self.report();real=h.runtime_module
        class Moved:
            @staticmethod
            def guard(*_):raise h.InfrastructureBlocked('base')
        with patch.object(h,'runtime_module',side_effect=lambda name:Moved if name=='synchronization' else real(name)),self.assertRaisesRegex(h.Blocked,'base'):
            self.submit(report)
        self.assertEqual((self.runs(),self.s['stage']),(1,'qa'))

    def test_every_doubt_runs_it_in_the_round(self):
        self.change('first');self.review();self.reject();self.change('second')
        waits=lambda:self.module.postponed(self.ctx,self.s,self.step(),'backend','checks');original=h.config();self.assertTrue(waits())
        for name,edit in {'its output is used':lambda c:c['checks'][0].update(outputs=['target/junit.xml']),'live database':lambda c:c['checks'][0].update(usesDatabase=True),
                          'unknown database use':lambda c:c['checks'][0].pop('usesDatabase'),'not reusable':lambda c:c['checks'][0].update(cache=False),
                          'the project says no':lambda c:c['checks'][0].update(defer=False),'another needs it':lambda c:c['checks'][1].update(dependsOn=['backend']),
                          'another definition':lambda c:c['checks'][0]['command'].append('--strict')}.items():
            with self.subTest(step=name):
                cfg=json.loads(json.dumps(original));edit(cfg);self.write(cfg);self.assertFalse(waits())
        self.write(original);self.assertTrue(waits())
        for field,value in (('forceVerification',True),('completeRuns',{}),('repositories',{'main':{'base':'0'*40},'front':self.s['repositories']['front']})):
            with self.subTest(state=field),patch.dict(self.s,{field:value}):self.assertFalse(waits())
        self.assertFalse(self.module.postponed(self.ctx,self.s,self.step(),'backend','build'))

    def test_a_project_can_declare_that_a_database_suite_waits(self):
        cfg=h.config();cfg['checks'][0].update(defer=True,usesDatabase=True,cache=False);self.write(cfg);h.validate_config()
        self.change('first');self.review();self.reject();self.change('second');self.review();self.assertEqual((self.status(),self.runs()),('deferred',1))
        (self.root/'target/flaky').write_text('')
        with self.assertRaises(h.Blocked):self.submit(self.report())
        # Nothing else remembers a failed suite without cache: it still has to run before the approval.
        self.assertNotIn('backend',self.s['receipts']);h.verify(self.s)
        self.assertEqual((self.s['stage'],self.status(),self.runs()),('awaiting_human_approval','passed',3))
        for name,edit in {'type':lambda c:c['checks'][0].update(defer='yes'),'outputs':lambda c:c['checks'][0].update(outputs=['target']),
                          'dependents':lambda c:c['checks'][1].update(dependsOn=['backend']),'phase':lambda c:c.update(build=[{'id':'b','command':['true'],'defer':True}]),
                          'report without owner':lambda c:[c['checks'][0].pop('reports'),c['checks'][1].update(cache=False)],
                          'id':lambda c:c.update(build=[{'command':['true'],'defer':True}])}.items():
            with self.subTest(invalid=name):
                broken=json.loads(json.dumps(cfg));edit(broken);self.write(broken)
                with self.assertRaises(h.Blocked):h.validate_config()

    def test_the_preview_of_a_deferred_suite_starts_cold(self):
        self.change('first');self.review();self.reject();self.change('second');self.review()
        self.assertTrue(self.module.cold(self.ctx,self.s,{'name':'api'}))
        self.s['receipts'].pop('frontend');self.assertFalse(self.module.cold(self.ctx,self.s,{'name':'web','repo':'front'}))


COVERS={'AC-1':['src/main/app.txt'],'AC-2':['front/src/app.js'],'AC-3':['src/main/app.txt','front/src/app.js']}


class ReviewPlanTests(Rounds):
    def first(self,covers=COVERS,**values):
        self.change('first','screen');self.assertIsNone(self.review());self.reject(covers=covers,**values)

    def test_only_what_the_correction_touches_is_reviewed_again(self):
        self.first();version=self.s['qaVersion'];self.web.write_text('fixed');plan=self.review()
        # AC-1 had the finding; the other two use the screen that changed.
        self.assertEqual((plan['since'],plan['review'],plan['keep'],plan['reasons']),(version,['AC-1','AC-2','AC-3'],[],[]))
        self.reject(covers=COVERS);self.app.write_text('server only');plan=self.review()
        self.assertEqual((plan['review'],[v['id'] for v in plan['keep']],plan['changedProductFiles']),(['AC-1','AC-3'],['AC-2'],['src/main/app.txt']))
        report=self.report(covers=COVERS);kept=report['criteria'][1]
        self.assertEqual((kept['id'],kept['keptFrom'],kept['evidence']),('AC-2',plan['keep'][0]['from'],'Checked AC-2'))
        self.submit(report);self.assertEqual(self.s['stage'],'awaiting_human_approval')
        self.assertIn('no repitió, porque sus archivos no cambiaron: AC-2.',h.runtime_module('lane').summary(self.ctx,self.s))

    def test_the_origin_of_a_kept_criterion_survives_several_rounds(self):
        self.first();self.app.write_text('two');origin=self.review()['keep'];self.reject(covers=COVERS)
        self.app.write_text('three');self.assertEqual(self.review()['keep'],origin);self.reject(covers=COVERS)
        self.web.write_text('now the screen');self.assertEqual(self.review()['keep'],[])

    def test_any_doubt_reviews_everything(self):
        def put(path,text='x'):
            path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text)
        cases={'new file':(lambda:put(self.root/'src/main/new.txt'),'ningún criterio declaró: src/main/new.txt'),
               'migration':(lambda:put(self.root/'src/main/V2__x.sql'),'pueden afectar a todo: src/main/V2__x.sql'),
               'dependencies':(lambda:put(self.front/'package.json','{}'),'pueden afectar a todo: front/package.json'),
               'permissions':(lambda:put(self.front/'src/auth/session.js'),'pueden afectar a todo: front/src/auth/session.js'),
               'session':(lambda:self.web.write_text("fetch('/x',{headers:{Authorization:key}})"),'pueden afectar a todo: front/src/app.js'),
               'decision':(lambda:self.s.update(scopeDecisions=[{'id':'D-1','text':'Less'}]),'una decisión de alcance'),
               'clone':(lambda:None,'el clon'),'migrations':(lambda:None,'las migraciones')}
        for name,(change,reason) in cases.items():
            with self.subTest(case=name):
                self.s.update(stage='implementing',receipts={},completeRuns={});self.s.pop('scopeDecisions',None);(h.jobdir(self.s['id'])/'qa-reviewed.json').unlink(missing_ok=True)
                self.first();self.app.write_text('second '+name);change();h.verify(self.s)
                if name=='migrations':self.s['migrationAfter']='other history'
                if name=='clone':self.s['snapshotSha256']='another'
                h.qa_start(self.s);plan=self.s['qaContext']['reviewPlan']
                self.assertEqual((plan['keep'],plan['review']),([],['AC-1','AC-2','AC-3']));self.assertIn(reason,' '.join(plan['reasons']))
                self.fx.git(self.root,'clean','-qffd','-e','harness','-e','.harness','src');self.fx.git(self.front,'clean','-qffd')

    def test_an_undeclared_or_rejected_criterion_is_always_reviewed(self):
        self.first(covers={'AC-1':['front/src/app.js'],'AC-3':['src/main/app.txt']})
        self.app.write_text('second');plan=self.review()
        self.assertEqual((plan['review'],plan['keep']),(['AC-1','AC-2','AC-3'],[]))

    def test_correcting_the_files_of_the_rejected_criterion_keeps_the_others(self):
        self.first(covers={'AC-1':['src/main/app.txt'],'AC-2':['front/src/app.js'],'AC-3':['front/src/app.js']})
        self.app.write_text('second');plan=self.review();self.assertEqual((plan['review'],[v['id'] for v in plan['keep']]),(['AC-1'],['AC-2','AC-3']))

    def test_a_declared_test_brings_its_criterion_back_and_is_not_enough_alone(self):
        test=self.front/'src/app.test.js';test.write_text('one')
        self.first(covers={'AC-1':['src/main/app.txt'],'AC-2':['front/src/app.js','front/src/app.test.js'],'AC-3':['front/src/app.test.js']})
        self.app.write_text('second');test.write_text('two');plan=self.review()
        self.assertEqual((plan['changedProductFiles'],plan['keep']),(['src/main/app.txt'],[]))
        self.reject(covers={'AC-1':['src/main/app.txt'],'AC-2':['front/src/app.js','front/src/app.test.js'],'AC-3':['front/src/app.test.js']})
        self.app.write_text('third');self.assertEqual([v['id'] for v in self.review()['keep']],['AC-2'])

    def test_nothing_is_kept_when_the_problem_has_no_criterion(self):
        self.change('first','screen');self.review();self.submit(self.report('fail',covers=COVERS,findings=[{'id':'QA-1','title':'Loses data'}]))
        self.app.write_text('second');self.assertIsNone(self.review());self.submit(self.report(covers=COVERS));self.assertEqual(self.s['stage'],'awaiting_human_approval')
        h.feedback(self.s,'The screen is wrong');self.app.write_text('third');self.assertIsNone(self.review())

    def test_a_fast_review_never_feeds_a_full_one(self):
        self.change('first','screen');self.review();report=self.report('fail',covers=COVERS,findings=[{'id':'QA-1','criteria':['AC-1'],'severity':'alta'}])
        self.s['lane']={'name':'fast','reasons':[],'failedRounds':0}
        with patch.object(h,'validate_report'):self.submit(report)
        self.assertFalse(h.runtime_module('lane').fast(self.s));self.assertFalse((h.jobdir(self.s['id'])/'qa-reviewed.json').exists())

    def test_tests_and_documents_do_not_bring_criteria_back(self):
        self.first();self.app.write_text('second')
        for path in (self.front/'src/app.test.js',self.root/'src/test/app.txt',self.root/'docs/readme.md'):
            path.parent.mkdir(parents=True,exist_ok=True);path.write_text('new')
        plan=self.review();self.assertEqual((plan['changedProductFiles'],[v['id'] for v in plan['keep']]),(['src/main/app.txt'],['AC-2']))

    def test_only_the_offered_rows_can_be_kept(self):
        self.first();self.app.write_text('second');self.review();good=self.report(covers=COVERS);self.assertEqual(h.report_errors(good,self.s),[])
        def altered(index,**values):
            rows=json.loads(json.dumps(good['criteria']));rows[index].update(values);return dict(good,criteria=rows)
        for name,value,message in (('not offered',altered(0,keptFrom=self.s['qaVersion']),'AC-1 no se puede conservar así'),
                                   ('another evidence',altered(1,evidence='Trust me'),'AC-2 no se puede conservar así'),
                                   ('another origin',altered(1,keptFrom=self.s['qaVersion']),'AC-2 no se puede conservar así'),
                                   ('left out',dict(good,criteria=good['criteria'][:2]),'Faltan criterios en el reporte: AC-3'),
                                   ('unknown file',altered(0,covers=['src/main/gone.txt']),'nombra archivos que no existen: src/main/gone.txt'),
                                   ('pattern',altered(0,covers=['src/**']),'nombra archivos que no existen'),('type',altered(0,covers='src'),'debe ser una lista')):
            with self.subTest(case=name):
                errors=h.report_errors(value,self.s);self.assertTrue(any(message in v for v in errors),errors)
        # Checking it again in this version is always possible.
        rows=json.loads(json.dumps(good['criteria']));rows[1].pop('keptFrom');rows[1]['evidence']='Checked again';self.assertEqual(h.report_errors(dict(good,criteria=rows),self.s),[])

    def test_a_blocked_review_changes_nothing_and_the_fast_lane_has_no_plan(self):
        self.first();since=self.s['qa']['version'];self.app.write_text('second');self.review();self.submit(self.report('blocked'))
        h.verify(self.s);h.qa_start(self.s);self.assertEqual(self.s['qaContext']['reviewPlan']['since'],since)
        self.s['lane']={'name':'fast','reasons':[],'failedRounds':0};self.assertIsNone(h.runtime_module('qa_context').plan(self.ctx,self.s,{}))


if __name__=='__main__':unittest.main()
