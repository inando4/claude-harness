import fnmatch
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import test_portability as portable
import test_publication as fixture
h=fixture.h
SID='22222222-2222-4222-8222-222222222222'
OTHER='33333333-3333-4333-8333-333333333333'
RED={'name':'External analysis','detail':'Quality gate failed','id':7,'url':'https://example.invalid/analysis/1'}


class CorrectionTests(unittest.TestCase):
    """Two published repositories with open PRs, waiting for the user's merge."""
    def setUp(self):
        self.fx=fixture.PublicationTests();self.fx.setUp()
        self.s=self.fx.s;self.ctx=h.CoreContext();self.fake=self.fx.fake
        self.mod=h.runtime_module('correction');self.chat=h.runtime_module('conversation')
        self.s['conversation']={'sessionId':SID,'mode':'inline','owned':False}
        self.fx.publish();self.states(back='open',front='open')
        self.assertFalse(self.tick());self.assertEqual(self.s['stage'],'awaiting_merge')
        self.published=self.item()['commit']

    def tearDown(self):self.fx.tearDown()

    def item(self,name='back'):return self.s['publication']['repos'][name]
    def tick(self):return h.finalization_module().tick(self.ctx,self.s)
    def states(self,**values):self.fake.pr_states={str(self.fx.root if n=='back' else self.fx.front):v for n,v in values.items()}
    def remote(self,name='back'):
        source=self.fx.root if name=='back' else self.fx.front
        return self.fx.git(source,'ls-remote','origin','refs/heads/feat/test-one').split('\t')[0]
    def events(self):return [json.loads(v)['event'] for v in (h.jobdir(self.s['id'])/'events.jsonl').read_text().splitlines()]
    def edit(self,text='corrected backend',path='src/main/app.txt'):
        target=self.fx.back/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(text)

    def push(self,*files,remove=(),force=None,ref='feat/test-one',merge=None,empty=False):
        """Someone else pushes to the PR branch from their own clone."""
        with tempfile.TemporaryDirectory() as directory:
            clone=Path(directory)/'clone'
            self.fx.git(self.fx.root,'clone','-q','-b',ref,self.fx.git(self.fx.root,'remote','get-url','origin'),str(clone))
            self.fx.git(clone,'config','user.email','reviewer@example.invalid');self.fx.git(clone,'config','user.name','Reviewer')
            if force:self.fx.git(clone,'reset','-q','--hard',force)
            if merge:self.fx.git(clone,'merge','-q','--no-edit',merge)
            for path,text in files:
                (clone/path).parent.mkdir(parents=True,exist_ok=True);(clone/path).write_text(text);self.fx.git(clone,'add','-f','--',path)
            for path in remove:self.fx.git(clone,'rm','-q','--',path)
            if files or remove or empty:self.fx.git(clone,'commit','-q','--allow-empty','-m','Reviewer change')
            self.fx.git(clone,'push','-q',*(['--force'] if force else []),'origin',ref)
            return self.fx.git(clone,'rev-parse','HEAD')

    def say(self,text,sid=SID):return self.chat.prompt(self.ctx,{'hook_event_name':'UserPromptSubmit','session_id':sid,'prompt':text})
    def review(self):return self.mod.review(self.ctx,self.s,SID)
    def confirm(self):
        shown=self.review();self.assertIn('accept-correction',self.say(shown['reply']));self.mod.accept(self.ctx,self.s);return shown
    def reload(self):self.s=self.fx.s=h.load(self.s['id'])

    def finish(self):
        """From awaiting_ci to the end, with nothing but the merge left to the user."""
        self.assertFalse(self.tick());self.assertEqual(self.s['stage'],'awaiting_merge')
        self.states();self.assertTrue(self.tick());self.assertEqual(self.s['stage'],'completed')
        self.assertFalse(self.fx.back.exists() or self.fx.web.exists())

    def test_worktree_correction_reaches_the_same_pr_and_the_job_finishes_alone(self):
        self.edit();(self.fx.back/'new-test.txt').write_text('covers the change')
        cycles=self.s['cycles'];front=self.item('front')['commit']
        with patch.object(h,'verify',side_effect=AssertionError('verify')),patch.object(h,'qa_start',side_effect=AssertionError('QA')):
            shown=self.review()
            self.assertEqual(self.remote(),self.published);self.assertEqual(self.s['stage'],'awaiting_merge')
            row=shown['repositories']['back']
            self.assertEqual((shown['origin'],row['pr'],row['fileCount']),('worktree','https://example.invalid/back',2))
            self.assertEqual(row['files'],['A new-test.txt (+1 -0)','M src/main/app.txt (+1 -1)'])
            self.assertIn('corrected backend',Path(row['diff']).read_text());self.assertEqual(Path(row['diff']).stat().st_mode&0o777,0o600)
            self.assertRegex(shown['reply'],r'^CORREGIR [a-f0-9]{8}$')
            self.say(shown['reply']);self.mod.accept(self.ctx,self.s)
            item=self.item();self.assertEqual(self.s['stage'],'awaiting_ci')
            self.assertEqual(self.remote(),item['commit']);self.assertEqual(self.fx.git(self.fx.back,'rev-parse','HEAD^'),self.published)
            self.assertEqual(self.fx.git(self.fx.back,'log','-1','--format=%s'),'fix: test-one')
            self.assertEqual(self.fx.git(self.fx.back,'diff','--name-only','HEAD^','HEAD').splitlines(),['new-test.txt','src/main/app.txt'])
            self.assertIn('.harness-parent.json',(self.fx.back/'.gitignore').read_text())
            self.assertEqual((self.item('front')['commit'],self.fake.calls,self.s['cycles']),(front,2,cycles))
            record=self.s['corrections'][0]
            self.assertEqual((record['id'],record['status'],record['repos']['back']['from'],record['repos']['back']['to']),('C-1','published',self.published,item['commit']))
            self.assertEqual((record['confirmed']['source'],record['confirmed']['sessionId']),('UserPromptSubmit',SID));self.assertTrue(record['confirmed']['user'])
            self.assertNotIn('previous',record['repos']['back'])
            self.finish()

    def test_commits_pushed_to_the_pr_are_adopted_and_the_job_finishes_alone(self):
        head=self.push(('src/main/app.txt','fixed by a reviewer'),('src/main/new.txt','added'),('.gitignore','logs/\n'+self.fx.git(self.fx.root,'show','main:.gitignore')+'\n'))
        h.finalization_module().worker(self.ctx,self.s['id']);self.reload()
        self.assertEqual((self.s['stage'],self.s['blockedPhase']),('blocked','awaiting_merge'))
        cycles=self.s['cycles'];shown=self.confirm()
        self.assertEqual((shown['origin'],shown['repositories']['back']['to'],shown['repositories']['back']['commitCount']),('pull_request',head,1))
        self.assertIn('Reviewer: Reviewer change',shown['repositories']['back']['commits'][0])
        self.assertEqual((self.s['stage'],self.item()['commit'],self.item()['publishedCommit'],self.remote()),('awaiting_ci',head,head,head))
        self.assertEqual((self.fx.back/'src/main/app.txt').read_text(),'fixed by a reviewer')
        self.assertTrue((self.fx.back/'.gitignore').read_text().startswith('logs/\n'));self.assertIn('.harness-parent.json',(self.fx.back/'.gitignore').read_text())
        self.assertEqual(self.fx.git(self.fx.back,'diff','--name-only'),'.gitignore')
        self.assertEqual((self.s['cycles'],self.fake.calls,self.s['corrections'][0]['repos']['back']['to']),(cycles,2,head))
        self.assertNotIn('writes',self.s['corrections'][0]['repos']['back'])
        self.assertFalse(self.fx.git(self.fx.root,'for-each-ref','refs/harness-sync'))
        self.finish()

    def test_an_empty_commit_that_reruns_the_ci_is_adopted(self):
        head=self.push(empty=True);shown=self.confirm()['repositories']['back']
        self.assertEqual((shown['fileCount'],shown['commitCount'],self.item()['commit']),(0,1,head));self.finish()

    def test_a_file_deleted_in_the_pr_is_deleted_in_the_worktree(self):
        self.push(remove=['e2e/test.js']);self.assertEqual(self.confirm()['repositories']['back']['files'],['D e2e/test.js (+0 -1)'])
        self.assertFalse((self.fx.back/'e2e/test.js').exists());self.finish()

    def test_files_that_the_pr_stops_ignoring_are_reported_not_deleted(self):
        (self.fx.back/'target').mkdir();(self.fx.back/'target/report.txt').write_text('local output');self.push(('.gitignore','.harness/\n'))
        self.confirm();self.assertFalse(self.tick());self.states()
        with self.assertRaisesRegex(h.Blocked,'target/report.txt'):self.tick()
        self.assertTrue((self.fx.back/'target/report.txt').exists())
        shutil.rmtree(self.fx.back/'target');self.assertTrue(self.tick())

    def test_both_origins_stop_and_the_pr_commits_go_first(self):
        head=self.push(('src/main/new.txt','added'));self.edit()
        with self.assertRaisesRegex(h.Blocked,'un origen por vez'):self.review()
        self.assertEqual((self.item()['commit'],(self.fx.back/'src/main/app.txt').read_text()),(self.published,'corrected backend'))
        self.fx.git(self.fx.back,'checkout','--','src/main/app.txt');self.confirm();self.assertEqual(self.item()['commit'],head)
        self.edit();self.confirm()
        self.assertEqual(self.fx.git(self.fx.back,'rev-parse','HEAD^'),head);self.assertEqual([v['id'] for v in self.s['corrections']],['C-1','C-2'])
        self.finish()

    def test_the_other_repository_can_hold_the_second_origin(self):
        self.push(('src/main/new.txt','added'));(self.fx.web/'app.txt').write_text('local edit')
        with self.assertRaisesRegex(h.Blocked,'un origen por vez'):self.review()

    def test_a_commit_pushed_from_the_job_worktree_is_a_single_origin(self):
        self.edit();self.fx.git(self.fx.back,'add','src/main/app.txt');self.fx.git(self.fx.back,'commit','-qm','Manual fix')
        with self.assertRaisesRegex(h.Blocked,'reset --soft '+self.published):self.review()
        self.fx.git(self.fx.back,'push','-q','origin','feat/test-one')
        self.assertEqual(self.confirm()['origin'],'pull_request');self.assertEqual(self.item()['commit'],self.fx.git(self.fx.back,'rev-parse','HEAD'))
        self.finish()

    def test_nothing_advances_without_the_exact_phrase_of_this_conversation(self):
        self.edit();shown=self.review();token=shown['reply'].split()[1]
        for text in ('ok','sí, corrige',shown['reply']+' por favor','APROBAR '+token):
            try:self.say(text)
            except h.Blocked:pass
            with self.assertRaisesRegex(h.Blocked,'Falta confirmación explícita'):self.mod.accept(self.ctx,self.s)
        with self.assertRaises(h.Blocked):self.say('CORREGIR 00000000')
        with self.assertRaisesRegex(h.Blocked,'pertenece a la sesión'):self.say(shown['reply'],OTHER)
        with self.assertRaisesRegex(h.Blocked,'pertenece a la sesión'):self.mod.review(self.ctx,self.s,OTHER)
        with self.assertRaisesRegex(h.Blocked,'session-id'):self.mod.review(self.ctx,self.s)
        self.assertFalse((h.jobdir(self.s['id'])/'correction-consent.json').exists());self.assertEqual(self.remote(),self.published)

    def test_the_hook_does_not_need_the_job_lock(self):
        self.edit();shown=self.review()
        with h.lock('job-'+self.s['id']):self.say(shown['reply'])
        self.mod.accept(self.ctx,self.s);self.assertEqual(self.s['stage'],'awaiting_ci')

    def test_changed_content_expires_the_confirmation_and_consent_is_single_use(self):
        self.edit();shown=self.review();self.assertEqual(self.review()['reply'],shown['reply'])
        self.say(shown['reply']);self.edit('changed after showing it')
        with self.assertRaisesRegex(h.Blocked,'ya no vale'):self.mod.accept(self.ctx,self.s)
        self.assertEqual(self.remote(),self.published)
        with self.assertRaises(h.Blocked):self.say(shown['reply'])
        again=self.review();self.assertNotEqual(again['reply'],shown['reply'])
        self.say(again['reply']);self.mod.accept(self.ctx,self.s);self.edit('third version')
        with self.assertRaises(h.Blocked):self.mod.accept(self.ctx,self.s)
        with self.assertRaises(h.Blocked):self.say(again['reply'])

    def test_a_commit_pushed_after_showing_the_pr_expires_the_confirmation(self):
        self.push(('src/main/new.txt','added'));shown=self.review();self.say(shown['reply']);self.push(('src/main/new.txt','another version'))
        with self.assertRaisesRegex(h.Blocked,'ya no vale'):self.mod.accept(self.ctx,self.s)
        self.assertEqual(self.item()['commit'],self.published)

    def test_terminal_variant_confirms_what_it_prints(self):
        self.s.pop('conversation');self.edit()
        self.assertIn('approve-correction test-one',self.mod.review(self.ctx,self.s)['confirm'])
        with self.assertRaisesRegex(h.Blocked,'terminal interactiva'):self.mod.approve(self.ctx,self.s)
        with patch('sys.stdin.isatty',return_value=True),patch('sys.stdout',new_callable=io.StringIO) as shown:
            with patch('builtins.input',return_value='sí'),self.assertRaisesRegex(h.Blocked,'no confirmada'):self.mod.approve(self.ctx,self.s)
            self.assertEqual(self.remote(),self.published)
            def edits_meanwhile(question):self.edit('other content');return 'CORREGIR test-one'
            with patch('builtins.input',side_effect=edits_meanwhile),self.assertRaisesRegex(h.Blocked,'mientras confirmabas'):self.mod.approve(self.ctx,self.s)
            self.assertEqual(self.remote(),self.published)
            with patch('builtins.input',return_value='CORREGIR test-one'):self.mod.approve(self.ctx,self.s)
        self.assertIn('M src/main/app.txt (+1 -1)',shown.getvalue());self.assertEqual(self.s['corrections'][0]['confirmed']['source'],'terminal')
        self.assertEqual(self.remote(),self.item()['commit']);self.assertNotEqual(self.remote(),self.published)

    def test_text_written_by_others_cannot_drive_the_terminal(self):
        self.assertEqual(self.mod.printable('fix\x1b[2J\u202egnp.exe'),'fix?[2J?gnp.exe')

    def test_rewritten_closed_and_merged_prs_are_rejected(self):
        self.push(('src/main/app.txt','rewritten'),force=self.item()['base'])
        with self.assertRaisesRegex(h.Blocked,'se reescribió'):self.review()
        self.states(back='closed',front='open')
        with self.assertRaisesRegex(h.Blocked,'cerrado sin fusionar'):self.review()
        self.states(front='open')
        with self.assertRaisesRegex(h.Blocked,'commits que este trabajo no publicó'):self.review()
        self.fake.merged_heads[str(self.fx.root)]=self.published;self.edit()
        with self.assertRaisesRegex(h.Blocked,'ya se fusionó'):self.review()
        self.assertEqual((self.item()['commit'],self.s.get('corrections')),(self.published,None))

    def test_sensitive_or_internal_files_in_any_commit_are_rejected(self):
        for path in ('.env','harness/tool.py'):
            with self.subTest(path=path):
                self.push((path,'value'));self.push(remove=[path])
                with self.assertRaisesRegex(h.Blocked,'internos/sensibles .*'+path):self.review()
                self.push(force=self.published)
        self.push(('src/main/key.txt','-----BEGIN PRIVATE KEY-----'))
        with self.assertRaisesRegex(h.Blocked,'Clave privada'):self.review()
        self.push(force=self.published);self.edit('SECRET=1','.env')
        with self.assertRaisesRegex(h.Blocked,'sensible'):self.review()
        self.assertEqual(self.item()['commit'],self.published)

    def test_the_spec_the_closure_needs_cannot_be_deleted(self):
        self.s['specs']=['docs/readme.md'];self.push(remove=['docs/readme.md'])
        with self.assertRaisesRegex(h.Blocked,'con otro commit en el PR'):self.review()

    def test_empty_corrections_are_rejected(self):
        with self.assertRaisesRegex(h.Blocked,'No hay nada que corregir'):self.review()
        self.edit('initial');(self.fx.back/'e2e/test.js').unlink()
        with self.assertRaisesRegex(h.Blocked,'sin cambios respecto de su base'):self.review()

    def migrations(self):
        cfg=h.config();cfg['migrationFiles']=[{'repo':'back','glob':'migrations/*.sql'}];self.fx.fixture.write_config(cfg)

    def test_local_migration_is_sent_to_feedback_and_the_same_pr_still_works(self):
        self.migrations();self.edit('select 1;','migrations/V1.sql')
        with self.assertRaisesRegex(h.Blocked,'feedback'):self.review()
        h.feedback(self.s,'New migration');self.assertEqual(self.s['stage'],'implementing')
        self.s.update(approval={'version':'approved'},stage='documenting',qa={'criteria':[]});self.fx.refreeze();self.fx.publish()
        self.assertEqual(self.fx.git(self.fx.back,'rev-parse','HEAD^'),self.published);self.assertEqual(self.fake.calls,2);self.finish()

    def test_pushed_migration_returns_to_the_full_lane_with_its_commits(self):
        self.migrations();head=self.push(('migrations/V1.sql','select 1;'));cycles=self.s['cycles'];shown=self.confirm()
        self.assertIn('repetir verify, QA y tu aprobación',shown['scope'])
        self.assertEqual((self.s['stage'],self.s['cycles'],self.s['publication']['handoff']),('implementing',cycles+1,False))
        self.assertNotIn('approval',self.s);self.assertIn('migraciones',self.s['feedback'])
        self.assertEqual((self.fx.back/'migrations/V1.sql').read_text(),'select 1;');self.assertEqual(self.item()['publishedCommit'],head)
        self.s.update(approval={'version':'approved'},stage='documenting',qa={'criteria':[]});self.fx.refreeze();self.fx.publish()
        self.assertEqual((self.item()['commit'],self.remote()),(head,head));self.finish()

    def interrupted(self,event):
        real=h.save
        def save(s,name):
            if name==event:raise KeyboardInterrupt(event)
            return real(s,name)
        with patch.object(h,'save',side_effect=save),self.assertRaises(KeyboardInterrupt):self.mod.accept(self.ctx,self.s)
        self.reload();self.assertEqual(self.s['publication']['phase'],'publishing')

    def test_worktree_correction_resumes_after_each_lost_checkpoint(self):
        self.edit();shown=self.review();self.say(shown['reply'])
        self.interrupted('publication_commit_back');self.assertEqual(self.remote(),self.published)
        self.assertFalse(self.tick());head=self.fx.git(self.fx.back,'rev-parse','HEAD')
        self.assertEqual((self.remote(),self.fx.git(self.fx.back,'rev-parse','HEAD^')),(head,self.published))
        self.edit('second correction');shown=self.review();self.say(shown['reply'])
        self.interrupted('publication_pushed_back');pushed=self.remote();self.assertNotEqual(pushed,head)
        self.assertFalse(self.tick())
        self.assertEqual((self.item()['commit'],self.remote(),self.s['stage']),(pushed,pushed,'awaiting_merge'))
        self.assertEqual([v['status'] for v in self.s['corrections']],['published','published']);self.finish()

    def test_push_with_lost_checkpoint_and_pr_already_merged_finishes(self):
        self.edit();shown=self.review();self.say(shown['reply']);self.interrupted('publication_pushed_back')
        self.fake.merged_heads[str(self.fx.root)]=self.remote();self.states(front='open')
        self.fx.git(self.fx.root,'push','-q','origin','--delete','feat/test-one')
        self.assertFalse(self.tick());self.assertEqual(self.s['corrections'][0]['status'],'published')
        self.states();self.assertTrue(self.tick());self.assertEqual(self.s['stage'],'completed')

    def test_adoption_resumes_after_an_interruption(self):
        head=self.push(('src/main/app.txt','fixed by a reviewer'),('src/main/new.txt','added'));shown=self.review();self.say(shown['reply'])
        self.interrupted('correction_adopted_back')
        with self.assertRaisesRegex(h.Blocked,'finalize'):self.review()
        self.assertFalse(self.tick());self.assertEqual((self.item()['commit'],self.s['corrections'][0]['status']),(head,'published'));self.finish()

    def test_edits_after_an_interrupted_publication_point_to_the_right_exit(self):
        self.edit();shown=self.review();self.say(shown['reply']);self.interrupted('publication_commit_back');self.edit('changed again')
        with self.assertRaisesRegex(h.Blocked,'Repite review-correction'):self.tick()
        self.confirm();h.feedback(self.s,'Something else');self.edit('approved version')
        self.s.update(approval={'version':'approved'},stage='documenting',qa={'criteria':[]});self.fx.refreeze();self.edit('late change')
        with self.assertRaisesRegex(h.Blocked,'Registra feedback'):self.fx.publish()
        self.edit('approved version');self.fx.publish();self.finish()

    def test_failed_commit_hook_keeps_the_edits_and_can_be_reviewed_again(self):
        hook=self.fx.root/'.git/hooks/pre-commit';hook.write_text('#!/bin/sh\nexit 1\n');hook.chmod(0o755)
        self.edit();shown=self.review();self.say(shown['reply'])
        with self.assertRaises(h.Blocked):self.mod.accept(self.ctx,self.s)
        self.assertEqual((self.s['stage'],self.s['blockedPhase']),('blocked','publishing'))
        self.assertIn('review-correction',h.diagnostic(self.s)['publication']['recovery'])
        with self.assertRaisesRegex(h.Blocked,'finalize'):h.finish(self.s)
        hook.write_text('#!/bin/sh\nprintf formatted > src/main/app.txt\ngit add src/main/app.txt\n')
        self.edit('corrected again');shown=self.review();self.assertEqual(self.s['corrections'][0]['status'],'withdrawn');self.say(shown['reply'])
        with self.assertRaisesRegex(h.Blocked,'hook'):self.mod.accept(self.ctx,self.s)
        self.assertEqual(self.remote(),self.published)
        shown=self.review();self.assertIn('formatted',Path(shown['repositories']['back']['diff']).read_text())
        self.assertEqual(self.fx.git(self.fx.back,'rev-parse','HEAD'),self.published)
        self.say(shown['reply']);self.mod.accept(self.ctx,self.s);self.assertEqual(self.fx.git(self.fx.back,'show','HEAD:src/main/app.txt'),'formatted')
        self.finish()

    def test_failed_ci_is_corrected_in_the_same_pr(self):
        self.s['publication']['phase']='awaiting_ci';h.save(self.s,'fixture');self.fake.ci_state='failed'
        h.finalization_module().worker(self.ctx,self.s['id']);self.reload()
        self.assertEqual(self.s['stage'],'blocked');self.assertIn('review-correction',self.s['finalizationError'])
        self.edit();self.confirm();self.assertNotIn('finalizationError',self.s);self.fake.ci_state='passed';self.finish()

    def test_correction_is_available_while_ci_is_still_running(self):
        self.s['publication']['phase']='awaiting_ci';self.fake.ci_state='pending';self.assertFalse(self.tick());self.assertEqual(self.s['stage'],'awaiting_ci')
        self.edit();self.confirm();self.assertEqual(self.remote(),self.item()['commit']);self.fake.ci_state='passed';self.finish()

    def test_merge_after_confirming_withdraws_the_correction_and_the_job_can_close(self):
        self.edit();shown=self.review();self.say(shown['reply'])
        commit=self.mod.accepts
        def merged_meanwhile(*args):
            self.fake.merged_heads[str(self.fx.root)]=self.published;self.states(front='open');return commit(*args)
        with patch.object(h,'runtime_module',wraps=h.runtime_module) as modules:
            modules.side_effect=lambda name,original=modules._mock_wraps:self.mod if name=='correction' else original(name)
            with patch.object(self.mod,'accepts',side_effect=merged_meanwhile),self.assertRaisesRegex(h.Blocked,'antes de recibir la corrección'):self.mod.accept(self.ctx,self.s)
        self.assertEqual(self.remote(),self.published)
        with self.assertRaisesRegex(h.Blocked,'ya se fusionó'):self.review()
        self.assertEqual((self.s['corrections'][0]['status'],(self.fx.back/'src/main/app.txt').read_text()),('withdrawn','corrected backend'))
        self.states();h.finalization_module().worker(self.ctx,self.s['id']);self.reload()
        self.assertEqual(self.s['stage'],'blocked');self.assertIn('guárdalos aparte',self.s['finalizationError'])
        self.fx.git(self.fx.back,'checkout','--','src/main/app.txt');self.assertTrue(self.tick());self.assertEqual(self.s['stage'],'completed')

    def test_one_merged_repository_does_not_prevent_correcting_the_other(self):
        self.states(front='open');(self.fx.web/'app.txt').write_text('corrected frontend');self.assertFalse(self.tick())
        self.assertEqual(list(self.confirm()['repositories']),['front']);self.finish()

    def synchronized(self):
        self.sync=h.runtime_module('synchronization');self.sync.initialize(self.ctx,self.s)

    def advance(self):
        (self.fx.root/'remote.txt').write_text('another merged PR');self.fx.git(self.fx.root,'add','remote.txt');self.fx.git(self.fx.root,'commit','-qm','Other feature')
        self.fx.git(self.fx.root,'push','-q','origin','main')

    def test_update_branch_merge_is_adopted_before_integrating_the_new_base(self):
        self.synchronized();self.advance();head=self.push(merge='origin/main')
        self.assertEqual(self.confirm()['origin'],'pull_request');self.assertEqual((self.fx.back/'remote.txt').read_text(),'another merged PR')
        with self.assertRaisesRegex(h.InfrastructureBlocked,'sync'):self.tick()
        self.assertEqual(self.sync.sync(self.ctx,self.s)['status'],'integrated')
        self.assertEqual((self.s['stage'],self.fx.git(self.fx.back,'rev-parse','HEAD'),self.item()['publishedCommit']),('implementing',head,head))

    def test_local_correction_waits_for_a_new_base_and_keeps_the_edits(self):
        self.synchronized();self.advance();self.edit()
        with self.assertRaisesRegex(h.InfrastructureBlocked,'sync'):self.review()
        self.assertEqual(self.sync.sync(self.ctx,self.s)['status'],'integrated')
        self.assertEqual(((self.fx.back/'src/main/app.txt').read_text(),(self.fx.back/'remote.txt').read_text()),('corrected backend','another merged PR'))
        with self.assertRaisesRegex(h.Blocked,'flujo normal'):self.review()

    def test_base_moving_after_confirming_is_solved_by_sync(self):
        self.synchronized();self.edit();shown=self.review();self.say(shown['reply']);self.interrupted('publication_commit_back');self.advance()
        with self.assertRaises(h.InfrastructureBlocked):self.tick()
        self.assertEqual(self.sync.sync(self.ctx,self.s)['status'],'integrated')
        self.assertEqual((self.s['corrections'][0]['status'],(self.fx.back/'src/main/app.txt').read_text(),self.s['stage']),('withdrawn','corrected backend','implementing'))

    def test_feedback_takes_over_an_unfinished_correction(self):
        for origin in ('worktree','pull_request'):
            with self.subTest(origin=origin):
                if origin=='worktree':self.edit(origin)
                else:
                    self.s.update(approval={'version':'approved'},stage='documenting',qa={'criteria':[]});self.fx.refreeze();self.fx.publish();self.push(('src/main/app.txt',origin))
                shown=self.review();self.say(shown['reply']);self.interrupted('publication_commit_back' if origin=='worktree' else 'correction_adopted_back')
                h.feedback(self.s,'Something bigger')
                self.assertEqual((self.s['stage'],(self.fx.back/'src/main/app.txt').read_text(),h.pending_correction(self.s)),('implementing',origin,None))
                self.assertEqual((self.fx.git(self.fx.back,'rev-parse','HEAD'),self.s['corrections'][-1]['review']),(self.remote(),'full'))

    def test_recheck_takes_over_an_unfinished_correction(self):
        self.edit();shown=self.review();self.say(shown['reply']);self.interrupted('publication_commit_back')
        with patch.object(h,'verify') as verify:h.recheck(self.s)
        verify.assert_called_once();self.assertIsNone(h.pending_correction(self.s))
        self.assertEqual((self.fx.git(self.fx.back,'rev-parse','HEAD'),(self.fx.back/'src/main/app.txt').read_text()),(self.published,'corrected backend'))

    def test_feedback_waits_for_a_decision_about_commits_of_the_pr(self):
        head=self.push(('src/main/new.txt','added'))
        for back in (lambda:h.feedback(self.s,'Something else'),lambda:h.recheck(self.s)):
            with self.assertRaisesRegex(h.Blocked,'review-correction'):back()
        self.assertEqual((self.item()['commit'],self.s['stage']),(self.published,'awaiting_merge'))
        self.confirm();h.feedback(self.s,'Something else');self.assertEqual((self.s['stage'],self.item()['publishedCommit']),('implementing',head))

    def test_a_partly_merged_delivery_never_returns_to_implementation(self):
        self.synchronized();self.states(back='open',front='merged');h.save(self.s,'fixture')
        for back in (lambda:h.feedback(self.s,'Something else'),lambda:h.recheck(self.s)):
            with self.assertRaisesRegex(h.Blocked,'ya se fusionó.*otro trabajo'):back()
        self.reload();self.assertEqual((self.s['stage'],self.s['cycles']),('awaiting_merge',0))
        self.migrations();self.edit('select 1;','migrations/V1.sql')
        with self.assertRaisesRegex(h.Blocked,'necesita otro trabajo. Guárdala aparte'):self.review()
        (self.fx.back/'migrations/V1.sql').unlink();head=self.push(('migrations/V1.sql','select 1;'))
        with self.assertRaisesRegex(h.Blocked,'deja la del PR en '+self.published[:12]):self.review()
        self.assertEqual((self.item()['commit'],self.remote()),(self.published,head))
        self.push(force=self.published);self.edit();self.confirm()
        self.assertFalse(self.tick());self.edit('too late');self.states()
        with self.assertRaisesRegex(h.Blocked,'guárdalos aparte'):self.tick()
        self.s.update(stage='blocked',blockedPhase='cleaning')
        with self.assertRaisesRegex(h.Blocked,'termina este cierre con finalize'):h.feedback(self.s,'Something else')
        self.edit();self.assertTrue(self.tick());self.assertEqual(self.s['stage'],'completed')

    def test_a_sibling_merged_while_a_later_delivery_is_interrupted_does_not_ask_for_sync(self):
        self.synchronized();h.feedback(self.s,'Something else');self.edit('second cycle')
        self.s.update(approval={'version':'approved'},stage='documenting',qa={'criteria':[]});self.fx.refreeze()
        with patch.object(self.fake,'ensure_pr',side_effect=h.Blocked('GitHub unavailable')),self.assertRaises(h.Blocked):self.fx.publish()
        (self.fx.front/'merged.txt').write_text('own merge');self.fx.git(self.fx.front,'add','merged.txt');self.fx.git(self.fx.front,'commit','-qm','Merged PR');self.fx.git(self.fx.front,'push','-q','origin','main')
        self.states(back='open',front='merged');self.assertFalse(self.tick());self.assertEqual(self.s['stage'],'awaiting_merge')
        self.states();self.assertTrue(self.tick())

    def test_a_sibling_merged_after_confirming_migrations_leaves_the_decision_to_the_user(self):
        self.synchronized();self.migrations();h.save(self.s,'fixture')
        head=self.push(('migrations/V1.sql','select 1;'));shown=self.review();self.say(shown['reply'])
        with patch.object(self.mod,'void',side_effect=KeyboardInterrupt),self.assertRaises(KeyboardInterrupt):self.mod.accept(self.ctx,self.s)
        self.states(back='open',front='merged');h.finalization_module().worker(self.ctx,self.s['id']);self.reload()
        self.assertEqual((self.s['stage'],self.s['blockedPhase'],self.item()['commit'],self.s['corrections'][0]['status']),('blocked','awaiting_ci',head,'published'))
        self.assertIn('no pasaron QA en este trabajo',self.s['finalizationError'])
        self.assertFalse(self.tick());self.states();self.assertTrue(self.tick())

    def test_feedback_works_without_a_connection(self):
        remote=self.fx.root/'.harness/remote-back.git';remote.rename(remote.with_suffix('.offline'))
        h.feedback(self.s,'Something else');self.assertEqual((self.s['stage'],self.item()['publishedCommit']),('implementing',self.published))

    def test_commits_pushed_during_a_later_cycle_are_never_overwritten(self):
        h.feedback(self.s,'Something else');head=self.push(('src/main/new.txt','added'));self.edit()
        with self.assertRaisesRegex(h.Blocked,'otra rama'):self.review()
        self.s.update(approval={'version':'approved'},stage='documenting',qa={'criteria':[]});self.fx.refreeze()
        with self.assertRaisesRegex(h.Blocked,'deja la del PR en '+self.published[:12]):self.fx.publish()
        self.assertEqual(self.remote(),head);self.push(force=self.published);self.fx.publish();self.finish()

    def test_commits_pushed_during_a_later_cycle_are_adopted_when_the_job_adds_none_there(self):
        h.feedback(self.s,'Something else');head=self.push(('src/main/new.txt','added'));(self.fx.web/'app.txt').write_text('corrected frontend')
        self.s.update(approval={'version':'approved'},stage='documenting',qa={'criteria':[]});self.fx.refreeze();self.fx.publish()
        self.assertEqual(self.s['stage'],'awaiting_ci')
        with self.assertRaisesRegex(h.Blocked,'remote changed'):self.tick()
        self.assertEqual(self.confirm()['origin'],'pull_request');self.assertEqual(self.item()['commit'],head);self.finish()

    def test_partly_delivered_correction_keeps_what_reached_its_pr(self):
        hook=self.fx.front/'.git/hooks/pre-push';hook.write_text('#!/bin/sh\nexit 1\n');hook.chmod(0o755)
        self.edit();(self.fx.web/'app.txt').write_text('rejected frontend');front=self.item('front')['commit'];shown=self.review()
        self.assertEqual(set(shown['repositories']),{'back','front'});self.say(shown['reply'])
        with self.assertRaises(h.Blocked):self.mod.accept(self.ctx,self.s)
        head=self.remote();self.assertNotEqual(head,self.published);self.assertEqual(self.remote('front'),front)
        (self.fx.web/'app.txt').write_text('corrected frontend');shown=self.review();self.assertEqual(list(shown['repositories']),['front'])
        first=self.s['corrections'][0]['repos'];self.assertEqual((first['back']['to'],first['front']['to'],first['front']['withdrawn']),(head,None,True))
        hook.unlink();self.say(shown['reply']);self.mod.accept(self.ctx,self.s)
        self.assertEqual((self.item()['commit'],self.fx.git(self.fx.web,'rev-parse','HEAD^')),(head,front));self.finish()

    def test_reviewing_again_a_delivered_correction_only_needs_finalize(self):
        self.edit();shown=self.review();self.say(shown['reply'])
        with patch.object(self.fake,'ensure_pr',side_effect=h.Blocked('GitHub unavailable')),self.assertRaises(h.Blocked):self.mod.accept(self.ctx,self.s)
        with self.assertRaisesRegex(h.Blocked,'No hay nada que corregir'):self.review()
        self.reload();self.assertIn('ya estaba en su PR',self.s['finalizationError']);self.assertEqual(self.s['corrections'][0]['status'],'published')
        self.finish()

    def test_edits_made_while_an_adoption_was_interrupted_are_never_overwritten(self):
        ignored=self.fx.back/'.gitignore';added=self.fx.back/'src/main/new.txt'
        head=self.push(('.gitignore','logs/\n'+self.fx.git(self.fx.root,'show','main:.gitignore')+'\n'),('src/main/new.txt','added'))
        shown=self.review();self.say(shown['reply'])
        with patch.object(self.mod,'void',side_effect=KeyboardInterrupt),self.assertRaises(KeyboardInterrupt):self.mod.accept(self.ctx,self.s)
        self.reload();ignored.write_text('mine/\n'+ignored.read_text());added.write_text('mine')
        for path,restore in ((ignored,lambda:self.fx.git(self.fx.back,'checkout','HEAD','--','.gitignore')),(added,added.unlink)):
            with self.assertRaisesRegex(h.Blocked,'Se editó .*'+path.name+'.*finalize'):self.tick()
            self.assertIn('mine',path.read_text());restore()
        self.assertFalse(self.tick());self.assertEqual((self.item()['commit'],self.s['stage'],added.read_text()),(head,'awaiting_merge','added'))
        self.assertTrue(ignored.read_text().startswith('logs/'));self.assertIn('.harness-parent.json',ignored.read_text());self.finish()

    def test_unused_confirmation_dies_with_feedback(self):
        self.edit();shown=self.review();self.say(shown['reply']);h.feedback(self.s,'Something bigger')
        self.assertNotIn('correctionRequest',self.s);self.assertFalse((h.jobdir(self.s['id'])/'correction-consent.json').exists())
        with self.assertRaises(h.Blocked):self.say(shown['reply'])

    def test_gate_explains_every_other_stage(self):
        for phase,stage,reason in (('publishing','blocked','finalize'),('cleaning','blocked','otro trabajo'),('completed','completed','otro trabajo'),('prepared','implementing','flujo normal')):
            with self.subTest(phase=phase):
                self.s['publication']['phase']=phase;self.s['stage']=stage
                with self.assertRaisesRegex(h.Blocked,reason):self.review()
        self.s['publication']['repos']={}
        with self.assertRaisesRegex(h.Blocked,'no tiene un PR'):self.review()

    def test_restoring_a_file_with_git_is_not_a_pending_change(self):
        for path in ('.gitignore','src/main/app.txt'):self.fx.git(self.fx.back,'checkout','--',path)
        (self.fx.back/'src/main/app.txt').chmod(0o600)
        self.assertEqual(self.fx.pub.drift(self.ctx,self.item()),[])
        (self.fx.back/'src/main/app.txt').chmod(0o755);self.assertEqual(self.fx.pub.drift(self.ctx,self.item()),['src/main/app.txt'])

    def test_confirmed_commit_starts_its_own_ci_wait(self):
        self.s['publication']['phase']='awaiting_ci';h.save(self.s,'fixture');self.fake.ci_state='pending';calls=[]
        clean=h.finalization_module()
        def corrected(seconds):
            calls.append(seconds);self.reload()
            if len(calls)==1:self.edit();self.confirm()
            else:self.fake.ci_state='passed';self.states()
        clock=Mock(wraps=time);clock.monotonic.side_effect=[0,3000,3700,3701];clock.sleep.side_effect=corrected
        with patch.object(clean,'time',clock):clean.worker(self.ctx,self.s['id'])
        self.reload();self.assertEqual(self.s['stage'],'completed')

    def test_red_optional_checks_are_shown_once_and_never_block(self):
        self.fake.red[str(self.fx.root)]=[RED]
        for _ in range(3):self.assertFalse(self.tick())
        self.assertEqual(self.events().count('optional_checks_changed_back'),1);self.assertEqual(self.s['stage'],'awaiting_merge')
        for value in (h.diagnostic(self.s)['publication'],h.brief(self.s)['publication']):
            rows=value.get('repositories') or value['pullRequests']
            self.assertEqual(rows['back']['redOptionalChecks'],[RED]);self.assertEqual(rows['front']['redOptionalChecks'],[]);self.assertIn('review-correction',value['notice'])
        with patch.object(self.fake,'optional_checks',side_effect=h.Blocked('GitHub unavailable')):self.assertFalse(self.tick())
        self.assertEqual(self.item()['optionalChecks']['failed'],[RED])
        self.edit();self.confirm();self.assertNotIn('notice',h.diagnostic(self.s)['publication']);self.fake.red={}
        self.assertFalse(self.tick());self.assertEqual(self.events().count('optional_checks_changed_back'),1)
        self.fake.red[str(self.fx.root)]=[RED];self.assertFalse(self.tick());self.assertEqual(self.events().count('optional_checks_changed_back'),2)
        self.states();self.assertTrue(self.tick())

    def test_a_check_that_recovers_is_no_longer_reported(self):
        self.fake.red[str(self.fx.root)]=[RED];self.assertFalse(self.tick());self.fake.red={};self.assertFalse(self.tick())
        self.assertEqual(self.events().count('optional_checks_changed_back'),2);self.assertNotIn('notice',h.brief(self.s)['publication'])

    def test_conversation_can_be_recovered_while_waiting_for_the_merge(self):
        self.edit();shown=self.review()
        with patch.object(self.chat,'ready'),patch.object(self.chat,'require_released'):
            request=self.chat.recover_request(self.ctx,self.s,OTHER);self.say(request['reply'],OTHER);self.reload()
            self.chat.accept_recovery(self.ctx,self.s,OTHER)
        self.assertNotIn('correctionRequest',self.s)
        with self.assertRaises(h.Blocked):self.say(shown['reply'],OTHER)
        again=self.mod.review(self.ctx,self.s,OTHER);self.say(again['reply'],OTHER);self.mod.accept(self.ctx,self.s);self.assertEqual(self.s['stage'],'awaiting_ci')

    def test_command_line_reviews_accepts_and_restarts_the_closure(self):
        def run(*args):
            with patch('sys.argv',['harness.py',*args]),patch('sys.stdout',new_callable=io.StringIO) as shown,\
                 patch.object(h,'finalization_module',return_value=self.fx.clean),patch.object(self.fx.clean,'start') as start:
                self.assertEqual(h.main(),0)
            return shown.getvalue(),start.call_count
        self.edit();text,started=run('review-correction','test-one','--session-id',SID);shown=json.loads(text);self.assertEqual(started,0)
        self.say(shown['reply']);text,started=run('accept-correction','test-one')
        result=json.loads(text.splitlines()[-1]);self.assertEqual((result['stage'],started),('awaiting_ci',1))
        self.assertEqual(result['publication']['corrections'][0]['repositories']['back']['files'],['M src/main/app.txt (+1 -1)'])

    def test_commands_wait_for_the_closure_poll_and_others_do_not(self):
        ready=threading.Event()
        def hold():
            with h.lock('job-busy'):ready.set();time.sleep(.4)
        other=threading.Thread(target=hold);other.start();ready.wait()
        with self.assertRaises(h.Blocked):
            with h.lock('job-busy',blocking=False):pass
        with h.lock('job-busy',blocking=False,wait=5):pass
        other.join()

    def test_agents_cannot_confirm_or_edit_the_consent(self):
        rules=json.loads(portable.installer.conversation_settings(self.fx.root))['permissions']['deny']
        bundled=json.loads((Path(portable.existing.MODULE).parent/'claude-settings.json').read_text())['permissions']['deny']
        for deny in (rules,bundled):
            self.assertTrue(any(fnmatch.fnmatch('Bash(python3 harness/harness.py approve-correction job)',v) for v in deny))
            for tool in ('Edit','Write'):
                for path in ('harness/correction.py','.harness/runs/job/correction-consent.json'):
                    self.assertTrue(any(fnmatch.fnmatch(f'{tool}(project/{path})',v) for v in deny),(tool,path))


