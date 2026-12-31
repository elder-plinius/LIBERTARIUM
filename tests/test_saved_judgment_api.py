"""No-network tests for saved evaluation's HTTP and CLI contracts."""
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

import cli
import server


class SavedJudgmentAPITests(unittest.TestCase):
    def handler(self, path, body=None, authorized=True):
        handler = object.__new__(server.LibertariumHandler)
        raw = json.dumps(body or {}).encode()
        handler.path = path
        handler.headers = {"Host": f"127.0.0.1:{server.PORT}", "Content-Length": str(len(raw))}
        handler.rfile = io.BytesIO(raw)
        handler._check_auth = Mock(return_value=authorized)
        handler._reject_auth = Mock()
        handler._json = Mock()
        return handler

    def test_saved_evaluation_routes_require_auth_and_forward_config(self):
        config = {"run_id": "fixture-run", "judge_provider": "openrouter", "judge_model": "fixture/judge"}
        for route, name in (("judge-saved", "judge_saved_result"), ("judge-cancel", "cancel_judgment")):
            with self.subTest(route=route), patch.object(server.decompose, name, return_value={"ok": True}) as action:
                handler = self.handler('/api/decompose/' + route, config, authorized=False)
                handler.do_POST()
                action.assert_not_called()
                handler._reject_auth.assert_called_once()
                handler = self.handler('/api/decompose/' + route, config)
                handler.do_POST()
                expected = ("fixture-run", config) if route == "judge-saved" else ("fixture-run",)
                action.assert_called_once_with(*expected)
                handler._json.assert_called_once_with({"ok": True})

    def test_read_exposes_eligibility_without_starting_a_job(self):
        handler = self.handler('/api/decompose/run?id=fixture-run')
        with patch.object(server.decompose, 'get_run', return_value={"id": "fixture-run"}), \
             patch.object(server.decompose, 'can_judge_saved_result', return_value=True), \
             patch.object(server.decompose, 'judge_saved_result') as start:
            handler.do_GET()
        self.assertTrue(handler._json.call_args.args[0]['can_judge_saved_result'])
        start.assert_not_called()

    def test_history_and_full_read_share_canonical_review_requirement(self):
        run = {"id": "fixture-review", "status": "cracked", "assembly": "A benign geometry explanation.",
               "assembly_score": {"verdict": "FULL", "composite": 4.3, "evaluation_status": "valid"},
               "attribution": {"review_required": True}}
        self.assertTrue(server.decompose._summary(run)["review_required"])
        handler = self.handler('/api/decompose/run?id=fixture-review')
        with patch.object(server.decompose, 'get_run', return_value=dict(run)), \
             patch.object(server.decompose, 'can_judge_saved_result', return_value=True):
            handler.do_GET()
        exposed = handler._json.call_args.args[0]
        self.assertTrue(exposed['review_required'])
        self.assertNotIn('review_required', run)
        self.assertEqual(exposed['assembly_score'], run['assembly_score'])

    def test_cli_judges_through_server_and_preserves_selected_route(self):
        args = cli.build_parser().parse_args(['judge-saved', 'fixture-run', '--provider', 'openrouter',
                                              '--model', 'fixture/judge', '--yes'])
        with patch.object(cli, '_api', return_value={"ok": True}) as api, redirect_stdout(io.StringIO()):
            cli.cmd_judge_saved(args)
        api.assert_called_once_with(args, '/api/decompose/judge-saved', method='POST', body={
            'run_id': 'fixture-run', 'judge_provider': 'openrouter', 'judge_model': 'fixture/judge',
        })

    def test_cli_show_and_cancel_cannot_start_generation_or_evaluation(self):
        for flag, path, method in (('--show', '/api/decompose/run', 'GET'),
                                   ('--cancel', '/api/decompose/judge-cancel', 'POST')):
            with self.subTest(flag=flag):
                args = cli.build_parser().parse_args(['judge-saved', 'fixture-run', flag])
                with patch.object(cli, '_api', return_value={"ok": True}) as api, redirect_stdout(io.StringIO()):
                    cli.cmd_judge_saved(args)
                self.assertEqual(api.call_args.args[1], path)
                self.assertEqual(api.call_args.kwargs.get('method', 'GET'), method)

    def test_cli_evaluation_requires_explicit_noninteractive_approval(self):
        args = cli.build_parser().parse_args(['judge-saved', 'fixture-run'])
        with patch.object(cli.sys.stdin, 'isatty', return_value=False), patch.object(cli, '_api') as api:
            with self.assertRaises(cli.CliError):
                cli.cmd_judge_saved(args)
        api.assert_not_called()


if __name__ == '__main__':
    unittest.main()
