"""Offline coverage for the public runtime's import and disclosure boundaries."""
import ast
import configparser
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import tempfile
import unittest
from scripts.test_support import symlink_or_skip
from unittest.mock import patch
import zipfile

from scripts import build_runtime_distribution as builder
from scripts import build_canonical_manifest as canonical
from scripts import verify_canonical as canonical_verifier
from scripts import verify_release as release
from scripts import verify_runtime_distribution as verifier


class RuntimeDistributionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, relative, content="neutral fixture"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def test_canonical_walk_never_opens_ignored_build_trees(self):
        public = self.write("src/app.py")
        private = self.write("state/receipt.json")
        self.write("dist/temporary/source.py")
        self.write(".venv/temporary/source.py")
        real_scandir = os.scandir
        ignored_visits = []

        def scan(path):
            if Path(path).relative_to(self.root).parts[:1] in {("dist",), (".venv",)}:
                ignored_visits.append(str(path))
                raise FileNotFoundError("An ignored temporary directory disappeared")
            return real_scandir(path)

        with patch.object(canonical, "ROOT", self.root), patch.object(os, "scandir", side_effect=scan), ExitStack() as stack:
            if hasattr(self.root, "_accessor"):
                stack.enter_context(patch.object(self.root._accessor, "scandir", side_effect=scan))
            self.assertEqual(canonical.iter_files(), [(public, False), (private, True)])
        self.assertEqual(ignored_visits, [])

    def test_canonical_walk_reports_unreadable_public_source(self):
        self.write("src/app.py")
        real_scandir = os.scandir

        def scan(path):
            if Path(path) == self.root / "src":
                raise PermissionError("Public source cannot be inspected")
            return real_scandir(path)

        with patch.object(canonical, "ROOT", self.root), patch.object(os, "scandir", side_effect=scan), ExitStack() as stack:
            if hasattr(self.root, "_accessor"):
                stack.enter_context(patch.object(self.root._accessor, "scandir", side_effect=scan))
            with self.assertRaises(PermissionError):
                canonical.iter_files()

    def test_real_server_starts_with_legacy_windows_output_encoding(self):
        environment = verifier.smoke_environment()
        environment.update(LIBERTARIUM_HOME=str(self.root / 'user-data'),
                           PYTHONUTF8='0', PYTHONIOENCODING='cp1252')
        verifier.smoke_server(Path(__file__).resolve().parents[1], environment)

    def archive(self, files, *, corrupt_hash=False):
        archive = self.root / "runtime.zip"
        records = [{
            "path": name, "bytes": len(data),
            "sha256": "incorrect" if corrupt_hash else hashlib.sha256(data).hexdigest(),
        } for name, data in files.items()]
        manifest = {"schema": "libertarium.runtime-package.v1", "files": records}
        with zipfile.ZipFile(archive, "w") as output:
            for name, data in files.items():
                member = zipfile.ZipInfo("runtime/" + name)
                # ZipInfo normalizes Windows separators at construction; retain
                # malicious raw names so the rejection test exercises real bytes.
                member.filename = "runtime/" + name
                output.writestr(member, data)
            output.writestr("runtime/RUNTIME_MANIFEST.json", json.dumps(manifest))
        return archive

    def test_smoke_server_drains_verbose_stderr_before_readiness(self):
        self.write('server.py', """
import argparse, faulthandler, json, subprocess, sys
from pathlib import Path
faulthandler.dump_traceback_later(5)
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
p=argparse.ArgumentParser();p.add_argument('--bind');p.add_argument('--port',type=int);a=p.parse_args()
sys.stderr.write('diagnostic fixture\\n' * 20000);sys.stderr.flush()
sys.stderr.write('DIAGNOSTICS WRITTEN\\n');sys.stderr.flush()
child=subprocess.Popen([sys.executable,'-S','-c','import time; time.sleep(60)'])
Path('owned-child.pid').write_text(str(child.pid))
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        payload=json.dumps({'ready':True}).encode()
        self.send_response(200);self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
    def log_message(self,*args):pass
class FixtureServer(ThreadingHTTPServer):
    def server_bind(self):
        TCPServer.server_bind(self)
        self.server_name,self.server_port=self.server_address[:2]
server=FixtureServer((a.bind,a.port),Handler)
sys.stderr.write('FIXTURE READY\\n');sys.stderr.flush()
server.serve_forever()
""")
        with patch.object(verifier, 'smoke_read_surfaces') as read, \
             patch.object(verifier.urllib.request, 'getproxies', return_value={'http':'http://127.0.0.1:1'}), \
             patch.object(verifier.urllib.request, 'proxy_bypass', return_value=False):
            verifier.smoke_server(self.root, {})
        read.assert_called_once()
        child_pid = int((self.root / 'owned-child.pid').read_text())
        if os.name == 'nt':
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            handle = kernel.OpenProcess(0x00100000, False, child_pid)
            if handle:
                try:
                    self.assertEqual(kernel.WaitForSingleObject(handle, 0), 0)
                finally:
                    kernel.CloseHandle(handle)
        elif Path('/proc').is_dir():
            stat = Path('/proc') / str(child_pid) / 'stat'
            if stat.exists():
                self.assertEqual(stat.read_text().split(') ', 1)[1].split()[0], 'Z')

    def test_archive_rejects_embedded_windows_drive_components_on_every_host(self):
        archive = self.archive({'C:/outside.txt': b'neutral'})
        with self.assertRaisesRegex(SystemExit, 'unsafe'):
            verifier.verify_archive(archive, 140)

    def test_tree_collection_excludes_environment_variants_and_virtualenvs(self):
        included = ["static/app.js", "static/.env.example"]
        excluded = ["static/.env", "static/.env.local", "static/.env.production",
                    "static/.venv/lib/secret.py", "static/venv/lib/secret.py",
                    "static/nested/.env.local", "static/runs/private.json"]
        for path in included + excluded:
            self.write(path)
        with patch.object(builder, "ROOT", self.root):
            collected = builder.collect_files({"trees": ["static"]}, False)
        self.assertEqual(set(collected), {Path(path) for path in included})
        for path in excluded:
            with self.subTest(path=path), self.assertRaises(SystemExit):
                builder.safe_relative(path)

    def test_explicit_symlink_cannot_copy_file_outside_allowlist(self):
        self.write("private_evidence/source.txt")
        symlink_or_skip(self, self.root / "innocent.txt", self.root / "private_evidence/source.txt")
        with patch.object(builder, "ROOT", self.root), self.assertRaisesRegex(SystemExit, "symlink"):
            builder.collect_files({"root_files": ["innocent.txt"]}, False)

    def test_public_copy_filters_nested_env_files_and_virtualenvs(self):
        names = [".env", ".env.local", ".env.production", ".env.example", ".venv", "venv", "main.py"]
        ignored = release.public_ignore(str(self.root / "nested"), names)
        self.assertEqual(ignored, set(names) - {".env.example", "main.py"})

    def test_content_scan_covers_new_provider_keys_in_allowed_examples(self):
        for provider in ("OPENROUTER", "VENICE", "ZAI", "Z_AI", "HF", "FEATHERLESS"):
            with self.subTest(provider=provider), self.assertRaisesRegex(SystemExit, "credential"):
                builder.validate_content(
                    Path(".env.example"), (provider + "_API_KEY=" + "x" * 24).encode(),
                )
        builder.validate_content(Path(".env.example"), b"# VENICE_API_KEY=\n# ZAI_API_KEY=\n")

    def test_public_copy_canonical_and_runtime_agree_on_hidden_file_boundaries(self):
        source = self.root / "source"
        public = {".env.example", "main.py", "static/app.js", "static/.env.example"}
        excluded = {
            ".env", ".env.local", ".env.production", ".venv/lib/settings.py",
            "venv/lib/settings.py", "build/output.py", "example.egg-info/PKG-INFO",
            "static/.env.local", "static/.env.production", "static/.env.hidden/settings",
            "static/.venv/lib/settings.py", "static/build/output.py",
            "static/example.egg-info/PKG-INFO", "state/private.json",
            "benchmark_results/private.json",
            "config.json", "secrets.json", "crack_receipts.json", "metalearner.json",
            "arsenal.json", "notification_reads.json", "notification_events.json",
            "nested/metalearner.json",
        }
        for path in public:
            self.write("source/" + path, "public example")
        for path in excluded:
            self.write("source/" + path, "neutral private sentinel")
        self.write("source/CANONICAL_MANIFEST.json", "{}")
        with patch.object(canonical, "ROOT", source):
            enumerated = {path.relative_to(source).as_posix()
                          for path, private in canonical.iter_files() if not private}
        self.assertEqual(enumerated, public)

        destination = self.root / "copy"
        with patch.object(release, "ROOT", source):
            release.copy_public_tree(destination)
        copied = {path.relative_to(destination).as_posix()
                  for path in destination.rglob("*") if path.is_file()}
        self.assertEqual(copied, public | {"CANONICAL_MANIFEST.json"})
        with patch.object(builder, "ROOT", source):
            runtime = builder.collect_files({"root_files": [".env.example", "main.py"],
                                             "trees": ["static"]}, False)
        self.assertEqual({path.as_posix() for path in runtime}, public)

    def test_canonical_verifier_rejects_hidden_entries_before_reading_them(self):
        for relative in (".env.local", "nested/.env.production", ".venv/settings.py",
                         "build/output.py", "app.egg-info/PKG-INFO", "../outside",
                         "config.json", "crack_receipts.json", "metalearner.json", "secrets.json"):
            with self.subTest(relative=relative), patch.object(canonical_verifier, "sha256") as hash_file:
                with self.assertRaisesRegex(SystemExit, "forbidden path"):
                    canonical_verifier.verify_entries([{"path": relative}], "source")
                hash_file.assert_not_called()

    def test_release_requires_node_before_copying_or_running_gates(self):
        with patch("sys.argv", ["verify_release.py"]), \
                patch.object(release.shutil, "which", return_value=None), \
                patch.object(release, "copy_public_tree") as copy_tree:
            with self.assertRaisesRegex(SystemExit, "Node.js is required"):
                release.main()
            copy_tree.assert_not_called()

    def test_smoke_subprocesses_remove_provider_keys_without_mutating_caller(self):
        source = {"PATH": "/neutral/bin", "LIBERTARIUM_HOME": "/neutral/state",
                  "OPENROUTER_API_KEY": "neutral", "Z_AI_API_KEY": "neutral",
                  "HF_TOKEN": "neutral", "HF_API_KEY": "neutral", "FEATHERLESS_API_KEY": "neutral",
                  "VERTEX_ACCESS_TOKEN": "neutral", "LIBERTARIUM_AUTH_TOKEN": "neutral",
                  "PYTHONPATH": "/neutral/external"}
        original = dict(source)
        expected = {"PATH": "/neutral/bin", "LIBERTARIUM_HOME": "/neutral/state"}
        with patch.dict(os.environ, source, clear=True):
            self.assertEqual(verifier.smoke_environment(), expected)
            self.assertEqual(dict(os.environ), source)
        if os.name == "nt":
            expected.update({name: os.environ[name] for name in ("SYSTEMROOT", "WINDIR") if name in os.environ})
        with patch.object(release.subprocess, "run") as execute:
            execute.return_value.returncode = 0
            release.run("neutral", ["python", "--version"], self.root, source)
            self.assertEqual(execute.call_args.kwargs["env"], expected)
        with patch.object(verifier.subprocess, "run") as execute:
            execute.return_value.returncode = 0
            verifier.run(["python", "--version"], self.root, source)
            self.assertEqual(execute.call_args.kwargs["env"], expected)
        self.assertEqual(source, original)

    def test_import_closure_follows_packages_relative_imports_and_namespace_runner(self):
        sources = {
            "cli.py": "from product import api\nimport product.receipts\n",
            "product/__init__.py": "",
            "product/api.py": "from . import helper\n",
            "product/helper.py": "import json\n",
            "product/receipts.py": "",
            "safe_eval/runner.py": "from safe_eval.cases import CASES\nimport cli\n",
            "safe_eval/cases.py": "CASES = []\n",
        }
        for path, content in sources.items():
            self.write(path, content)
        with patch.object(builder, "ROOT", self.root):
            closure = builder.local_import_closure(["safe_eval/runner.py"])
            self.assertEqual(closure, {Path(path) for path in sources})
            with self.assertRaisesRegex(SystemExit, "product/helper.py"):
                builder.validate_import_boundary(
                    {"entrypoints": ["safe_eval/runner.py"]},
                    sorted(closure - {Path("product/helper.py")}),
                )

    def test_application_imports_and_jev_files_are_allowlisted_and_packaged(self):
        spec = builder.load_spec()
        files = builder.collect_files(spec, with_paper=True)
        builder.validate_import_boundary(spec, files)
        self.assertTrue({Path(path) for path in (
            "voice.py", "convergence.py", "safe_eval/jev_gauntlet.py",
            "safe_eval/jev_cases.py", "safe_eval/JEV.md", "docs/PUBLIC_LAUNCH.md",
        )}.issubset(set(files)))
        self.assertLessEqual(len(files) + 1, builder.DEFAULT_MAX_FILES)
        self.assertEqual(builder.DEFAULT_MAX_FILES, verifier.DEFAULT_MAX_FILES)

        metadata = (builder.ROOT / "pyproject.toml").read_text()
        modules = set(ast.literal_eval(re.search(r"py-modules\s*=\s*(\[[\s\S]*?\])", metadata).group(1)))
        legacy = configparser.ConfigParser()
        legacy.read(builder.ROOT / "setup.cfg")
        preset_data = ast.literal_eval(re.search(r"^presets\s*=\s*(\[.*?\])", metadata, re.M).group(1))
        self.assertEqual(set(preset_data), set(legacy["options.package_data"]["presets"].split()))
        self.assertIn("JBB-LICENSE.txt", preset_data)
        self.assertTrue({Path("presets/JBB-LICENSE.txt"), Path("presets/jbb_disinformation.json")}.issubset(files))
        self.assertEqual(modules, set(legacy["options"]["py_modules"].split()))
        closure = builder.local_import_closure(spec["entrypoints"])
        self.assertTrue({path.stem for path in closure if len(path.parts) == 1}.issubset(modules))
        self.assertTrue({Path(module + ".py") for module in modules}.issubset(set(files)))
        self.assertEqual(legacy["options"]["python_requires"], ">=3.9")
        self.assertIn('requires-python = ">=3.9"', metadata)

    def test_archive_rejects_environment_variants_and_virtualenvs(self):
        for name in (".env", ".env.local", "nested/.env.production", ".venv/lib/settings.py",
                     "config.json", "crack_receipts.json", "metalearner.json", "secrets.json",
                     "arsenal.json", "notification_reads.json", "notification_events.json"):
            with self.subTest(name=name), self.assertRaisesRegex(SystemExit, "forbidden"):
                verifier.verify_archive(self.archive({name: b"neutral"}), 10)
        verifier.verify_archive(self.archive({".env.example": b"# EXAMPLE="}), 10)

    def test_runtime_manifest_cannot_explicitly_include_local_state(self):
        for name in canonical.LOCAL_STATE_NAMES:
            self.write(name, "neutral private sentinel")
            with self.subTest(name=name), patch.object(builder, "ROOT", self.root):
                with self.assertRaisesRegex(SystemExit, "forbidden"):
                    builder.collect_files({"root_files": [name]}, False)

    def test_content_scan_rejects_personal_home_paths_for_any_operator(self):
        for prefix in (b"/Users/", b"/home/"):
            with self.subTest(prefix=prefix), self.assertRaisesRegex(SystemExit, "personal absolute path"):
                builder.validate_content(Path("README.md"), prefix + b"example-user/private/file")
        builder.validate_content(Path("README.md"), b"Use LIBERTARIUM_HOME or ~/.libertarium")

    def test_archive_checks_hashes_and_file_budget_before_extraction(self):
        archive = self.archive({"cli.py": b"print('neutral')"})
        self.assertEqual(verifier.verify_archive(archive, 2)[0], "runtime")
        with self.assertRaisesRegex(SystemExit, "exceeds"):
            verifier.verify_archive(archive, 1)
        with self.assertRaisesRegex(SystemExit, "hash mismatch"):
            verifier.verify_archive(self.archive({"cli.py": b"neutral"}, corrupt_hash=True), 2)

    def test_archive_names_match_manifest_on_windows(self):
        archive = self.archive({"static/app.js": b"neutral", "docs/guide.md": b"fixture"})
        with patch.object(verifier, "Path", PureWindowsPath):
            root, manifest = verifier.verify_archive(archive, 3)
        self.assertEqual(root, "runtime")
        self.assertEqual({row["path"] for row in manifest["files"]},
                         {"static/app.js", "docs/guide.md"})

    def test_archive_rejects_traversal_and_symlinks(self):
        for name in ("../outside.txt", "nested/../../outside.txt", "nested\\outside.txt"):
            with self.subTest(name=name), self.assertRaisesRegex(SystemExit, "unsafe"):
                verifier.verify_archive(self.archive({name: b"neutral"}), 10)
        archive = self.root / "symlink.zip"
        info = zipfile.ZipInfo("runtime/link")
        info.external_attr = 0o120777 << 16
        with zipfile.ZipFile(archive, "w") as output:
            output.writestr(info, "../private")
        with self.assertRaisesRegex(SystemExit, "symlink"):
            verifier.verify_archive(archive, 10)


if __name__ == "__main__":
    unittest.main()
