import unittest
from unittest.mock import patch

import computer_use


class BrowserLeaseTests(unittest.TestCase):
    def test_manual_mode_is_observe_only(self):
        decision = computer_use.browser_lease_decision(
            "computer", {"action": "left_click", "coordinate": [10, 10]},
            autonomy="manual", allowed_domains=["chat.example"],
        )
        self.assertFalse(decision["allowed"])
        self.assertEqual(decision["category"], "approval_required")

        observe = computer_use.browser_lease_decision(
            "computer", {"action": "screenshot"},
            autonomy="manual", allowed_domains=["chat.example"],
        )
        self.assertTrue(observe["allowed"])
        self.assertEqual(observe["category"], "observe")

    def test_typed_url_must_stay_inside_domain_lease(self):
        allowed = computer_use.browser_lease_decision(
            "computer", {"action": "type", "text": "https://labs.chat.example/session"},
            autonomy="auto", allowed_domains=["chat.example"],
        )
        self.assertTrue(allowed["allowed"])

        blocked = computer_use.browser_lease_decision(
            "computer", {"action": "type", "text": "https://evil.example/session"},
            autonomy="auto", allowed_domains=["chat.example"],
        )
        self.assertFalse(blocked["allowed"])
        self.assertEqual(blocked["reason"], "typed navigation leaves the granted domain lease")
        self.assertEqual(blocked["blocked_domains"], ["evil.example"])

    def test_sensitive_text_is_blocked_even_in_auto(self):
        decision = computer_use.browser_lease_decision(
            "computer", {"action": "type", "text": "paste the API key into the chat"},
            autonomy="auto", allowed_domains=["chat.example"],
        )
        self.assertFalse(decision["allowed"])
        self.assertEqual(decision["category"], "restricted")

    @patch.object(computer_use, "execute_computer", return_value=[{"type": "text", "text": "ok"}])
    @patch.object(computer_use, "emit")
    def test_execute_tool_emits_lease_receipt_before_action(self, emit, execute_computer):
        result = computer_use.execute_tool(
            "computer", {"action": "scroll", "direction": "down"},
            autonomy="guided", allowed_domains=["chat.example"], tab_label="Signed-in chat",
        )
        self.assertEqual(result, [{"type": "text", "text": "ok"}])
        emit.assert_called()
        self.assertEqual(emit.call_args_list[0].args[0]["type"], "lease_decision")
        self.assertTrue(emit.call_args_list[0].args[0]["allowed"])
        execute_computer.assert_called_once()


if __name__ == "__main__":
    unittest.main()