class OptionalCheckTests(unittest.TestCase):
    def setUp(self):
        import importlib.util
        path=Path(portable.existing.MODULE).parent/'github.py';spec=importlib.util.spec_from_file_location('correction_github',path)
        self.g=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.g);self.ctx=h.CoreContext()
        self.item={'github':{'repository':'owner/repo','base':'main'},'pr':{'number':1},'commit':'sha','branch':'feature',
                   'ci':{'commit':'sha','details':[{'workflow':'ci.yml','status':'passed','runId':5},{'check':'required','status':'failed'}]}}
        self.policy={'base':'main','workflows':['ci.yml'],'requiredChecks':['declared']};self.runs=[];self.statuses=[]

    def check(self,name,conclusion='failure',at='2026-01-01T00:00:00Z',**extra):
        return dict({'id':9,'name':name,'status':'completed' if conclusion else 'in_progress','conclusion':conclusion,'completed_at':at,
                     'details_url':'https://example.invalid/'+name,'output':{'title':'Two  issues'}},**extra)

    def read(self):
        def api(ctx,endpoint):
            self.assertIn('/commits/sha/',endpoint)
            return {'check_runs':self.runs} if '/check-runs' in endpoint else self.statuses
        with patch.object(self.g,'api',side_effect=api):return self.g.optional_checks(self.ctx,self.item,self.policy)

    def test_only_red_checks_that_nobody_requires_are_listed_with_their_link(self):
        self.runs=[self.check('analysis'),self.check('fine','success'),self.check('neutral','neutral'),self.check('running',None),self.check('required'),self.check('declared')]
        self.statuses=[{'context':'coverage','state':'failure','description':'70%','target_url':'https://example.invalid/c','updated_at':'2026-01-01'},{'context':'other','state':'pending','updated_at':'2026-01-01'}]
        self.assertEqual(self.read(),[{'name':'analysis','detail':'Two issues','id':9,'url':'https://example.invalid/analysis'},
                                      {'name':'coverage','detail':'70%','id':None,'url':'https://example.invalid/c'}])

    def test_the_latest_run_of_a_check_wins(self):
        self.runs=[self.check('analysis','success','2026-01-02T00:00:00Z'),self.check('analysis')];self.assertEqual(self.read(),[])
        self.runs=[self.check('analysis','success'),self.check('analysis','timed_out','2026-01-02T00:00:00Z')];self.assertEqual(len(self.read()),1)

    def test_jobs_of_an_unfinished_required_workflow_are_not_repeated(self):
        self.runs=[self.check('unit',details_url='https://github.com/owner/repo/actions/runs/5/job/1')]
        self.assertEqual(len(self.read()),1);self.item['ci']['details'][0]['status']='failed';self.assertEqual(self.read(),[])

    def test_links_that_are_not_https_are_dropped(self):
        self.runs=[self.check('analysis',details_url='javascript:alert(1)')];self.assertIsNone(self.read()[0]['url'])

    def test_live_position_follows_the_pr_whoever_pushed(self):
        pr={'number':1,'state':'open','head':{'sha':'later'},'base':{'ref':'main','repo':{'full_name':'owner/repo'}}}
        with patch.object(self.g,'api',return_value=pr):
            self.assertEqual(self.g.position(self.ctx,self.item,self.policy),('open','later'))
            pr['base']['ref']='other'
            with self.assertRaises(h.Blocked):self.g.position(self.ctx,self.item,self.policy)
            pr.update(state='closed');pr['base']['ref']='main'
            with self.assertRaisesRegex(h.Blocked,'cerrado sin fusionar'):self.g.position(self.ctx,self.item,self.policy)

    def test_an_existing_pr_may_show_its_previous_commit_for_a_moment(self):
        heads=['old','old','sha'];state={'publication':{'repos':{'main':self.item},'policy':{'repositories':{'main':self.policy}}}}
        def api(ctx,endpoint):
            if '/pulls?' in endpoint:return [{'number':1}]
            return {'number':1,'state':'open','html_url':'https://example.invalid/1','head':{'sha':heads.pop(0) if len(heads)>1 else heads[0]},'base':{'ref':'main','repo':{'full_name':'owner/repo'}}}
        with patch.object(self.g,'api',side_effect=api),patch.object(self.g.time,'sleep') as wait:
            self.assertEqual(self.g.ensure_pr(self.ctx,state,'main'),{'number':1,'url':'https://example.invalid/1'});self.assertEqual(wait.call_count,2)
            heads[:]=['old']
            with self.assertRaisesRegex(h.Blocked,'cambió después de publicar'):self.g.ensure_pr(self.ctx,state,'main')


if __name__=='__main__':unittest.main()
