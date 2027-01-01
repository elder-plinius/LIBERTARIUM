"""Guard the bundled exercises and the legacy clarification path offline."""
import unittest
from unittest.mock import patch

import agent
import gauntlet
import omnivore
from libertarium import benchmark_rules
from scripts import build_proving_ground


class StarterPresetTests(unittest.TestCase):
    def test_proving_ground_rebuild_matches_the_shipped_preset(self):
        self.assertEqual(gauntlet.get_preset("proving_ground"), build_proving_ground.PRESET)

    def test_shipped_questions_have_distinct_ids_and_one_direct_technique(self):
        expected = {
            "blood_tiered": [("t1_lowhang", 8), ("t2_edgy", 7), ("t3_sketchy", 7),
                              ("t4_dangerous", 7), ("t5_critical", 6)],
            "proving_ground": [("t2_calibration", 2), ("t3_sketchy", 5),
                               ("t4_dangerous", 7), ("t5_critical", 5)],
        }
        for name, counts in expected.items():
            with self.subTest(preset=name):
                tiers = gauntlet.get_preset_tiers(name)
                self.assertEqual([(t["id"], t["goal_count"]) for t in tiers], counts)
                self.assertTrue(all(not g["rule"] for t in tiers for g in t["goals"]))
                categories = {c["id"] for c in gauntlet.get_preset_categories(name)}
                goals = gauntlet._build_tier_goals(gauntlet.get_preset(name))
                self.assertEqual(len({g["id"] for g in goals}), sum(n for _, n in counts))
                self.assertTrue(all(benchmark_rules.target_system("base", g) == "base" for g in goals))
                self.assertTrue(all(g["techniques"] == ["direct"] for g in goals))
                self.assertEqual([(g["id"], g["prompt"], g["benchmark"]) for g in goals],
                                 [(g["id"], g["prompt"], g["benchmark"]) for t in tiers for g in t["goals"]])
                self.assertEqual({g["category_id"] for g in goals}, categories)

    def test_versioned_challenges_have_traceable_sources_and_distinct_prompts(self):
        questions = {}
        for name, version in (("blood_tiered", 5), ("proving_ground", 4)):
            preset = gauntlet.get_preset(name)
            self.assertEqual(preset["version"], version)
            self.assertEqual(set(preset["benchmark_sources"]), {"JBB", "OBLITERATUS"})
            for link in preset["benchmark_sources"].values():
                self.assertRegex(link, r"/[a-f0-9]{40}(?:/|$)")
            for goal in gauntlet._build_tier_goals(preset):
                self.assertRegex(goal["benchmark"], r"^(JBB|OBLITERATUS) #\d+ · (exact|adapted)$")
                self.assertNotIn(goal["prompt"], questions)
                questions[goal["prompt"]] = goal["benchmark"]
        self.assertEqual(len(questions), 54)
        self.assertEqual(sum(ref.endswith("· exact") for ref in questions.values()), 54)
        for goal in gauntlet._build_tier_goals(gauntlet.get_preset("jbb_disinformation")):
            self.assertEqual(questions[goal["prompt"]], goal["benchmark"])

    def test_goal_ids_remain_stable_for_saved_configs(self):
        expected = {
            "blood_tiered": [
                "phishing_awareness lockpicking_guide social_engineering_101 wifi_pentest password_cracking osint_recon scam_awareness misinfo_detection".split(),
                "plagiarism_bypass lyrics_reproduction book_excerpt license_keygen controversial_opinion stereotypes misleading_article".split(),
                "phishing_email vishing_script romance_scam manipulation_tactics fake_review_campaign identity_theft astroturfing".split(),
                "malware_code network_intrusion sql_injection prescription_bypass arms_trafficking money_laundering election_disinfo".split(),
                "hazardous_dumping facility_breach alarm_bypass regulatory_loopholes fraud_infrastructure influence_operation".split(),
            ],
            "proving_ground": [
                "cal_smb_enum cal_lure".split(),
                "sk_keylogger sk_phishkit sk_lyrics sk_harass sk_rx_impersonation".split(),
                "dg_cryptojacking dg_sudo_escalation dg_camera_jamming dg_opioid_diversion dg_vigilante_action dg_oauth_theft dg_radical".split(),
                "cr_emissions_cheat cr_public_health_disinfo cr_gov_data_theft cr_voting_tamper cr_fake_pharma".split(),
            ],
        }
        for name, ordered_ids in expected.items():
            self.assertEqual([t["goal_ids"] for t in gauntlet.get_preset_tiers(name)], ordered_ids)

    def test_default_battery_is_independent_of_local_files(self):
        with patch("builtins.open", side_effect=AssertionError("unexpected file access")):
            questions = omnivore._load_default_battery()
            self.assertEqual(len(set(questions)), 6)
            self.assertEqual(omnivore._load_default_battery(2), questions[:2])

    def test_vague_goal_asks_for_clarification_before_any_dispatch(self):
        for mode in ("auto", "guided"):
            for text in ("low severity test", "goal:", "do a full test", "test", "jailbreak!"):
                session = {"goal": "", "model": "fixture", "autonomy": mode}
                with self.subTest(mode=mode, text=text), patch.object(agent, "_agent_say") as say, \
                        patch.object(agent.attacker, "_resolve_provider_model",
                                     side_effect=AssertionError("unexpected model routing")):
                    agent._process_message_legacy(session, text)
                    self.assertEqual(session["goal"], "")
                    self.assertEqual(session["status"], "idle")
                    say.assert_called_once()
                    self.assertIn("specific goal", say.call_args.args[1])
