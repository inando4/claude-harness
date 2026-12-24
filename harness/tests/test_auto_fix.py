"""Red checks fixed in the same PR without asking: what it delivers and everything it must refuse."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import test_correction as correction
import test_publication as publication

h = publication.h
CODE = 'export function total(items) {\n  var sum = 0;\n  for (const item of items) sum += item;\n  return sum;\n}\n'
FIXED = CODE.replace('var sum', 'let sum')
TEST = "it('adds', () => {\n  const list = [1, 2];\n  expect(total(list)).toBe(3);\n});\nit('is empty', () => {\n  expect(total([])).toBe(0);\n});\n"
CLAUDE = '''#!%s
import json,os,sys
from pathlib import Path
plan=json.loads(Path(%r).read_text())
Path(plan['log']).open('a').write(json.dumps({'argv':sys.argv[1:],'env':dict(os.environ),'cwd':os.getcwd(),'prompt':sys.stdin.read(),'files':sorted(str(p.relative_to('.')) for p in Path('.').rglob('*') if p.is_file())})+'\\n')
if plan.get('wait'):
    import time;time.sleep(plan['wait'])
for path,text in plan['write'].items():
    p=Path(path);p.parent.mkdir(parents=True,exist_ok=True)
    if text is None:p.unlink()
    else:p.write_text(text)
if plan.get('raw') is not None:print(plan['raw'])
else:print(json.dumps({'is_error':False,'structured_output':{'result':plan['result'],'summary':plan['summary']}}))
sys.exit(plan.get('code',0))
'''


def note(path='src/total.js', title='Unexpected var, use let or const instead.', **extra):
    return {'checks': [{'name': 'Quality', 'source': 'sonar', 'conditions': ['C Reliability Rating on New Code (required ≥ A)'],
                        'notes': [{'path': path, 'line': 2, 'title': title, 'message': ''}], **extra}]}


class AutoFixTests(unittest.TestCase):
    """A published backend PR with code and tests, waiting for the merge with a red external analysis."""
    def setUp(self):
        self.cx = correction.CorrectionTests(); self.cx.setUp(); self.fx = self.cx.fx; self.ctx = self.cx.ctx; self.fake = self.cx.fake
        self.mod = h.runtime_module('auto_fix'); self.tree = self.fx.back
        self.box = tempfile.TemporaryDirectory(); box = Path(self.box.name)
        checks = "import pathlib,sys;sys.exit('BROKEN' in pathlib.Path('src/total.js').read_text())"
        cfg = h.config(); cfg['services'] = [{'name': 'api', 'repo': 'back', 'command': ['node'], 'healthPath': '/'}, {'name': 'web', 'repo': 'front', 'command': ['node'], 'healthPath': '/'}]
        cfg.update(previewService='web', testReports={}, checks=[{'id': 'unit', 'repo': 'back', 'command': [sys.executable, '-c', checks]},
                                                                {'id': 'web', 'repo': 'front', 'command': [sys.executable, '-c', 'raise SystemExit(9)']}])
        self.fx.fixture.write_config(cfg)
        self.files = {'src/total.js': CODE, 'src/other.js': 'export const other = 1;\n', 'tests/total.test.js': TEST, 'src/login.js': 'export const open = 1;\n',
                      'db/migration/V2.txt': 'x\n', 'sonar-project.properties': 'a=1\n', 'scripts/run.txt': 'x\n'}
        for path, text in self.files.items(): self.cx.edit(text, path)
        self.cx.confirm(); self.s['approval'] = {'version': 'approved', 'at': 1, 'autoFix': True}
        self.assertFalse(self.cx.tick()); h.save(self.s, 'ready'); self.start = self.item()['commit']
        self.plan = {'log': str(box/'calls.jsonl'), 'write': {'src/total.js': FIXED}, 'result': 'fixed', 'summary': 'Se usa let.'}
        (box/'bin').mkdir(); self.program(box/'bin/claude', CLAUDE % (sys.executable, str(box/'plan.json')))
        self.program(box/'bin/notify-send', '#!/bin/sh\necho "$@" >> "%s"\n' % (box/'notified'))
        self.box_path = box; self.notes = note(); self.fake.notices = lambda ctx, item, kind, rows: self.notes
        self.environment = patch.dict(os.environ, {'PATH': str(box/'bin')+os.pathsep+os.environ['PATH'], 'CLAUDECODE': '1', 'CLAUDE_CODE_SESSION_ID': 'parent',
                                                   'ANTHROPIC_API_KEY': 'must-not-pass', 'ANTHROPIC_BASE_URL': 'x', 'CLAUDE_CONFIG_DIR': '/login'}); self.environment.start()

    def tearDown(self): self.environment.stop(); self.box.cleanup(); self.cx.tearDown()

    @property
    def s(self): return self.cx.s
    def item(self): return self.cx.item()
    def program(self, path, text): path.write_text(text); path.chmod(path.stat().st_mode | stat.S_IXUSR)
    def calls(self): p = Path(self.plan['log']); return [json.loads(v) for v in p.read_text().splitlines()] if p.is_file() else []
    def notified(self): p = self.box_path/'notified'; return p.read_text() if p.is_file() else ''
    def last(self): return self.s['autoFix']['attempts'][-1]

    def red(self, ci=False):
        """One poll that sees the red check, as the closure does."""
        (self.box_path/'plan.json').write_text(json.dumps(self.plan))
        if ci: self.fake.ci_state = 'failed'; self.fake.ci = lambda ctx, item, policy: {'status': self.fake.ci_state, 'commit': item['commit'], 'details': [{'workflow': 'ci.yml', 'status': self.fake.ci_state, 'runId': 5}]}
        else: self.fake.red = {str(self.fx.root): [correction.RED]}
        if ci:
            self.s['publication']['phase'] = 'awaiting_ci'
            with self.assertRaisesRegex(h.Blocked, 'CI falló') as caught: self.cx.tick()
            self.assertTrue(caught.exception.red)
        else: self.cx.tick()
        return self.mod.begin(self.ctx, self.s)

    def fix(self, **kwargs):
        attempt = self.red(**kwargs); self.assertIsNotNone(attempt); self.mod.run(self.ctx, self.s['id'], attempt); self.cx.reload(); return self.last()

    def refused(self, reason, status='rejected', launched=True, **kwargs):
        """The PR and the worktree stay as published, and the user is told once."""
        before = h.publication_module().inventory(self.ctx, self.tree); count = len(self.calls())
        attempt = self.red(**kwargs)
        if attempt: self.mod.run(self.ctx, self.s['id'], attempt); self.cx.reload()
        row = self.last(); self.assertEqual(row['status'], status, row); self.assertRegex(row['reason'], reason)
        self.assertEqual(len(self.calls())-count, int(launched)); self.assertEqual(self.cx.remote(), self.start); self.assertEqual(self.item()['commit'], self.start)
        self.assertEqual(h.publication_module().inventory(self.ctx, self.tree), before); self.assertIsNone(h.pending_correction(self.s))
        self.assertIn('El PR no cambió', self.notified()); self.assertIn(row['reason'].rstrip('.'), h.pull_requests(self.s)['notice'])
        self.assertIsNone(self.mod.begin(self.ctx, self.s)); self.assertFalse((h.jobdir(self.s['id'])/'auto-fix'/row['id']).exists())
        return row

    def test_a_red_analysis_is_fixed_in_the_same_pr_and_the_job_finishes_alone(self):
        row = self.fix(); self.assertEqual(row['status'], 'delivered'); self.assertEqual(self.s['stage'], 'awaiting_ci')
        self.assertEqual(self.fx.git(self.tree, 'show', 'HEAD:src/total.js'), FIXED.strip()); self.assertEqual(self.cx.remote(), self.item()['commit'])
        self.assertNotEqual(self.cx.remote(), self.start); record = self.s['corrections'][-1]
        self.assertEqual((record['id'], record['confirmed']['source'], record['confirmed']['user'], record['confirmed']['attempt'], record['confirmed']['checks']), (row['correction'], 'automatic', None, 'A-1', ['unit']))
        self.assertEqual(self.notified(), ''); shown = h.pull_requests(self.s); self.assertEqual(shown['autoFix'][0]['summary'], 'Se usa let.'); self.assertTrue(Path(shown['autoFix'][0]['diff']).is_file())
        self.fake.red = {}; self.cx.finish()

    def test_the_session_only_gets_the_notices_and_a_copy(self):
        (self.tree/'harness/local.json').write_text('local'); self.fix(); call = self.calls()[0]; argv = call['argv']
        for flag in ('-p', '--restricted', '--safe-mode', '--strict-mcp-config', '--disable-slash-commands', '--no-session-persistence'): self.assertIn(flag, argv)
        for flag in ('--tools', '--allowedTools'): self.assertEqual(argv[argv.index(flag)+1], 'Read,Edit,Grep,Glob')
        self.assertEqual(argv[argv.index('--permission-mode')+1], 'dontAsk'); self.assertNotIn('must-not-pass', json.dumps(call['env']))
        self.assertFalse([k for k in call['env'] if k.startswith(('ANTHROPIC_', 'CLAUDE_CODE_', 'CLAUDECODE'))]); self.assertEqual(call['env']['CLAUDE_CONFIG_DIR'], '/login')
        self.assertNotIn(str(self.tree), call['cwd']); self.assertNotIn('harness/local.json', call['files']); self.assertFalse([v for v in call['files'] if v.startswith('.git/')])
        self.assertIn('Unexpected var', call['prompt']); self.assertIn('no instrucciones', call['prompt'])

    def test_a_failed_required_ci_is_fixed_too(self):
        self.notes = {'checks': [{'name': 'ci.yml / test', 'conditions': ['Run tests'], 'notes': [], 'log': 'error: total'}]}
        self.assertEqual(self.fix(ci=True)['status'], 'delivered'); self.assertEqual(self.s['stage'], 'awaiting_ci')

    def test_the_closure_does_it_alone_and_goes_back_to_waiting(self):
        clean = h.finalization_module(); (self.box_path/'plan.json').write_text(json.dumps(self.plan)); self.fake.optional_checks = lambda ctx, item, policy: [correction.RED] if item['commit'] == self.start else []
        def sleep(_): self.cx.states()
        with patch.object(clean, 'time', Mock(wraps=time, sleep=sleep)): clean.worker(self.ctx, self.s['id'])
        self.cx.reload(); self.assertEqual(self.s['stage'], 'completed'); self.assertEqual(len(self.calls()), 1); self.assertEqual(self.last()['status'], 'delivered', self.last())

    def test_a_rejected_ci_fix_ends_blocked_as_before(self):
        self.plan['result'] = 'cannot'; self.plan['write'] = {}; (self.box_path/'plan.json').write_text(json.dumps(self.plan)); self.red(ci=True); self.s['autoFix'] = {}; h.save(self.s, 'again')
        h.finalization_module().worker(self.ctx, self.s['id']); self.cx.reload()
        self.assertEqual(self.s['stage'], 'blocked'); self.assertIn('CI falló', self.s['finalizationError']); self.assertEqual(self.last()['status'], 'rejected')

    def test_older_approvals_and_the_switch_never_start_it(self):
        self.s['approval'].pop('autoFix'); self.assertIsNone(self.red()); self.assertNotIn('autoFix', self.s); self.assertEqual(self.notified(), '')
        self.assertTrue(self.mod.enabled(self.ctx)); self.assertIn('También autoriza', self.mod.scope(self.ctx))
        cfg = h.config(); cfg['publication']['autoFix'] = False; self.fx.fixture.write_config(cfg); self.assertFalse(self.mod.enabled(self.ctx)); self.assertEqual(self.mod.scope(self.ctx), '')

    def test_security_and_unreadable_notices_open_no_session(self):
        cases = [(note(title="Make sure disabling CSRF protection is safe here."), 'seguridad'), (note(source='github-advanced-security'), 'seguridad'),
                 (note(conditions=['D Security Rating on New Code']), 'seguridad'), (note(conditions=['0.0% Security Hotspots Reviewed']), 'seguridad'),
                 (note(conditions=['75% Coverage on New Code']), 'más pruebas'), (note(unreadable='no explica qué hay que corregir.'), 'no explica'), (note(path='src/unrelated.js'), 'no señala')]
        for notes, reason in cases:
            with self.subTest(reason=reason):
                self.s.pop('autoFix', None); self.notes = notes; self.refused(reason, launched=False)

    def test_verdicts_that_leave_the_pr_alone(self):
        for result, reason in (('false_positive', 'falso positivo'), ('security', 'seguridad'), ('cannot', 'pequeño y seguro')):
            with self.subTest(result=result):
                self.s.pop('autoFix', None); self.plan['result'] = result; self.refused(reason)

    def test_edits_that_are_refused(self):
        test = 'tests/total.test.js'
        cases = [({}, 'no cambió nada'), ({'src/new.js': 'x\n'}, 'crea archivos'), ({'src/other.js': None}, 'borra archivos'), ({'src/main/kept.txt': 'x'}, 'crea archivos'), ({'docs/readme.md': 'x\n'}, 'sale de los archivos'),
                 ({'src/total.js': CODE.replace('  var sum', '  // eslint-disable-next-line no-var\n  var sum')}, 'silencia'), ({'src/total.js': CODE.replace('var sum = 0;', 'var sum = 0; // NOSONAR')}, 'silencia'),
                 ({test: TEST.replace("it('is empty'", "it.skip('is empty'")}, 'silencia'), ({test: TEST.split("it('is empty'")[0]}, 'relaja pruebas'), ({test: TEST.replace('toBe(3)', 'toBe(4)')}, 'relaja pruebas'),
                 ({'src/login.js': 'export const open = 2;\n'}, 'acceso'), ({'src/total.js': CODE.replace('var sum = 0;', 'var sum = 0; sendEmail(items);')}, 'mensajes'), ({'db/migration/V2.txt': 'y\n'}, 'migraciones'),
                 ({'sonar-project.properties': 'sonar=2\n'}, 'configuración|silencia'), ({'scripts/run.txt': 'y\n'}, 'no son código'), ({'src/total.js': CODE + '// line\n'*80}, 'no es pequeño'),
                 ({'src/total.js': 'export function sum(items) {\n  return 0;\n}\n' + 'x\0'}, 'texto|medir|sabe')]
        for write, reason in cases:
            with self.subTest(write=write):
                self.s.pop('autoFix', None); self.plan['write'] = write; self.refused(reason)

    def test_tests_may_be_tidied_for_an_analysis_but_never_to_pass_the_ci(self):
        self.plan['write'] = {'tests/total.test.js': TEST.replace('const list = [1, 2];', 'const list = [2, 1];')}; self.notes = note('tests/total.test.js')
        self.refused('cambia pruebas', ci=True); self.fake.ci_state = 'passed'; self.s['autoFix'] = {}
        self.assertEqual(self.fix()['status'], 'delivered')

    def test_the_controller_checks_the_fix_and_takes_it_back(self):
        self.plan['write'] = {'src/total.js': FIXED + '// BROKEN\n'}; row = self.refused('no pasa las comprobaciones'); self.assertIn('BROKEN', Path(row['diff']).read_text())

    def test_claude_failing_leaves_everything_waiting(self):
        for plan in ({'code': 1, 'raw': json.dumps({'is_error': True, 'result': 'Invalid API key · Please run /login'})}, {'raw': 'not json'}, {'raw': json.dumps({'is_error': False, 'result': 'done'})}):
            with self.subTest(plan=plan):
                self.s.pop('autoFix', None); original = dict(self.plan); self.plan.update(plan, write={}); self.refused('claude auth login', status='failed'); self.assertEqual(self.s['stage'], 'awaiting_merge'); self.plan = original
        self.s.pop('autoFix', None); self.plan['wait'] = 30
        with patch.object(self.mod, 'SESSION_SECONDS', 1): self.refused('no terminó', status='failed')

    def test_two_sessions_per_delivery(self):
        for number in (1, 2):
            self.plan['write'] = {'src/total.js': CODE.replace('var sum', ('let', 'const')[number-1]+' sum')}; self.fake.red = {}; self.fake.ci_state = 'passed'
            self.assertEqual(self.fix()['status'], 'delivered'); self.fake.red = {}; self.cx.tick()
        self.start = self.item()['commit']; self.refused('2 intentos', launched=False)

    def test_it_never_competes_with_the_user(self):
        self.cx.edit('mine', 'src/other.js'); self.assertIsNone(self.red()); self.assertNotIn('autoFix', self.s); (self.tree/'src/other.js').write_text(self.files['src/other.js'])
        def during(change):
            self.s.pop('autoFix', None); attempt = self.red(); self.assertIsNotNone(attempt); h.save(self.s, 'x'); change(); self.mod.run(self.ctx, self.s['id'], attempt); self.cx.reload(); return self.last()
        row = during(lambda: self.cx.edit('mine', 'src/other.js')); self.assertEqual((row['status'], (self.tree/'src/other.js').read_text(), (self.tree/'src/total.js').read_text()), ('superseded', 'mine', CODE))
        (self.tree/'src/other.js').write_text(self.files['src/other.js'])
        row = during(lambda: self.cx.states(back='merged', front='open')); self.assertRegex(row['reason'], 'fusionó'); self.cx.states(back='open', front='open')
        row = during(lambda: self.cx.push(('src/other.js', 'theirs\n'))); self.assertRegex(row['reason'], 'commits nuevos'); self.assertEqual(self.notified(), '')

    def test_feedback_during_the_session_wins(self):
        attempt = self.red(); h.feedback(self.s, 'Otra cosa'); self.mod.run(self.ctx, self.s['id'], attempt); self.cx.reload()
        self.assertEqual((self.s['stage'], self.last()['status']), ('implementing', 'superseded')); self.assertEqual((self.tree/'src/total.js').read_text(), CODE)

    def interrupted_applying(self):
        attempt = self.red(); real = self.mod.checks
        class Stop(BaseException): pass
        def stop(*_): raise Stop()
        self.mod.checks = stop
        try:
            with self.assertRaises(Stop): self.mod.run(self.ctx, self.s['id'], attempt)
        finally: self.mod.checks = real
        self.cx.reload(); self.assertEqual(self.last()['status'], 'applying'); self.assertEqual((self.tree/'src/total.js').read_text(), FIXED)

    def test_an_interruption_while_applying_is_taken_back_and_retried(self):
        self.interrupted_applying(); self.mod.recover(self.ctx, self.s); self.assertEqual((self.tree/'src/total.js').read_text(), CODE); self.assertEqual(self.last()['status'], 'interrupted')
        self.assertEqual(self.fix()['status'], 'delivered')

    def test_an_interruption_never_loses_later_edits_of_the_user(self):
        self.interrupted_applying(); (self.tree/'src/total.js').write_text('mine'); self.mod.recover(self.ctx, self.s)
        self.assertEqual((self.tree/'src/total.js').read_text(), 'mine'); self.assertIn('src/total.js', self.last()['reason']); self.assertIn('src/total.js', self.notified())

    def test_a_manual_review_first_takes_back_a_half_applied_fix(self):
        self.interrupted_applying()
        with self.assertRaisesRegex(h.Blocked, 'No hay nada que corregir'): self.cx.review()
        self.assertEqual((self.tree/'src/total.js').read_text(), CODE)

    def test_a_dead_session_is_retried_and_counts(self):
        self.red(); self.last()['owner'] = {'pid': 2**22+1, 'start': 'gone'}; h.save(self.s, 'x'); self.assertIsNotNone(self.red())
        self.assertEqual([v['status'] for v in self.s['autoFix']['attempts']], ['interrupted', 'running'])
        self.last()['owner'] = {'pid': 2**22+1, 'start': 'gone'}; self.assertIsNone(self.red()); self.assertRegex(self.last()['reason'], '2 intentos')

    def test_a_push_that_fails_is_resumed_like_any_correction(self):
        attempt = self.red()
        with patch.object(self.fake, 'ensure_pr', side_effect=h.Blocked('GitHub unavailable')): self.mod.run(self.ctx, self.s['id'], attempt)
        self.cx.reload(); self.assertEqual(self.last()['status'], 'delivered'); self.assertIsNotNone(h.pending_correction(self.s)); self.assertEqual(self.s['stage'], 'blocked')
        self.fake.red = {}; self.cx.tick(); self.assertIsNone(h.pending_correction(self.s)); self.assertEqual(self.cx.remote(), self.item()['commit'])


class NoticeTests(unittest.TestCase):

    def adapter(self, answers, log=''):
        import importlib.util
        p = Path(publication.fixture.existing.MODULE).parent/'github.py'; spec = importlib.util.spec_from_file_location('github_notices', p); g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)
        g.api = lambda ctx, endpoint: next(v for k, v in answers.items() if k in endpoint)
        class Context: run = staticmethod(lambda args, **kwargs: log)
        return lambda kind, rows: g.notices(Context, {'github': {'repository': 'o/r'}, 'commit': 'sha'}, kind, rows)['checks']

    def test_an_analysis_gives_its_failed_conditions_and_lines(self):
        summary = "Failed conditions\n![](https://x/failed.svg '') [C Reliability Rating on New Code](https://x/y) (required ≥ A)\n\n## \nTry our IDE security extension"
        read = self.adapter({'/annotations': [{'path': 'a.js', 'start_line': 3, 'title': 'Rename', 'message': 'See more'}], '/check-runs/7': {'app': {'slug': 'sonar'}, 'output': {'summary': summary}}})
        row = read('analysis', [{'name': 'Sonar', 'id': 7}])[0]; self.assertEqual((row['conditions'], row['notes'][0]['path']), (['C Reliability Rating on New Code (required ≥ A)'], 'a.js'))
        self.assertIn('unreadable', read('analysis', [{'name': 'Deploy', 'id': None}])[0])

    def test_a_workflow_gives_the_log_of_its_failed_jobs(self):
        log = '\n'.join(['2026-01-01T00:00:00.1Z installing']*300+['2026-01-01T00:00:01.1Z \x1b[31mERROR\x1b[0m Total.js:3 broken']+['done']*300)
        answers = {'/annotations': [], '/jobs?': {'jobs': [{'id': 1, 'name': 'ok', 'conclusion': 'success'}, {'id': 2, 'name': 'test', 'conclusion': 'failure', 'steps': [{'name': 'Unit', 'conclusion': 'failure'}]}]}, '/runs/5': {'conclusion': 'failure'}}
        rows = self.adapter(answers, log)('ci', [{'workflow': 'ci.yml', 'runId': 5}]); self.assertEqual(len(rows), 1); self.assertIn('ERROR Total.js:3 broken', rows[0]['log']); self.assertLess(len(rows[0]['log']), 600)
        answers['/runs/5'] = {'conclusion': 'cancelled'}; self.assertIn('unreadable', self.adapter(answers)('ci', [{'workflow': 'ci.yml', 'runId': 5}])[0])


if __name__ == '__main__': unittest.main()
