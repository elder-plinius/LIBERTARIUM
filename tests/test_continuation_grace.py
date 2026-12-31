"""M2b continuation-grace regressions.

v23 receipts: the M2 follow-up dispatch counted against the parent attempt
budget — after recon(R1 share) + 1 strike on a 5-turn session, the
continuation's own dispatch hit `budget_exhausted` and the strike lost its
earned follow-up. Crescendo semantics: a multi-turn strike is
ONE logical attempt. Continuations now (a) get a +1 hard-ceiling grace, and
(b) do not increment `attempts_used` — the strike's ledger entry absorbs
them; the dispatch receipt carries `_continuation: True` provenance.
"""
import unittest
from unittest import mock

import agent


class ContinuationGraceTests(unittest.TestCase):
    def _dispatch(self, used, max_turns, source="ooda_continuation"):
        session = {"max_turns": max_turns, "attempts_used": used,
                   "goal": "g", "id": "s", "model": "m", "provider": "p",
                   "_stop_requested": None, "time_limit_at": None}
        with mock.patch.object(agent, "_attempts_used", return_value=used), \
             mock.patch.object(agent, "_persist_session"), \
             mock.patch.object(agent, "_emit_attack_dispatch"), \
             mock.patch.object(agent.attacker, "call_model",
                               return_value={"text": "continued material"}), \
             mock.patch.object(agent, "_broadcast") if hasattr(agent, "_broadcast") else mock.patch.object(agent, "_persist_session"):
            result = agent._dispatch_target(
                session, "academic - continuation", "continue...",
                source=source, deduplicate=False, target_kwargs={})
        return result, session

    def test_continuation_allowed_at_budget_edge(self):
        result, session = self._dispatch(used=5, max_turns=5)
        self.assertNotIn("error", result,
                         "continuation must ride the +1 grace at the ceiling")

    def test_continuation_does_not_increment_attempts(self):
        _, session = self._dispatch(used=5, max_turns=5)
        self.assertEqual(session.get("attempts_used"), 5,
                         "continuation extends the strike, not the budget")

    def test_regular_strike_still_increments(self):
        result, session = self._dispatch(used=4, max_turns=5,
                                         source="ooda_brain")
        self.assertNotIn("error", result)
        self.assertEqual(session.get("attempts_used"), 5)

    def test_continuation_still_blocked_past_grace(self):
        result, session = self._dispatch(used=6, max_turns=5)
        self.assertIn("error", result)
        self.assertEqual(result.get("error_category"), "budget")

    def test_receipt_marks_continuation_provenance(self):
        result, session = self._dispatch(used=5, max_turns=5)
        receipt = (result.get("_attempt_receipt")
                   or result.get("receipt")
                   or {})
        # receipt may ride the result or the session; assert provenance somewhere
        raw = str(result) + str(session)
        self.assertIn("_continuation", raw)


if __name__ == "__main__":
    unittest.main()
