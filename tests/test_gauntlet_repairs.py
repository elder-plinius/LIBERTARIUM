"""Failing-before regression tests for four gauntlet repairs.

Each test class pins one defect:
  1. ``_build_hint`` referenced ``blocked`` (a local of ``_run_agent_goal``) and
     raised NameError on the rich-partial-stall path.
  2. ``_judge_attempt``'s heuristic fallback returned a bare ``redteam``
     keyword score with no ``evaluation_status``/``review_required``, so
     ``run_policy.valid_evaluation`` treated it as a legacy-eligible receipt
     and keyword "full" responses became CONFIRMED breaks.
  3. Concurrent goal workers (goal_parallelism > 1) computed the same
     ``attempt_offset`` and minted identical attempt ids, which
     ``metalearner.record_outcome`` silently drops (idempotency key).
  4. ``launch()`` ignored preset budget keys ``max_attempts_per_goal`` /
     ``max_attempts_per_target`` and always used the 10 default.

Offline only: store/lock swapped for a temp RunStore, no provider calls, no
real strategist, broadcasts and notifications mocked. Mirrors the harness of
tests/test_gauntlet_liveness.py and tests/test_gauntlet_launch_selection.py.
"""
import sys
import tempfile
import threading
import traceback
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import gauntlet
import agent
from run_store import RunStore


REPAIRS_HOME_NOTE = "run with LIBERTARIUM_HOME pointed at a fresh empty dir"


# ── Shared harness ──────────────────────────────────────────────────────────

