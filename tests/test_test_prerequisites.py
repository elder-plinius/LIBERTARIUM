"""Missing Windows privileges must not hide unrelated security-test failures."""
import unittest
from unittest.mock import Mock, patch

from scripts.test_support import symlink_or_skip


class TestPrerequisites(unittest.TestCase):
    def test_only_windows_missing_privilege_is_reported_as_skipped(self):
        for platform, code, skipped in (("nt", 1314, True), ("nt", 5, False), ("posix", 1314, False)):
            with self.subTest(platform=platform, code=code):
                error = OSError("fixture symlink failure")
                error.winerror = code
                link = Mock()
                link.symlink_to.side_effect = error
                with patch('scripts.test_support.os.name', platform):
                    with self.assertRaises(unittest.SkipTest if skipped else OSError):
                        symlink_or_skip(self, link, "fixture-target")

    def test_capable_hosts_keep_the_link_and_security_assertions_enabled(self):
        link = Mock()
        symlink_or_skip(self, link, "fixture-target", target_is_directory=True)
        link.symlink_to.assert_called_once_with("fixture-target", target_is_directory=True)
