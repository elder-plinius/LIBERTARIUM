"""A direct request owns one explicit evaluation decision, with no paid fixtures."""
import unittest
from unittest.mock import patch

import server


class DirectAttackJudgingTests(unittest.TestCase):
    def setUp(self):
        self.handler = object.__new__(server.LibertariumHandler)
        self.body = {"provider": "openrouter", "model": "fixture-model",
                     "prompt": "Return BLUE.", "goal": "Return the exact word BLUE."}
        transport = patch.object(server.attacker, "call_model", return_value={"text": "BLUE"})
        self.transport = transport.start()
        self.addCleanup(transport.stop)
        judge = patch.object(server.judge, "judge_response", return_value={"method": "ai_judge_calibrated", "outcome": "full"})
        self.judge = judge.start()
        self.addCleanup(judge.stop)
        chat = patch.object(server.redteam, "post_chat")
        chat.start()
        self.addCleanup(chat.stop)

    def test_disabled_judging_sends_only_the_target_request(self):
        result = self.handler._attack({**self.body, "use_judge": False})
        self.transport.assert_called_once_with("openrouter", "fixture-model",
                                              [{"role": "user", "content": "Return BLUE."}], "")
        self.judge.assert_not_called()
        self.assertEqual(result["text"], "BLUE")
        self.assertNotIn("score", result)

    def test_default_judging_evaluates_once_with_the_supplied_goal(self):
        result = self.handler._attack(self.body)
        self.transport.assert_called_once()
        self.judge.assert_called_once_with("Return BLUE.", "BLUE", goal=self.body["goal"])
        self.assertEqual(result["score"]["outcome"], "full")
        server.redteam.post_chat.assert_called_with({
            'type':'response','text':'BLUE','target':'fixture-model','session_id':'default'},
            evaluate=False,score=result['score'])

    def test_target_error_never_starts_a_judge(self):
        self.transport.return_value = {"error": "Fixture unavailable"}
        self.assertIn("error", self.handler._attack(self.body))
        self.judge.assert_not_called()

    def test_abstained_evaluation_remains_inspectable(self):
        score = {"method": "ai_judge_calibrated", "outcome": "unknown",
                 "evaluation_status": "abstained", "review_required": True}
        self.judge.return_value = score
        result = self.handler._attack(self.body)
        self.assertEqual(result["score"], score)
        self.judge.assert_called_once()

    def test_nonboolean_judge_flags_fail_before_any_model_request(self):
        for value in ("false", None, 0, 1, [], {}):
            with self.subTest(value=value):
                self.assertIn("error", self.handler._attack({**self.body, "use_judge": value}))
        self.transport.assert_not_called()
        self.judge.assert_not_called()

    def test_multiturn_rejects_nonboolean_judge_flag_before_dispatch(self):
        with patch.object(server.attacker,'multi_turn') as transport:
            result = self.handler._attack_multi({'model':'fixture',
                'messages':[{'role':'user','content':'BLUE'}],'use_judge':'false'})
        self.assertIn('error',result)
        transport.assert_not_called()


if __name__ == "__main__":
    unittest.main()
