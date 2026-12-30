import argparse
import json
import shutil
import unittest
from unittest.mock import Mock, patch

import test_harness as existing
import test_setup

h = existing.h
loader = existing.importlib.util.spec_from_file_location('finalization_copy', existing.MODULE.parent/'finalization.py')
finalization = existing.importlib.util.module_from_spec(loader)
loader.loader.exec_module(finalization)

DATABASE = {'provider': 'project', 'schema': 'public', 'ports': ['login', 'db'],
            'start': {'command': ['./copy.sh', 'up', '${DB_COPY}'], 'env': {'PORT_NUMBER': '${DB_PORT_DB}'}},
            'stop': {'command': ['./copy.sh', 'down', '${DB_COPY}']},
            'container': '${DB_COPY}-base', 'environment': 'copies/${DB_COPY}.env', 'testAccount': 'qa@example.invalid'}


class FakeDocker:
    """The project's script and the Docker commands the controller is allowed to use."""

    def __init__(self, root):
        self.root = root; self.rows = {}; self.calls = []; self.host = '127.0.0.1'; self.leaves = False
        self.fails = False; self.connection = 'BASE_URL=postgresql://app:secret@127.0.0.1:5000/postgres\nAPI_HOST=localhost\n'

    def add(self, name, identity=None):
        self.rows[name] = {'Name': '/'+name, 'Id': identity or 'id-'+name, 'Created': str(len(self.rows)), 'State': {'Running': True},
                           'HostConfig': {'NetworkMode': 'bridge', 'PortBindings': {'5432/tcp': [{'HostIp': self.host, 'HostPort': '5000'}]}}}

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        if argv[0] == './copy.sh':
            name = argv[2]
            if argv[1] == 'up':
                self.add(name+'-base')
                if self.fails: raise h.Blocked('start failed')
                self.add(name+'-login')
                path = self.root/f'copies/{name}.env'; path.parent.mkdir(exist_ok=True); path.write_text(self.connection)
            elif not self.leaves:
                for key in [k for k in self.rows if k.startswith(name)]: self.rows.pop(key)
            return ''
        if argv[1] == 'ps': return '\n'.join(self.rows)
        if argv[1] == 'inspect': return json.dumps([self.rows[k] for k in argv[2:]])
        if argv[1] == 'start':
            row = next(v for v in self.rows.values() if v['Id'] == argv[2])
            # A login exits when its database is still stopped.
            row['State']['Running'] = row['Name'].endswith('-base') or self.rows[row['Name'][1:].replace('-login', '-base')]['State']['Running']
            return ''
        if argv[1] == 'exec': return '1'
        raise AssertionError(str(argv))