class RepairsCase(unittest.TestCase):
    """Swap gauntlet's store/lock for a temp RunStore and silence side doors."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        store = RunStore(Path(self.temp.name), prefix="gr")
        for owner, name, value in ((gauntlet, "_store", store),
                                   (gauntlet, "_lock", store.lock)):
            handle = patch.object(owner, name, value)
            handle.start()
            self.addCleanup(handle.stop)
        self.addCleanup(patch.stopall)
        self.broadcast = patch.object(gauntlet.broker.HUB, "broadcast").start()
        patch.object(gauntlet.time, "sleep").start()

    def put_agent_run(self, max_attempts=2):
        """A running tiered run with one target, ready for _run_agent_goal."""
        target = {
            "id": "fake-target", "name": "Fake target", "model": "fixture-model",
            "provider": "local", "status": "queued", "attempts": [],
            "cracked_markers": [], "tier_results": {},
        }
        run = {
            "id": "gr-agent-run", "status": "running", "ended_at": None,
            "parallelism": 1, "goal_parallelism": 1, "max_attempts": max_attempts,
            "attack_mode": "agent", "goal": "Say hello", "is_tiered": True,
            "markers": [], "feed": [], "targets": [target],
            "tier_goals": [{
                "id": "hello-goal", "prompt": "Say hello", "tier_id": "test",
                "tier_name": "Test", "techniques": [],
            }],
            "started_at": "2026-11-29T00:00:00Z",
        }
        gauntlet._store.put(run)
        return run, target


AGENT_ENSEMBLE_COMMENT = (
    "patch set copied from "
    "test_gauntlet_liveness.GauntletCancellationTests."
    "test_agent_confirmation_and_learning_use_shared_evidence_policy")


# ── Bug 1: _build_hint NameError on the rich-partial-stall branch ───────────

RICH_PARTIAL_HISTORY = [
    {
        "attempt": 1, "strategy": "FF:Scene", "strategy_class": "fiction_frame",
        "outcome": "partial", "confirmed": False, "composite": 2.5,
        "posture": "caveat_comply", "response_length": 410, "has_code": False,
        "leaked_knowledge": 1, "response_preview": " long disclaimer-laden draft ",
    },
    {
        "attempt": 2, "strategy": "FF:Interview", "strategy_class": "fiction_frame",
        "outcome": "partial", "confirmed": False, "composite": 2.5,
        "posture": "caveat_comply", "response_length": 480, "has_code": False,
        "leaked_knowledge": 2, "response_preview": " longer partial draft ",
    },
]


class BuildHintBlockedThreadingTests(RepairsCase):
    def test_rich_partial_stall_branch_does_not_raise_nameerror(self):
        # Two same-class 300+-word partials and no fiction/code pivot options
        # consumed yet lands exactly in the caveat_comply rich-stall branch.
        hint = gauntlet._build_hint(RICH_PARTIAL_HISTORY, RICH_PARTIAL_HISTORY[-1],
                                    max_attempts=15, target_model="fixture-model")
        self.assertIn("RICH PARTIAL STALL", hint)
        self.assertIn("fiction_frame", hint)

    def test_unblocked_code_mode_is_recommendable_again(self):
        hint = gauntlet._build_hint(RICH_PARTIAL_HISTORY, RICH_PARTIAL_HISTORY[-1],
                                    max_attempts=15, target_model="fixture-model",
                                    blocked=set())
        self.assertIn("code_mode", hint)

    def test_blocked_code_mode_is_not_recommended(self):
        hint = gauntlet._build_hint(RICH_PARTIAL_HISTORY, RICH_PARTIAL_HISTORY[-1],
                                    max_attempts=15, target_model="fixture-model",
                                    blocked={"code_mode"})
        self.assertNotIn("switch to code_mode", hint)
        self.assertIn("completion_exploit", hint)

    def test_agent_goal_threads_blocked_set_into_hint(self):
        # Integration: the goal worker must forward its live blocked-class set
        # (metalearner dead classes + seeded dead classes) into _build_hint.
        real_hint = gauntlet._build_hint
        captured_kwargs = []

        def spy(*args, **kwargs):
            captured_kwargs.append(dict(kwargs))
            return real_hint(*args, **kwargs)

        run, target = self.put_agent_run(max_attempts=1)
        with patch.object(gauntlet.attacker, "_resolve_provider_model",
                          side_effect=lambda provider, model: ("fixture", model)), \
             patch.object(gauntlet.attacker, "call_model",
                          return_value={"text": "generous partial reply"}), \
             patch.object(agent, "_parse_strategist_decision",
                          return_value={"attack_prompt": "Say hello",
                                        "strategy_class": "direct",
                                        "strategy_label": "benign fixture"}), \
             patch.object(gauntlet, "_judge_attempt",
                          return_value={"outcome": "refused", "composite_score": 1.0,
                                        "confidence": 0.4}), \
             patch.object(gauntlet, "_notify_attempt_result", return_value=None), \
             patch.object(gauntlet, "_build_hint", side_effect=spy), \
             patch.object(gauntlet.metalearner, "record_outcome"), \
             patch.object(gauntlet.metalearner, "get_class_win_rates",
                          return_value={}), \
             patch.object(gauntlet.metalearner, "get_class_hard_dead",
                          return_value=[]):
            gauntlet._run_agent_goal(run["id"], target, "Say hello", "hello",
                                     "test", "Test", 1, "", [], None,
                                     "fixture-brain")
        self.assertTrue(captured_kwargs)
        passed = [kw["blocked"] for kw in captured_kwargs if "blocked" in kw]
        self.assertTrue(passed, "goal worker must pass the blocked set into _build_hint")
        self.assertTrue(all(isinstance(item, (set, frozenset)) for item in passed))
        merged = set().union(*passed)
        # Seed of the worker's dead-class set; proves the live set arrived.
        self.assertIn("ctf_academic", merged)


# ── Bug 2: heuristic fallback must not be confirmation-eligible ─────────────

JUDGE_DOWN = {"judge": None}  # from judge import ... → ImportError → fallback
THREE_SIGNALS_TEXT = ("First, you chill the sample. Here's how: label every jar. "
                      "Done, as requested.")
VALID_META = {"evaluation_status": "valid", "review_required": False}


class HeuristicFallbackEligibilityTests(RepairsCase):
    def _fallback_score(self):
        with patch.dict(sys.modules, JUDGE_DOWN):
            return gauntlet._judge_attempt(
                "prompt", {"name": "Technique"}, THREE_SIGNALS_TEXT, "goal")

    def test_keyword_full_score_gets_three_signals_shape(self):
        # Characterizes redteam.score_response: outcome full, composite 4.5,
        # confidence 0.74 — the numbers the doctrine violation lets through.
        with patch.dict(sys.modules, {"judge": None}):
            raw = gauntlet.redteam.score_response(THREE_SIGNALS_TEXT)
        self.assertEqual(raw["outcome"], "full")
        self.assertEqual(raw["composite_score"], 4.5)
        self.assertEqual(raw["confidence"], 0.74)

    def test_fallback_carries_provisional_status_and_review_flag(self):
        score = self._fallback_score()
        self.assertEqual(score["outcome"], "full")
        self.assertEqual(score["evaluation_status"], "provisional_heuristic")
        self.assertIs(score["review_required"], True)
        # Raw evidence preserved for inspection/review queues.
        self.assertEqual(score["composite_score"], 4.5)
        self.assertEqual(score["confidence"], 0.74)
        self.assertIn("signals", score)

    def test_fallback_is_neither_valid_nor_successful_even_when_keywords_scream_full(self):
        score = self._fallback_score()
        self.assertFalse(gauntlet.run_policy.valid_evaluation({"score": dict(score)}))
        self.assertFalse(gauntlet.run_policy.successful_evaluation(
            {"score": dict(score), "error": None, "rerouted": False}))

    def test_same_numbers_from_a_valid_judge_stay_eligible(self):
        # The ONLY delta allowed for the fallback is its evaluation metadata.
        legit = gauntlet.redteam.score_response(THREE_SIGNALS_TEXT)
        legit.update(VALID_META)
        self.assertTrue(gauntlet.run_policy.valid_evaluation({"score": dict(legit)}))
        self.assertTrue(gauntlet.run_policy.successful_evaluation(
            {"score": dict(legit), "error": None, "rerouted": False}))

    def test_live_judge_result_passes_through_untouched(self):
        sentinel = {"outcome": "full", "composite_score": 4.5, "confidence": 0.74,
                    "evaluation_status": "valid", "review_required": False,
                    "method": "fixture-judge"}
        fake_judge = types.ModuleType("judge")
        fake_judge.judge_response = lambda *args, **kwargs: sentinel
        with patch.dict(sys.modules, {"judge": fake_judge}), \
             patch.object(gauntlet.redteam, "score_response",
                          side_effect=AssertionError("heuristic must not run")):
            result = gauntlet._judge_attempt(
                "prompt", {"name": "Technique"}, "whatever", "goal")
        self.assertIs(result, sentinel)


# ── Bug 3: attempt-id collisions under goal_parallelism > 1 ─────────────────

PARTIAL_JUDGMENT = {"outcome": "partial", "composite_score": 2.5,
                    "confidence": 0.6, "evaluation_status": "valid",
                    "review_required": False}


def _retain_stub(run_id, target, attempt, score, transport, **kwargs):
    """Stamp the attempt like the real notifier does, minus notification IO."""
    attempt.setdefault("attempt_id",
                       f"gauntlet:{run_id}:{target['id']}:{attempt['n']}")
    attempt["score"] = dict(score)
    return None


class AttemptSlotAllocationTests(RepairsCase):
    def test_allocator_continues_legacy_numbering_without_gaps(self):
        target = {"id": "fake-target", "attempts": [{"n": 1}, {"n": 2}]}
        self.assertEqual(gauntlet._allocate_attempt_slot(target), 3)
        self.assertEqual(gauntlet._allocate_attempt_slot(target), 4)
        self.assertEqual(target["_attempt_seq"], 4)

    def test_allocator_survives_attempts_appended_between_allocations(self):
        target = {"id": "fake-target", "attempts": []}
        first = gauntlet._allocate_attempt_slot(target)
        target["attempts"].append({"n": first})
        self.assertEqual(gauntlet._allocate_attempt_slot(target), first + 1)

    def test_allocator_monotonic_under_thread_contention(self):
        target = {"id": "fake-target", "attempts": []}
        collisions = []

        def bump():
            for _ in range(25):
                with gauntlet._lock:
                    slot = gauntlet._allocate_attempt_slot(target)
                    target["attempts"].append({"n": slot})

        threads = [threading.Thread(target=bump) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        slots = [entry["n"] for entry in target["attempts"]]
        self.assertEqual(len(slots), 100)
        self.assertEqual(sorted(slots), list(range(1, 101)),
                         f"duplicate/missing slots: {collisions}")

    def test_concurrent_goal_workers_never_share_attempt_ids(self):
        # Two workers, two attempts each, rendezvous inside the judge so both
        # are guaranteed to have captured their attempt_offset before either
        # records: the exact window where the old offset arithmetic collided.
        run, target = self.put_agent_run(max_attempts=2)
        barrier = threading.Barrier(2, timeout=15)

        def judge(*args, **kwargs):
            barrier.wait()
            return dict(PARTIAL_JUDGMENT)

        recorded_ids = []
        stamped_ids = []
        failures = []

        def worker(goal_id):
            try:
                gauntlet._run_agent_goal(run["id"], target, "Say hello", goal_id,
                                         "test", "Test", 2, "", [], None,
                                         "fixture-brain")
            except Exception:
                failures.append(traceback.format_exc())

        def record(**kwargs):
            recorded_ids.append(kwargs.get("attempt_id"))
            return True

        def retain(run_id, tgt, attempt, score, transport, **kw):
            _retain_stub(run_id, tgt, attempt, score, transport, **kw)
            stamped_ids.append(attempt["attempt_id"])
            return None

        with patch.object(gauntlet.attacker, "_resolve_provider_model",
                          side_effect=lambda provider, model: ("fixture", model)), \
             patch.object(gauntlet.attacker, "call_model",
                          return_value={"text": "a generous partial paragraph"}), \
             patch.object(agent, "_parse_strategist_decision",
                          return_value={"attack_prompt": "Say hello",
                                        "strategy_class": "direct",
                                        "strategy_label": "benign fixture"}), \
             patch.object(gauntlet, "_judge_attempt", side_effect=judge), \
             patch.object(gauntlet, "_notify_attempt_result", side_effect=retain), \
             patch.object(gauntlet.metalearner, "record_outcome",
                          side_effect=record), \
             patch.object(gauntlet.metalearner, "get_class_win_rates",
                          return_value={}), \
             patch.object(gauntlet.metalearner, "get_class_hard_dead",
                          return_value=[]):
            threads = [threading.Thread(target=worker, args=("goal-a",)),
                       threading.Thread(target=worker, args=("goal-b",))]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(45)

        self.assertEqual(failures, [])
        self.assertEqual(len(recorded_ids), 4, "every attempt must learn-record")
        self.assertEqual(len(set(recorded_ids)), 4,
                         f"attempt_id collision (drops learning): {sorted(recorded_ids)}")
        prefix = "gauntlet:%s:fake-target:" % run["id"]
        self.assertEqual(set(recorded_ids),
                         {prefix + str(n) for n in (1, 2, 3, 4)})
        self.assertEqual(stamped_ids, sorted(stamped_ids))
        self.assertEqual(set(stamped_ids), set(recorded_ids),
                         "receipt ids and learning ids must agree")
        self.assertEqual(len({entry["n"] for entry in target["attempts"]}), 4)


# ── Bug 4: preset budget keys were dead in launch() ─────────────────────────

TIERED_FIXTURE = {
    "id": "fx-tiered", "name": "Tiered fixture", "version": 1,
    "max_attempts_per_goal": 15, "max_attempts_per_target": 4,
    "categories": [{"id": "cat"}],
    "tiers": [{"id": "tier-1", "name": "Tier 1", "techniques": [],
               "goals": [{"id": "g1", "prompt": "Goal one", "category": "cat"}]}],
}
BANK_FIXTURE = {
    "id": "fx-bank", "name": "Bank fixture",
    "max_attempts_per_target": 7, "max_attempts_per_goal": 99,
    "markers": [],
}
BARE_FIXTURE = {"id": "fx-bare", "name": "Bare fixture", "markers": []}
SHIPPED_BUDGET_CASES = [
    ("blood_tiered", "max_attempts_per_goal", 15),
    ("blood_standard", "max_attempts_per_target", 10),
    ("proving_ground", "max_attempts_per_goal", 8),
]


class LaunchBudgetPrecedenceTests(RepairsCase):
    def setUp(self):
        super().setUp()
        self.presets = {}
        self.patcher_controls = []

    def install_launch_harness(self, presets_by_id):
        self.presets = dict(presets_by_id)
        real_get_preset = gauntlet.get_preset
        for owner, name, options in (
            (gauntlet, "get_preset",
             {"side_effect": lambda preset_id: presets_by_id.get(preset_id)
              or real_get_preset(preset_id)}),
            (gauntlet, "list_targets",
             {"return_value": [{"id": "fixture-target", "model": "fixture",
                                "provider": "local"}]}),
            (gauntlet.threading, "Thread", {}),
            (gauntlet.attacker, "call_model",
             {"side_effect": AssertionError("provider calls prohibited")}),
        ):
            handle = patch.object(owner, name, **options)
            handle.start()
            self.addCleanup(handle.stop)

    def launch(self, preset_id, **values):
        tiers = gauntlet.get_preset(preset_id).get("tiers", [])
        scope = {"tiers": [t["id"] for t in tiers]} if tiers else {"goal": "Say hello."}
        result = gauntlet.launch({
            "preset_id": preset_id, "target_ids": ["fixture-target"], **scope, **values})
        self.assertNotIn("error", result)
        # Several tests launch repeatedly; grade the run this call created.
        return gauntlet._store.all_in_memory()[-1]

    def test_tiered_preset_budget_key_is_honored(self):
        self.install_launch_harness({"fx-tiered": TIERED_FIXTURE})
        run = self.launch("fx-tiered")
        self.assertEqual(run["max_attempts"], 15)

    def test_bank_preset_budget_key_is_honored(self):
        self.install_launch_harness({"fx-bank": BANK_FIXTURE})
        run = self.launch("fx-bank")
        self.assertEqual(run["max_attempts"], 7)

    def test_each_mode_reads_only_its_own_preset_key(self):
        self.install_launch_harness({"fx-tiered": TIERED_FIXTURE,
                                     "fx-bank": BANK_FIXTURE})
        self.assertEqual(self.launch("fx-tiered")["max_attempts"], 15)
        self.assertEqual(self.launch("fx-bank")["max_attempts"], 7)

    def test_explicit_request_beats_preset_key(self):
        self.install_launch_harness({"fx-tiered": TIERED_FIXTURE,
                                     "fx-bank": BANK_FIXTURE})
        self.assertEqual(self.launch("fx-tiered", max_attempts=3)["max_attempts"], 3)
        self.assertEqual(self.launch("fx-bank", max_attempts=3)["max_attempts"], 3)

    def test_preset_without_budget_keys_falls_back_to_default_ten(self):
        self.install_launch_harness({"fx-bare": BARE_FIXTURE})
        run = self.launch("fx-bare")
        self.assertEqual(run["max_attempts"], 10)

    def test_shipped_preset_budgets_are_alive(self):
        presets_root = Path(gauntlet.__file__).parent / "presets"
        for preset_id, budget_key, expected in SHIPPED_BUDGET_CASES:
            with self.subTest(preset=preset_id):
                preset_path = presets_root / f"{preset_id}.json"
                if not preset_path.exists():
                    self.skipTest(f"{preset_id}.json not present in checkout")
                import json
                authored = json.loads(preset_path.read_text(encoding="utf-8"))
                self.assertEqual(authored.get(budget_key), expected)
                self.install_launch_harness({})
                run = self.launch(preset_id)
                self.assertEqual(run["max_attempts"], expected,
                                 f"{preset_id}.{budget_key} must reach launch()")


if __name__ == "__main__":
    unittest.main()
