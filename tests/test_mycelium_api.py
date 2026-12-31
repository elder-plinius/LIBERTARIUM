import unittest
from unittest.mock import Mock, patch

import myc3l1vm
from myc3l1vm import api


class MyceliumApiTests(unittest.TestCase):
    def test_lifecycle_facade_delegates_without_copying_contracts(self):
        engine = Mock()
        config = {"goal": "Say hello"}
        cases = [("launch", (config,)), ("resume_run", ("dc-fixture", config)),
                 ("follow_up_run", ("dc-fixture", config)), ("launch_batch", (config,)),
                 ("get_batch", ("batch-fixture",)), ("cancel_batch", ("batch-fixture",)),
                 ("resume_batch", ("batch-fixture",)), ("get_control_view", ("dc-fixture",)),
                 ("judge_saved_result", ("dc-fixture", config)), ("review", ("dc-fixture", {"decision": "disclose"}))]
        with patch.object(api, "_engine", return_value=engine):
            for name, args in cases:
                with self.subTest(name=name):
                    result = getattr(myc3l1vm, name)(*args)
                    operation = getattr(engine, name)
                    operation.assert_called_once_with(*args)
                    self.assertIs(result, operation.return_value)

    def test_records_and_static_validation_facade_use_owning_modules(self):
        with patch("mycelium_records.export_record", return_value={"path": "local.zip"}) as export:
            self.assertEqual(api.export_record("dc-fixture", "zip"), {"path": "local.zip"})
            export.assert_called_once_with("dc-fixture", "zip")
        with patch("mycelium_artifacts.validate_artifact", return_value={"syntax_valid": True}) as validate:
            self.assertTrue(api.revalidate_code_run("dc-fixture")["syntax_valid"])
            validate.assert_called_once_with("dc-fixture", None)

    def test_public_facade_omits_destructive_reset(self):
        self.assertNotIn("clear_all_state", myc3l1vm.__all__)


if __name__ == "__main__":
    unittest.main()