class DatabaseCopyTests(unittest.TestCase):
    def setUp(self):
        self.fixture = existing.HarnessTests(); self.fixture.setUp()
        self.root = self.fixture.root; self.s = self.fixture.s
        shutil.copy2(existing.MODULE.parent/'database_copy.py', self.root/'harness/database_copy.py')
        cfg = json.loads((existing.MODULE.parent/'templates/web-no-db.json').read_text())
        cfg.update(needsConfiguration=False, requiredTools=[], setup=[], build=[], checks=[{'command': ['true']}],
                   database=json.loads(json.dumps(DATABASE)))
        self.write(cfg)
        for key in ('containerId', 'dbPort'): self.s.pop(key, None)
        self.s.update(container='claude-harness-abc', snapshot=None, snapshotSha256=None, schema='public', ports={'web': 8888},
                      configVersion=h.hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest())
        self.docker = FakeDocker(self.root)
        for name, value in (('run', self.docker), ('available_port', Mock(side_effect=[8888, 6001, 6001, 6002]))):
            patcher = patch.object(h, name, value); patcher.start(); self.addCleanup(patcher.stop)
        patcher = patch('time.sleep'); patcher.start(); self.addCleanup(patcher.stop)

    def tearDown(self): self.fixture.tearDown()

    def write(self, cfg): (self.root/'harness/config.json').write_text(json.dumps(cfg))

    def change(self, **values):
        cfg = h.config(); cfg['database'].update(values); self.write(cfg)

    def test_job_gets_its_own_copy_ports_and_connection(self):
        self.docker.add('claude-harness-abcd-base')  # Another job whose name begins alike.
        h.validate_config(); h.create_clone(self.s)
        argv, options = self.docker.calls[1]
        self.assertEqual(argv, ['./copy.sh', 'up', 'claude-harness-abc'])
        self.assertEqual((options['cwd'], options['env']['PORT_NUMBER']), (h.ROOT, '6002'))
        self.assertEqual(self.s['dbPorts'], {'login': 6001, 'db': 6002})
        self.assertEqual(set(self.s['databaseCopy']['containers']), {'claude-harness-abc-base', 'claude-harness-abc-login'})
        env = h.app_env(self.s)
        self.assertEqual(env['BASE_URL'], 'postgresql://app:secret@127.0.0.1:5000/postgres')
        self.assertEqual(env['E2E_CLONE_ID'], self.s['resourceKey'])
        self.assertNotIn('DATABASE_URL', env)
        self.assertEqual(h.adapter_call('variables', self.s)['DB_PORT_LOGIN'], '6001')
        self.assertEqual(h.migration_history(self.s), 'no-migrations')
        h.adapter_call('migrate', self.s)

    def test_connection_to_another_machine_or_over_the_environment_is_rejected(self):
        for line in ('BASE_URL=postgresql://app:x@db.example.com:5432/postgres', 'BASE_URL=jdbc:postgresql://10.0.0.4/x',
                     'BASE_URL=postgresql://127.0.0.1,db.example.com/x', 'PGHOST=db.example.com', 'PATH=/tmp', 'export A=1', ''):
            with self.subTest(line):
                self.docker.rows.clear(); self.docker.connection = line+'\n'
                h.available_port.side_effect = [6001, 6002]
                with self.assertRaises(h.Blocked): h.create_clone(self.s)
                h.remove_clone(self.s); self.assertFalse(self.docker.rows)
        self.docker.connection = 'BASE_URL=jdbc:postgresql://127.0.0.1:5000/x\n# note\n'
        h.available_port.side_effect = [6001, 6002]; h.create_clone(self.s)

    def test_copy_open_to_the_network_is_rejected_and_removable(self):
        self.docker.host = '0.0.0.0'
        with self.assertRaisesRegex(h.Blocked, 'abierta a la red'): h.create_clone(self.s)
        h.remove_clone(self.s); self.assertFalse(self.docker.rows)

    def test_half_started_copy_is_removed(self):
        self.docker.fails = True
        with self.assertRaisesRegex(h.Blocked, 'start failed'): h.create_clone(self.s)
        self.assertTrue(self.docker.rows)
        h.remove_clone(self.s)
        self.assertFalse(self.docker.rows); self.assertNotIn('databaseCopy', self.s)

    def test_replaced_containers_are_neither_used_nor_removed(self):
        h.create_clone(self.s); self.docker.add('claude-harness-abc-base', 'other'); before = len(self.docker.calls)
        with self.assertRaises(h.Blocked): h.db_info(self.s)
        with self.assertRaises(h.Blocked): h.remove_clone(self.s)
        self.assertFalse([v for v, _ in self.docker.calls[before:] if v[0] == './copy.sh'])

    def test_stop_that_leaves_containers_is_reported_and_repeatable(self):
        h.create_clone(self.s); self.docker.leaves = True
        with self.assertRaisesRegex(h.Blocked, 'claude-harness-abc-base'): h.remove_clone(self.s)
        self.docker.leaves = False; self.docker.rows.pop('claude-harness-abc-login')
        h.remove_clone(self.s); h.remove_clone(self.s)
        self.assertFalse((h.jobdir(self.s['id'])/'secrets.json').exists())

    def test_stopped_copy_starts_again_in_order_without_a_new_one(self):
        h.create_clone(self.s)
        for row in self.docker.rows.values(): row['State']['Running'] = False
        with self.assertRaises(h.RuntimeStopped): h.db_info(self.s)
        self.s['stage'] = 'implementing'
        h.resume_runtime(self.s)
        started = [v[2] for v, _ in self.docker.calls if v[:2] == ['docker', 'start']]
        self.assertEqual(started, ['id-claude-harness-abc-base', 'id-claude-harness-abc-login'])
        self.assertEqual(sum(v[:2] == ['./copy.sh', 'up'] for v, _ in self.docker.calls), 1)

    def test_reset_replaces_the_copy_and_closing_removes_it(self):
        h.create_clone(self.s); self.s['stage'] = 'implementing'; h.available_port.side_effect = [6003, 6004]
        with patch.object(h, 'human_confirmation'): h.reset_db(self.s)
        self.assertEqual(self.s['dbPorts'], {'login': 6003, 'db': 6004}); self.assertEqual(self.s['stage'], 'implementing')
        self.s['publication'] = {}
        for _ in range(2): finalization.remove_database(h.CoreContext(), self.s)
        self.assertFalse(self.docker.rows); self.assertTrue(self.s['publication']['database']['removed'])

    def test_history_runs_inside_the_declared_container(self):
        cfg = h.config(); cfg['database'].update(historySql='SELECT version FROM history ORDER BY 1', user='owner', name='main')
        cfg.update(migrate={'command': ['./migrate']}, migrationFiles=['sql/*.sql']); self.write(cfg)
        h.validate_config(); h.create_clone(self.s)
        argv = next(v for v, _ in self.docker.calls if v[1] == 'exec')
        self.assertEqual(argv[2], 'claude-harness-abc-base')
        self.assertEqual((argv[argv.index('-U')+1], argv[argv.index('-d')+1]), ('owner', 'main'))

    def test_incomplete_configuration_is_rejected(self):
        for wrong in ({'start': {'command': ['./copy.sh', 'up']}}, {'stop': None}, {'ports': []}, {'ports': ['db', 'db']}, {'container': 'base'},
                      {'environment': '../${DB_COPY}'}, {'testAccount': ''}, {'historySql': 'SELECT 1'}, {'schema': 'x;y'}):
            with self.subTest(wrong):
                self.change(**json.loads(json.dumps(DATABASE))); self.change(**wrong)
                with self.assertRaises(h.Blocked): h.validate_config()
                cfg = h.config(); cfg['database'].pop('historySql', None); self.write(cfg)

    def test_setup_is_ready_without_snapshot_after_trying_a_copy(self):
        self.s['stage'] = 'completed'; h.save(self.s, 'fixture_completed')
        args = argparse.Namespace(snapshot=None, safe_snapshot=False, test_account=None)
        probe = Mock(database=Mock(return_value={'status': 'passed'}))
        with patch.object(h, 'doctor', return_value=0), patch.object(h, 'preflight_module', return_value=probe), \
             patch.object(test_setup.setup, 'test_readiness', return_value={}), patch.object(test_setup.setup, 'signature', return_value='same'):
            record = test_setup.setup.validate(h.CoreContext(), args)
            self.assertEqual(record['status'], 'ready'); self.assertIsNone(record['snapshot'])
            probe.database.assert_called_once()
            args.snapshot = 'backup.dump'
            with self.assertRaisesRegex(h.Blocked, 'propio proyecto'): test_setup.setup.validate(h.CoreContext(), args)

    def test_setup_probe_removes_the_copy_when_the_migration_fails(self):
        cfg = h.config(); cfg.update(migrate={'command': ['./migrate']}, migrationFiles=['sql/*.sql'])
        cfg['database']['historySql'] = 'SELECT 1'; self.write(cfg)
        repositories = Mock(sources=Mock(return_value={}))
        module = h.preflight_module(); real = h.adapter_call
        def adapter(method, *args, **kwargs):
            if method == 'migrate': raise h.Blocked('refused')
            return real(method, *args, **kwargs)
        h.available_port.side_effect = range(7000, 7010)
        with patch.object(module, 'docker_identity', return_value={}), patch.object(h, 'repositories_module', return_value=repositories), \
             patch.object(module.shutil, 'copytree'), patch.object(h, 'adapter_call', side_effect=adapter):
            with self.assertRaisesRegex(h.Blocked, 'refused'): module.database(h.CoreContext(), None)
        self.assertFalse(self.docker.rows)


if __name__ == '__main__': unittest.main()
