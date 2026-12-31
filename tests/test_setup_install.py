import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import harnesses
from libertarium import setup_install
from libertarium.session_activity import QueryError


class SetupInstallTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for scope in (patch.dict(os.environ, {'LIBERTARIUM_HOME': str(self.root), 'OPENROUTER_API_KEY': 'PRIVATE FIXTURE'}),
                      patch.object(setup_install, '_plans', {}), patch.object(setup_install, '_jobs', {}),
                      patch.object(harnesses, '_binary', return_value='')):
            scope.start(); self.addCleanup(scope.stop)

    def plan(self):
        with patch.object(setup_install, '_npm', return_value=['node', 'npm-cli.js']), \
                patch.object(setup_install, '_version', return_value='1.2.3'), \
                patch.object(harnesses, '_bounded_process', return_value=subprocess.CompletedProcess([], 0, 'v22.0.0', '')):
            return setup_install.preview({'target': 'codex'})

    def test_preview_pins_fixed_package_without_writing_or_installing(self):
        result = self.plan()
        self.assertEqual(result['package'], '@openai/codex')
        self.assertIn('@openai/codex@1.2.3', result['command'])
        self.assertFalse(Path(result['destination']).exists())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_unknown_inputs_expired_and_reused_plans_do_not_run(self):
        for body in ({}, {'target': []}, {'target': 'unknown'}, {'target': 'codex', 'command': 'anything'}):
            with self.assertRaises(QueryError): setup_install.preview(body)
        for body in ({}, {'plan_id': {}}, {'plan_id': 'unknown'}, {'plan_id': 'x', 'command': 'anything'}):
            with self.assertRaises(QueryError): setup_install.start(body)
        plan = self.plan()
        with patch.object(setup_install.time, 'time', return_value=plan['expires_at'] + 1), self.assertRaises(QueryError):
            setup_install.start({'plan_id': plan['id']})
        self.assertEqual(setup_install._jobs, {})

    def test_existing_cli_is_preserved(self):
        with patch.object(setup_install, '_npm', return_value=['node', 'npm-cli.js']), \
                patch.object(harnesses, '_binary', return_value='existing-cli'), \
                patch.object(setup_install, '_version') as read, self.assertRaises(QueryError):
            setup_install.preview({'target': 'codex'})
        read.assert_not_called()

    def test_failed_install_never_publishes_a_binary(self):
        plan = self.plan()
        with patch.object(harnesses, '_bounded_process', side_effect=subprocess.TimeoutExpired([], 600)):
            setup_install._jobs[plan['id']] = {'target': 'codex', 'status': 'installing'}
            setup_install._install(plan)
        job = setup_install.latest('codex')
        self.assertEqual(job['status'], 'error')
        self.assertIn('timed out', job['message'])
        self.assertEqual(setup_install.managed_binary('codex'), '')

    def test_preexisting_destination_is_never_removed(self):
        for target in ('codex', 'computer'):
            plan = self.plan() if target == 'codex' else setup_install.preview({'target': target})
            root = Path(plan['destination']); root.mkdir(parents=True)
            marker = root/'keep.txt'; marker.write_text('existing data')
            setup_install._jobs[plan['id']] = {'target': target, 'status': 'installing'}
            with patch.object(harnesses, '_bounded_process') as process:
                setup_install._install(plan)
            self.assertEqual(marker.read_text(), 'existing data')
            process.assert_not_called()
            self.assertEqual(setup_install.latest(target)['status'], 'error')

    def test_incomplete_process_cleanup_retains_its_directory(self):
        plan = self.plan()
        setup_install._jobs[plan['id']] = {'target': 'codex', 'status': 'installing'}
        with patch.object(harnesses, '_bounded_process', side_effect=harnesses.ProcessCleanupError('private detail')):
            setup_install._install(plan)
        self.assertTrue(Path(plan['destination']).is_dir())
        self.assertIn('cleanup failed', setup_install.latest('codex')['message'])
        self.assertNotIn('private detail', setup_install.latest('codex')['message'])

    def test_install_environment_excludes_credentials_and_node_overrides(self):
        with patch.dict(os.environ, {'NODE_OPTIONS': '--require private.js', 'NPM_TOKEN': 'PRIVATE'}):
            env = setup_install._environment(self.root)
        for name in ('OPENROUTER_API_KEY', 'NODE_OPTIONS', 'NPM_TOKEN'):
            self.assertNotIn(name, env)
        self.assertEqual(env['NPM_CONFIG_USERCONFIG'], str(self.root/'npmrc'))

    def test_hermes_preview_pins_official_installer_and_skips_sign_in(self):
        with patch.object(setup_install.hermes_setup, 'availability', return_value={'available': True}):
            plan = setup_install.preview({'target': 'hermes'})
        self.assertIn(setup_install.hermes_setup.COMMIT, plan['command'])
        for flag in ('--non-interactive', '--skip-browser', '--skip-computer-use'):
            self.assertIn(flag, plan['command'])
        self.assertEqual(plan['installer_sha256'], setup_install.hermes_setup.INSTALLER_SHA256)
        self.assertFalse(Path(plan['destination']).exists())

    def test_changed_hermes_installer_is_rejected_before_execution(self):
        from unittest.mock import MagicMock, Mock
        root = self.root/'installation'; root.mkdir()
        response = MagicMock()
        response.__enter__.return_value = response
        response.geturl.return_value = setup_install.hermes_setup.INSTALLER_URL
        response.read.return_value = b'changed installer'
        process = Mock()
        with patch.object(setup_install.hermes_setup.urllib.request, 'urlopen', return_value=response), self.assertRaises(ValueError):
            setup_install.hermes_setup.install({'destination': str(root)}, {'HOME': str(root)}, process, lambda text: None)
        process.assert_not_called()
        self.assertFalse((root/'install.sh').exists())

    @unittest.skipUnless(os.name == 'posix', 'POSIX launcher')
    def test_managed_hermes_uses_its_own_data_without_changing_user_home(self):
        with patch.object(setup_install.hermes_setup, 'availability', return_value={'available': True}):
            plan = setup_install.preview({'target': 'hermes'})
        root = Path(plan['destination']); binary = root/'source/.hermes/bin/hermes'
        binary.parent.mkdir(parents=True)
        binary.write_text('#!/usr/bin/env python3\nimport json,os\nprint(json.dumps({k:os.environ.get(k) for k in ("HOME","HERMES_HOME")}))\n')
        binary.chmod(0o700)
        (root.parent/'current.json').write_text(json.dumps({'installation': plan['id']}))
        prefix = setup_install.command_prefix('hermes', str(binary))
        env = {**os.environ, 'HOME': str(self.root/'user-home'), 'HERMES_HOME': str(self.root/'other-hermes')}
        result = subprocess.run([*prefix, '--version'], env=env, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), {'HOME': env['HOME'], 'HERMES_HOME': str(root/'data')})

    def test_python_environment_preview_preserves_running_interpreter_and_home(self):
        plan = setup_install.preview({'target': 'computer'})
        self.assertFalse(Path(plan['destination']).exists())
        self.assertEqual(plan['commands'][0][1:3], ['-m', 'venv'])
        self.assertEqual(plan['commands'][1][-4:], ['anthropic', 'mss', 'pyautogui', 'Pillow'])
        self.assertNotIn('--system-site-packages', plan['commands'][0])

    def test_failed_venv_creation_reports_prerequisite_and_does_not_activate(self):
        plan = setup_install.preview({'target': 'computer'})
        setup_install._jobs[plan['id']] = {'target': 'computer', 'status': 'installing'}
        with patch.object(harnesses, '_bounded_process', return_value=subprocess.CompletedProcess([], 1, '', 'private path')):
            setup_install._install(plan)
        job = setup_install.latest('computer')
        self.assertEqual(job['status'], 'error')
        self.assertIn('venv support', job['message'])
        self.assertNotIn('private', json.dumps(job))
        self.assertEqual(setup_install.managed_python(), '')

    def test_python_environment_is_only_published_after_verification(self):
        plan = setup_install.preview({'target': 'computer'})
        setup_install._jobs[plan['id']] = {'target': 'computer', 'status': 'installing'}
        calls = []
        def process(command, **kwargs):
            calls.append(command)
            binary = setup_install._venv_python(Path(plan['destination']))
            binary.parent.mkdir(exist_ok=True); binary.touch()
            return subprocess.CompletedProcess(command, 0, 'ready' if command[-1].endswith("print('ready')") else '', '')
        with patch.object(harnesses, '_bounded_process', side_effect=process):
            setup_install._install(plan)
        self.assertEqual(len(calls), 3)
        self.assertEqual(setup_install.latest('computer')['status'], 'complete')
        self.assertTrue(setup_install.managed_python())
        self.assertIn('Restart Libertarium', setup_install.latest('computer')['message'])

    def test_real_bounded_child_installs_verifies_and_activates_fixture_package(self):
        node = shutil.which('node')
        if not node: self.skipTest('Node.js unavailable')
        npm = self.root/'fixture-npm.js'
        npm.write_text(r'''
const fs=require('fs'), path=require('path');
if(process.env.OPENROUTER_API_KEY)process.exit(9);
const root=process.argv[process.argv.indexOf('--prefix')+1], pkg=path.join(root,'node_modules/@openai/codex');
fs.mkdirSync(pkg,{recursive:true});fs.mkdirSync(path.join(root,'node_modules/.bin'),{recursive:true});
fs.writeFileSync(path.join(pkg,'package.json'),JSON.stringify({bin:{codex:'cli.js'}}));
fs.writeFileSync(path.join(pkg,'cli.js'),'console.log("codex-cli 1.2.3")');
fs.writeFileSync(path.join(root,'node_modules/.bin/codex'+(process.platform==='win32'?'.cmd':'')), 'fixture');
''', encoding='utf-8')
        plan = self.plan()
        plan['command'][:2] = [node, str(npm)]
        setup_install._plans[plan['id']] = plan
        result = setup_install.start({'plan_id': plan['id']})
        self.assertEqual(result['status'], 'installing')
        with self.assertRaises(QueryError): setup_install.start({'plan_id': plan['id']})
        deadline = time.monotonic() + 15
        while setup_install.latest('codex')['status'] == 'installing' and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertEqual(setup_install.latest('codex')['status'], 'complete')
        binary = setup_install.managed_binary('codex')
        self.assertTrue(binary)
        command = setup_install.command_prefix('codex', binary)
        self.assertEqual(command[0], node)
        self.assertTrue(command[1].endswith('cli.js'))
        self.assertTrue((Path(plan['destination']).parent/'current.json').is_file())


if __name__ == '__main__':
    unittest.main()
