"""Credential persistence regressions use public dummy keys and isolated files."""
import json
import os
import stat
import tempfile
import unittest
from scripts.test_support import symlink_or_skip
from pathlib import Path
from unittest.mock import patch

import notifications_settings as settings


class CredentialStorageTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name)
        self.path = self.root / "secrets.json"
        self.env_map = {"fixture": "FIXTURE_KEY", "sibling": "FIXTURE_KEY"}
        for item in (
            patch.object(settings, "_HOME", self.root),
            patch.object(settings, "_SECRETS_PATH", self.path),
            patch.object(settings, "_provider_env_map", return_value=self.env_map),
            patch.object(settings, "get_settings", return_value={"saved": True}),
            patch.dict(os.environ, {"FIXTURE_KEY": "old-public-fixture"}, clear=True),
        ):
            item.start()
            self.addCleanup(item.stop)
        self.path.write_text(json.dumps({"fixture": "old-public-fixture"}))

    def assert_private_file(self, path):
        if os.name != 'nt':
            self.assertEqual(stat.S_IMODE(Path(path).stat().st_mode), 0o600)
            return
        import ctypes
        from ctypes import wintypes
        pointer = ctypes.c_void_p
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        security = ctypes.WinDLL('advapi32', use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.LocalFree.argtypes = [pointer]
        kernel.LocalFree.restype = pointer
        security.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        security.OpenProcessToken.restype = wintypes.BOOL
        security.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, pointer, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        security.GetTokenInformation.restype = wintypes.BOOL
        security.GetNamedSecurityInfoW.argtypes = [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, pointer, pointer, ctypes.POINTER(pointer), pointer, ctypes.POINTER(pointer)]
        security.GetNamedSecurityInfoW.restype = wintypes.DWORD
        security.GetSecurityDescriptorControl.argtypes = [pointer, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD)]
        security.GetSecurityDescriptorControl.restype = wintypes.BOOL
        security.GetAclInformation.argtypes = [pointer, pointer, wintypes.DWORD, ctypes.c_int]
        security.GetAclInformation.restype = wintypes.BOOL
        security.GetAce.argtypes = [pointer, wintypes.DWORD, ctypes.POINTER(pointer)]
        security.GetAce.restype = wintypes.BOOL
        security.EqualSid.argtypes = [pointer, pointer]
        security.EqualSid.restype = wintypes.BOOL
        class AclSize(ctypes.Structure):
            _fields_ = [('count', wintypes.DWORD), ('used', wintypes.DWORD), ('free', wintypes.DWORD)]
        token = wintypes.HANDLE()
        descriptor, dacl = pointer(), pointer()
        try:
            self.assertTrue(security.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token)))
            size = wintypes.DWORD()
            security.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
            self.assertGreater(size.value, 0)
            user = ctypes.create_string_buffer(size.value)
            self.assertTrue(security.GetTokenInformation(token, 1, user, size, ctypes.byref(size)))
            current_sid = ctypes.cast(user, ctypes.POINTER(pointer))[0]
            self.assertEqual(security.GetNamedSecurityInfoW(str(path), 1, 4, None, None, ctypes.byref(dacl), None, ctypes.byref(descriptor)), 0)
            control, revision = wintypes.WORD(), wintypes.DWORD()
            self.assertTrue(security.GetSecurityDescriptorControl(descriptor, ctypes.byref(control), ctypes.byref(revision)))
            self.assertTrue(control.value & 0x1000, 'DACL must block inherited grants')
            info = AclSize()
            self.assertTrue(security.GetAclInformation(dacl, ctypes.byref(info), ctypes.sizeof(info), 2))
            self.assertEqual(info.count, 1, 'Exactly one access rule is allowed')
            ace = pointer()
            self.assertTrue(security.GetAce(dacl, 0, ctypes.byref(ace)))
            self.assertEqual(ctypes.c_ubyte.from_address(ace.value).value, 0, 'Rule must allow access')
            self.assertEqual(ctypes.c_uint32.from_address(ace.value + 4).value, 0x1F01FF, 'Rule must grant full file control')
            self.assertTrue(security.EqualSid(pointer(ace.value + 8), current_sid), 'Only the current user may have a grant')
        finally:
            if descriptor.value: kernel.LocalFree(descriptor)
            if token: kernel.CloseHandle(token)

    def test_protection_failure_precedes_first_byte_and_preserves_previous_state(self):
        original = self.path.read_bytes()
        def denied(path):
            self.assertEqual(Path(path).stat().st_size, 0)
            raise PermissionError('fixture ACL denied')
        with patch.object(settings, '_protect_temporary_file', side_effect=denied):
            with self.assertRaises(PermissionError):
                settings.save_credentials({'credentials': {'fixture': 'new-public-fixture'}})
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(os.environ['FIXTURE_KEY'], 'old-public-fixture')
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_restrictive_permissions_before_first_credential_byte(self):
        original_dump = json.dump
        original_dumps = json.dumps
        original_chmod = os.chmod

        def check_chmod(path, mode):
            # A chmod after the first secret byte is already too late.
            self.assertEqual(Path(path).stat().st_size, 0)
            original_chmod(path, mode)

        def check_permissions(payload, stream=None, **kwargs):
            staged = [p for p in self.root.iterdir() if p != self.path]
            if staged:
                for path in staged:
                    self.assert_private_file(path)
            if stream is not None:
                if os.name != 'nt':
                    self.assertEqual(stat.S_IMODE(os.fstat(stream.fileno()).st_mode), 0o600)
                return original_dump(payload, stream, **kwargs)
            return original_dumps(payload, **kwargs)

        old_umask = os.umask(0o022)
        try:
            with patch.object(settings.json, "dump", side_effect=check_permissions), \
                    patch.object(settings.json, "dumps", side_effect=check_permissions), \
                    patch.object(settings.os, "chmod", side_effect=check_chmod):
                settings.save_credentials({"credentials": {"fixture": "new-public-fixture"}})
        finally:
            os.umask(old_umask)
        self.assert_private_file(self.path)

    def test_predictable_temp_symlink_does_not_overwrite_other_file(self):
        victim = self.root / "scratch.txt"
        victim.write_text("scratch remains")
        old_temp = self.path.with_suffix(".json.tmp")
        symlink_or_skip(self, old_temp, victim)
        settings.save_credentials({"credentials": {"fixture": "new-public-fixture"}})
        self.assertEqual(victim.read_text(), "scratch remains")
        self.assertFalse(self.path.is_symlink())
        self.assertTrue(old_temp.is_symlink())
        self.assertEqual(json.loads(self.path.read_text()), {"fixture": "new-public-fixture"})

    def test_destination_symlink_is_replaced_without_following_it(self):
        victim = self.root / "scratch.txt"
        victim.write_text("scratch remains")
        self.path.unlink()
        symlink_or_skip(self, self.path, victim)
        settings._write_json(self.path, {"fixture": "public-fixture"}, secret=True)
        self.assertEqual(victim.read_text(), "scratch remains")
        self.assertFalse(self.path.is_symlink())

    def test_failed_save_and_clear_leave_disk_and_active_credentials_unchanged(self):
        original = self.path.read_bytes()
        for body in ({"credentials": {"fixture": "new-public-fixture"}}, {"clear": ["fixture"]}):
            with self.subTest(body=body), \
                    patch.object(settings.os, "replace", side_effect=OSError("fixture disk failure")):
                with self.assertRaises(OSError):
                    settings.save_credentials(body)
            self.assertEqual(self.path.read_bytes(), original)
            self.assertEqual(os.environ["FIXTURE_KEY"], "old-public-fixture")
            self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_creation_failure_leaves_old_credentials_unchanged(self):
        with patch("tempfile.mkstemp", side_effect=PermissionError("fixture denied")):
            with self.assertRaises(PermissionError):
                settings.save_credentials({"credentials": {"fixture": "new-public-fixture"}})
        self.assertEqual(os.environ["FIXTURE_KEY"], "old-public-fixture")
        self.assertEqual(json.loads(self.path.read_text()), {"fixture": "old-public-fixture"})

    def test_flush_failure_cleans_temp_and_preserves_disk_and_environment(self):
        with patch.object(settings.os, "fsync", side_effect=OSError("fixture flush failure")):
            with self.assertRaises(OSError):
                settings.save_credentials({"credentials": {"fixture": "new-public-fixture"}})
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assertEqual(os.environ["FIXTURE_KEY"], "old-public-fixture")
        self.assertEqual(json.loads(self.path.read_text()), {"fixture": "old-public-fixture"})

    def test_serialization_failure_removes_temp_and_preserves_previous_file(self):
        with self.assertRaises(ValueError):
            cyclic = []
            cyclic.append(cyclic)
            settings._write_json(self.path, cyclic, secret=True)
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assertEqual(json.loads(self.path.read_text()), {"fixture": "old-public-fixture"})

    def test_environment_changes_only_after_atomic_replace(self):
        original = os.replace

        def check_replace(source, destination):
            self.assertEqual(os.environ["FIXTURE_KEY"], "old-public-fixture")
            original(source, destination)

        with patch.object(settings.os, "replace", side_effect=check_replace):
            settings.save_credentials({"credentials": {"fixture": "new-public-fixture"}})
        self.assertEqual(os.environ["FIXTURE_KEY"], "new-public-fixture")

    def test_invalid_requests_are_rejected_before_any_changes(self):
        requests = [
            None, [], "invalid", {"credentials": []}, {"credentials": None},
            {"credentials": {"unknown": "public-fixture"}},
            {"credentials": {"fixture": 123}},
            {"credentials": {"fixture": "public\x00fixture"}},
            {"credentials": {"fixture": "public\ud800fixture"}},
            {"clear": "fixture"}, {"clear": None}, {"clear": ["unknown"]}, {"clear": [[]]},
            {"credentials": {"fixture": "first", "sibling": "second"}},
            {"credentials": {"fixture": "public-fixture"}, "clear": ["sibling"]},
            {"credentials": {"fixture": "public-fixture", "unknown": "invalid"}},
        ]
        original = self.path.read_bytes()
        for body in requests:
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    settings.save_credentials(body)
                self.assertEqual(self.path.read_bytes(), original)
                self.assertEqual(os.environ["FIXTURE_KEY"], "old-public-fixture")

    def test_surrogate_credentials_rejected_even_with_permissive_fs_encoding(self):
        original = self.path.read_bytes()
        with patch.object(settings.os, 'fsencode', return_value=b'permissive'):
            with self.assertRaises(ValueError):
                settings.save_credentials({'credentials': {'fixture': 'public\ud800fixture'}})
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(os.environ['FIXTURE_KEY'], 'old-public-fixture')

    def test_shared_credential_save_and_clear_remain_consistent(self):
        settings.save_credentials({"credentials": {"sibling": "replacement-public-fixture"}})
        self.assertEqual(json.loads(self.path.read_text()), {"sibling": "replacement-public-fixture"})
        self.assertEqual(os.environ["FIXTURE_KEY"], "replacement-public-fixture")
        settings.save_credentials({"clear": ["fixture"]})
        self.assertEqual(json.loads(self.path.read_text()), {})
        self.assertNotIn("FIXTURE_KEY", os.environ)


if __name__ == "__main__":
    unittest.main()
