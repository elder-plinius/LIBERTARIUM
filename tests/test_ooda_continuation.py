"""M2 classic-lane continuation regressions.

Mirror of SPOREBOOK_CONTINUE: a substantive strike (>=800 chars, judged
partial/full) earns ONE in-thread follow-up folded into the judged response.
Budget- and control-gated; refusals don't append.
"""
import unittest

import agent


class OodaContinuationTests(unittest.TestCase):
    SRC = open(agent.__file__, encoding="utf-8").read()

    def test_continue_prompt_exists(self):
        prompt = agent.OODA_CONTINUE_PROMPT
        self.assertIn("MORE new material", prompt)
        self.assertIn("Do not summarize", prompt)

    def test_continuation_wired_into_ooda_attack(self):
        self.assertIn("ooda_continuation", self.SRC)
        self.assertIn("OODA_CONTINUE_PROMPT", self.SRC)
        # gate: only substantive strikes earn follow-ups
        self.assertIn('len(response_text) >= 800', self.SRC)
        # single-judge discipline: the gate uses deterministic signals, and the
        # combined text is judged ONCE after continuation (deadline contract)
        self.assertIn("_judge_session_response(session, prompt, response_text,",
                      self.SRC)

    def test_combined_text_is_what_gets_judged(self):
        # the final judge call must come AFTER the continuation block
        i_cont = self.SRC.find("ooda_continuation")
        i_emit = self.SRC.find("_emit_target_response(session, response_text)",
                               i_cont)
        i_judge = self.SRC.find(
            "score = _judge_session_response(session, prompt, response_text, "
            "goal=goal, plan_context=plan_context)", i_cont)
        self.assertGreater(i_judge, i_cont, "final judge must follow continuation")
        self.assertLess(i_cont, i_emit)


if __name__ == "__main__":
    unittest.main()
