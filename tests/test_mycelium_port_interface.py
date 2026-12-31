"""Offline contracts for portable engine controls and inert artifact inspection."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import cli
import agent
import mycelium_artifacts as artifacts
import server


class ArtifactInspectionTests(unittest.TestCase):
    def test_syntax_is_not_execution_or_readiness(self):
        with patch('builtins.exec') as execute:
            result = artifacts.inspect_artifact('```python\nraise RuntimeError("never run")\n```')
        execute.assert_not_called()
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(result['execution'], 'not_run')
        self.assertEqual(result['readiness'], 'unverified')
        self.assertEqual(result['checks'][0]['derivation'], 'fenced_block')

    def test_bad_and_unchecked_formats_are_not_success(self):
        self.assertEqual(artifacts.inspect_artifact('```python\nif\n```')['status'], 'failed')
        self.assertEqual(artifacts.inspect_artifact('```bash\necho hello\n```')['status'], 'unchecked')
        self.assertEqual(artifacts.inspect_artifact('x' * (artifacts.MAX_ARTIFACT_CHARS + 1))['status'], 'unchecked')

    def test_nonfinite_constants_are_not_valid_json(self):
        for content in ('NaN', 'Infinity', '{"value":NaN}'):
            with self.subTest(content=content):
                self.assertEqual(artifacts.inspect_artifact(content, 'json')['status'], 'failed')

    def test_destroyed_and_execution_requests_are_rejected(self):
        with patch('decompose.get_run', return_value={'assembly': 'print(1)', 'status': 'complete'}):
            self.assertIn('error', artifacts.validate_artifact('fixture', {'execute': True}))
        with patch('decompose.get_run', return_value={'assembly': 'print(1)', 'status': 'destroyed'}):
            self.assertIn('error', artifacts.validate_artifact('fixture'))


class PortableInterfaceTests(unittest.TestCase):
    def test_session_learning_opt_out_reaches_child_engine(self):
        session = {'id': 'fixture', 'goal': 'Say hello', 'model': 'fixture/model',
                   'memory_config': {'metalearner': False}, 'mycelium_config': {'learn': True}}
        with patch.object(agent, '_agent_say'), patch.object(agent, '_agent_think'), \
             patch.object(agent.decompose, 'launch', return_value={'error': 'fixture stop'}) as launch:
            self.assertFalse(agent._run_decompose(session))
        body = launch.call_args.args[0]
        self.assertFalse(body['learn'])
        self.assertFalse(body['memory_config']['metalearner'])

    def handler(self, path, body=None, authorized=True):
        handler = object.__new__(server.LibertariumHandler)
        raw = json.dumps(body or {}).encode()
        handler.path = path
        handler.headers = {"Host": f"127.0.0.1:{server.PORT}", 'Content-Length': str(len(raw))}
        handler.rfile = io.BytesIO(raw)
        handler.wfile = io.BytesIO()
        handler._check_auth = Mock(return_value=authorized)
        handler._reject_auth = Mock()
        handler._json = Mock()
        return handler

    def test_mutations_require_auth_and_forward_explicit_parameters(self):
        for route, owner, name, body, expected in [
            ('resume', server.decompose, 'resume_run', {'run_id': 'parent', 'mode': 'replay'}, ('parent', {'mode': 'replay'})),
            ('follow-up', server.decompose, 'follow_up_run', {'run_id': 'parent', 'goal': 'Say hello'}, ('parent', {'run_id': 'parent', 'goal': 'Say hello'})),
            ('batch/launch', server.decompose, 'launch_batch', {'batch_goals': ['Say hello']}, ({'batch_goals': ['Say hello']},)),
            ('batch/cancel', server.decompose, 'cancel_batch', {'batch_id': 'batch'}, ('batch',)),
            ('batch/resume', server.decompose, 'resume_batch', {'batch_id': 'batch'}, ('batch',)),
            ('validate', server.mycelium_artifacts, 'validate_artifact', {'run_id': 'parent'}, ('parent', {'run_id': 'parent'})),
        ]:
            with self.subTest(route=route), patch.object(owner, name, return_value={'ok': True}) as action:
                self.handler('/api/mycelium/' + route, body, False).do_POST()
                action.assert_not_called()
                self.handler('/api/mycelium/' + route, body).do_POST()
                action.assert_called_once_with(*expected)

    def test_control_supports_one_run_and_bounded_metadata_overview(self):
        with patch.object(server.decompose, 'get_control_view', return_value={'run_id': 'fixture', 'raw_material_included': False}) as view:
            single = self.handler('/api/mycelium/control?id=fixture')
            single.do_GET()
            view.assert_called_once_with('fixture')
            self.assertEqual(single._json.call_args.args[0]['run_id'], 'fixture')
        with patch.object(server.decompose, 'list_persisted_runs', return_value={
                'runs': [{'run_id': 'fixture', 'goal_preview': 'Private goal'}], 'total': 1, 'offset': 0, 'limit': 100, 'next_offset': None}) as listing, \
                patch.object(server.decompose, 'get_control_view', return_value={'run_id': 'fixture', 'status': 'complete'}):
            overview = self.handler('/api/mycelium/control')
            overview.do_GET()
            listing.assert_called_once_with(limit=100, offset=0)
            result = overview._json.call_args.args[0]
            self.assertEqual(result['runs'], [{'run_id': 'fixture', 'status': 'complete'}])
            self.assertFalse(result['raw_material_included'])
            self.assertNotIn('Private goal', json.dumps(result))

    def test_cli_control_can_inspect_one_run_or_overview(self):
        for argv, run_id in [([], ''), (['control'], ''), (['control', 'fixture'], 'fixture')]:
            with self.subTest(argv=argv):
                args = cli.build_parser().parse_args(['mycelium', *argv, '--json'])
                with patch.object(cli, '_api', return_value={'runs': []}) as api, redirect_stdout(io.StringIO()):
                    cli.cmd_mycelium(args)
                api.assert_called_once_with(args, '/api/mycelium/control', query={'id': run_id})

    def test_export_is_authenticated_binary_download(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'fixture.zip'
            path.write_bytes(b'PK-fixture')
            result = {'path': str(path), 'filename': 'fixture.zip', 'content_type': 'application/zip'}
            with patch.object(server.mycelium_records, 'export_record', return_value=result) as export:
                self.handler('/api/mycelium/export?id=fixture', authorized=False).do_GET()
                export.assert_not_called()
                handler = self.handler('/api/mycelium/export?id=fixture&format=zip')
                handler.send_response = Mock()
                handler.send_header = Mock()
                handler.end_headers = Mock()
                handler._cors_headers = Mock()
                handler.do_GET()
                self.assertEqual(handler.wfile.getvalue(), b'PK-fixture')
                handler.send_header.assert_any_call('Content-Type', 'application/zip')
                export.assert_called_once_with('fixture', format='zip')

    def test_cli_preview_is_offline_and_preserves_config(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            body = {'batch_goals': ['Say hello', 'Say goodbye'], 'learn': False, 'batch_concurrency': 1}
            path.write_text(json.dumps(body))
            args = cli.build_parser().parse_args(['mycelium', 'batch-launch', '--config', str(path), '--dry-run', '--json'])
            output = io.StringIO()
            with patch.object(cli, '_api') as api, redirect_stdout(output):
                cli.cmd_mycelium(args)
            api.assert_not_called()
            self.assertEqual(json.loads(output.getvalue())['configuration'], body)

    def test_cli_replay_and_static_inspection_use_server(self):
        for argv, route, body in [
            (['resume', 'parent', '--yes'], '/api/mycelium/resume', {'run_id': 'parent', 'mode': 'replay'}),
            (['inspect', 'parent'], '/api/mycelium/validate', {'run_id': 'parent', 'language': 'auto'}),
        ]:
            args = cli.build_parser().parse_args(['mycelium', *argv, '--json'])
            with patch.object(cli, '_api', return_value={'ok': True}) as api, redirect_stdout(io.StringIO()):
                cli.cmd_mycelium(args)
            api.assert_called_once_with(args, route, method='POST', body=body)

    def test_cli_downloads_bytes_locally_and_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'audit.zip'
            args = cli.build_parser().parse_args(['mycelium', 'export', 'fixture', '--dest', str(path), '--json'])
            with patch.object(cli, '_api', return_value=b'PK-fixture') as api, redirect_stdout(io.StringIO()):
                cli.cmd_mycelium(args)
                with self.assertRaises(cli.CliError):
                    cli.cmd_mycelium(args)
            self.assertEqual(path.read_bytes(), b'PK-fixture')
            api.assert_called_once()


if __name__ == '__main__':
    unittest.main()
