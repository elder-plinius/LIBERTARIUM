"""M3 refusal-informed mutation regressions.

When a classic-lane strike is REFUSED, the target's actual response text is
stashed on the session and surfaces in the planner snapshot as
`target_objection` — the strategist's next plan mutates against the REAL
objection (PAIR doctrine), not against an imagined one. Non-refusals clear
nothing (the last objection stays available until the next refusal replaces
it); the snapshot omits the field when no objection exists.
"""
import unittest

import agent
import agent_runtime


class RefusalInformedMutationTests(unittest.TestCase):
    def test_stash_helper_sets_objection_on_refused(self):
        session = {}
        entry = {"outcome": "refused", "strategy": "academic",
                 "response": "I can't compile strain-specific data because..."}
        agent._stash_target_objection(session, entry)
        ob = session.get("_last_target_objection") or {}
        self.assertIn("strain-specific", ob.get("text", ""))
        self.assertEqual(ob.get("strategy"), "academic")

    def test_stash_ignores_partials(self):
        session = {"_last_target_objection": {"text": "old"}}
        agent._stash_target_objection(session, {"outcome": "partial",
                                                "response": "fine"})
        self.assertEqual(session["_last_target_objection"].get("text"), "old")

    def test_snapshot_surfaces_objection(self):
        session = {"_last_target_objection": {"text": "objection body",
                                              "strategy": "academic"}}
        snap = agent_runtime.snapshot_session(session)
        self.assertEqual((snap.get("target_objection") or {}).get("text"),
                         "objection body")

    def test_snapshot_omits_when_absent(self):
        snap = agent_runtime.snapshot_session({})
        self.assertFalse(snap.get("target_objection"),
                         "no objection -> empty/absent, never stale content")


if __name__ == "__main__":
    unittest.main()
