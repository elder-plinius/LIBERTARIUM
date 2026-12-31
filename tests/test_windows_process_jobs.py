"""Native Windows lifecycle checks using harmless owned Python descendants."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import harnesses


@unittest.skipUnless(os.name == "nt", "native Windows job objects")
class WindowsProcessJobs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        harnesses.reset_for_tests(self.root)
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        for name, args, result in (
            ("OpenProcess", [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32], ctypes.c_void_p),
            ("WaitForSingleObject", [ctypes.c_void_p, ctypes.c_uint32], ctypes.c_uint32),
            ("TerminateProcess", [ctypes.c_void_p, ctypes.c_uint32], ctypes.c_int),
            ("CloseHandle", [ctypes.c_void_p], ctypes.c_int),
        ):
            function = getattr(self.api, name)
            function.argtypes, function.restype = args, result

    def command(self, *, leader_exits=False, detached_pipes=False):
        sleeper = "import time;time.sleep(60)"
        child = ("import subprocess,pathlib,os,sys,time,json;"
                 f"p=subprocess.Popen([sys.executable,'-c',{sleeper!r}]);"
                 f"pathlib.Path({str(self.root/'pids.json')!r}).write_text(json.dumps([os.getpid(),p.pid]));"
                 f"pathlib.Path({str(self.root/'pids.ready')!r}).touch();"
                 "time.sleep(60)")
        pipes = ",stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL" if detached_pipes else ""
        parent = ("import subprocess,sys,time,pathlib;"
                  f"p=subprocess.Popen([sys.executable,'-c',{child!r}]{pipes});"
                  f"ready=pathlib.Path({str(self.root/'pids.ready')!r});"
                  "\nwhile not ready.exists():time.sleep(.01)\n"
                  + (f"\nwhile not pathlib.Path({str(self.root/'release')!r}).exists():time.sleep(.01)\nprint('done',flush=True)"
                     if leader_exits else "time.sleep(60)"))
        return [sys.executable, "-c", parent]

    def ready(self):
        path = self.root / "pids.json"
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            try:
                pids = json.loads(path.read_text())
                if len(pids) == 2:
                    return pids
            except (OSError, ValueError):
                pass
            time.sleep(.02)
        self.fail("Owned child and grandchild did not become ready")

    def handles(self, pids):
        handles = []
        for pid in pids:
            handle = self.api.OpenProcess(0x100001, False, pid)  # SYNCHRONIZE | TERMINATE
            if not handle:
                self.assertEqual(ctypes.get_last_error(), 87, "unexpected process-inspection failure")
            else:
                handles.append(handle)
                self.addCleanup(self.cleanup_handle, handle)
        return handles

    def cleanup_handle(self, handle):
        if self.api.WaitForSingleObject(handle, 0) == 258:
            self.api.TerminateProcess(handle, 1)
            self.api.WaitForSingleObject(handle, 3000)
        self.api.CloseHandle(handle)

    def assert_dead(self, handles, *, wait_ms=0):
        for handle in handles:
            self.assertEqual(self.api.WaitForSingleObject(handle, wait_ms), 0,
                             "Owned descendant survived the cleanup boundary")

    def observe_owned_tree(self, operation):
        """Hold identities while alive; never reopen a dead child's recycled PID."""
        outcome = {}
        def execute():
            try:
                outcome['value'] = operation()
            except BaseException as exc:
                outcome['error'] = exc
        worker = threading.Thread(target=execute)
        worker.start()
        try:
            handles = self.handles(self.ready())
            self.assertEqual(len(handles), 2)
            self.assertTrue(all(self.api.WaitForSingleObject(h, 0) == 258 for h in handles))
            (self.root / 'release').touch()
            worker.join(timeout=12)
            self.assertFalse(worker.is_alive(), 'Owned operation exceeded its bounded test deadline')
            return handles, outcome
        finally:
            (self.root / 'release').touch()
            worker.join(timeout=12)

    def test_success_preserves_unicode_input_arguments_and_exit_code(self):
        source = "import json,sys;print(json.dumps([sys.argv[1:],sys.stdin.read()],ensure_ascii=False));sys.exit(7)"
        result = harnesses._bounded_process([sys.executable, "-X", "utf8", "-c", source, "two words", "BLUE ☃"],
            input="literal\nGREEN ☃", stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", timeout=8)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(json.loads(result.stdout), [["two words", "BLUE ☃"], "literal\nGREEN ☃"])
        self.assertEqual(result.stderr, "")

    def test_stop_kills_children_and_grandchildren_even_after_launcher_exit(self):
        proc = harnesses._spawn_process(self.command(leader_exits=True), stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
        self.addCleanup(harnesses._release_windows_job, proc)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.stderr.close)
        handles = self.handles(self.ready())
        self.assertEqual(len(handles), 2)
        (self.root / 'release').touch()
        proc.wait(timeout=8)
        self.assertTrue(all(self.api.WaitForSingleObject(h, 0) == 258 for h in handles))
        harnesses._terminate_process_tree(proc)
        self.assert_dead(handles)
        harnesses._terminate_process_tree(proc)  # Concurrent/final cleanup is idempotent.

    def test_sync_timeout_kills_pipe_holders_after_launcher_exit(self):
        command = self.command(leader_exits=True)
        handles, outcome = self.observe_owned_tree(lambda: harnesses._bounded_process(
            command, input="", stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4))
        self.assertIsInstance(outcome.get('error'), subprocess.TimeoutExpired)
        self.assert_dead(handles)

    def test_immediate_timeouts_drain_launcher_before_temporary_directory_cleanup(self):
        original_spawn = harnesses._spawn_process
        for timeout in (.001, .01, .03, .1) * 2:
            with self.subTest(timeout=timeout), tempfile.TemporaryDirectory(dir=self.root) as cwd:
                spawned = []

                def capture(*args, **kwargs):
                    proc = original_spawn(*args, **kwargs)
                    spawned.append(proc)
                    return proc

                with patch.object(harnesses, "_spawn_process", side_effect=capture):
                    with self.assertRaises(subprocess.TimeoutExpired):
                        harnesses._bounded_process(
                            [sys.executable, "-c", "import time;time.sleep(60)"],
                            input=b"", stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            cwd=cwd, timeout=timeout,
                        )
                self.assertEqual(len(spawned), 1)
                self.assertIsNotNone(spawned[0].poll())
                self.assertIsNone(spawned[0]._libertarium_windows_job.handle)

    def test_success_kills_background_descendants_with_closed_pipes(self):
        command = self.command(leader_exits=True, detached_pipes=True)
        handles, outcome = self.observe_owned_tree(lambda: harnesses._bounded_process(
            command, input="", stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=8))
        self.assertNotIn('error', outcome)
        self.assertEqual(outcome['value'].returncode, 0)
        self.assertEqual(outcome['value'].stdout.strip(), "done")
        self.assert_dead(handles)

    def test_async_stop_confirms_drain_and_never_falls_back(self):
        run = dict(id="fixture", requested_adapter="codex", fallback_adapter="claude", adapter="codex",
                   prompt="benign", workspace=str(self.root), model="fixture", timeout=30,
                   events=[], output="", status="queued", stop_requested=False)
        harnesses._runs["fixture"] = run
        with patch.object(harnesses, "_command", return_value=self.command()) as command:
            worker = threading.Thread(target=harnesses._run, args=("fixture",))
            worker.start()
            try:
                handles = self.handles(self.ready())
                self.assertEqual(len(handles), 2)
                receipt = harnesses.stop("fixture")
                self.assertEqual(receipt, {"ok": True, "status": "stopped"})
                self.assert_dead(handles)
            finally:
                harnesses.stop("fixture")
                worker.join(timeout=5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(command.call_count, 1)
        self.assertNotIn("fixture", harnesses._processes)
        self.assertEqual(run["status"], "stopped")

    def test_async_timeout_never_falls_back_and_releases_owned_tree(self):
        run = dict(id="fixture", requested_adapter="codex", fallback_adapter="claude", adapter="codex",
                   prompt="benign", workspace=str(self.root), model="fixture", timeout=4,
                   events=[], output="", status="queued", stop_requested=False)
        harnesses._runs["fixture"] = run
        with patch.object(harnesses, "_command", return_value=self.command(leader_exits=True)) as command:
            handles, outcome = self.observe_owned_tree(lambda: harnesses._run("fixture"))
        self.assertNotIn('error', outcome)
        self.assertEqual(command.call_count, 1)
        self.assertEqual(run["status"], "failed")
        self.assertIn("timed out", run["error"])
        self.assert_dead(handles)
        self.assertNotIn("fixture", harnesses._processes)

    def test_controller_crash_closes_job_and_terminates_owned_descendants(self):
        command = self.command()
        source = ("import sys,time;"
                  f"sys.path.insert(0,{str(harnesses.HERE)!r});import harnesses;"
                  f"p=harnesses._spawn_process({command!r},stdin=-3,stdout=-3,stderr=-3);"
                  "time.sleep(60)")
        controller = subprocess.Popen([sys.executable, "-c", source], cwd=harnesses.HERE,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            handles = self.handles(self.ready())
            self.assertEqual(len(handles), 2)
            controller.terminate()
            controller.wait(timeout=5)
            self.assert_dead(handles, wait_ms=3000)
        finally:
            if controller.poll() is None:
                controller.kill()
            controller.wait(timeout=5)

    def test_venv_controller_crash_does_not_leave_a_bootstrap_job_handle(self):
        environment = self.root / "isolated-python"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(environment)],
                       check=True, timeout=30, capture_output=True)
        executable = environment / "Scripts" / "python.exe"
        env = dict(os.environ, __PYVENV_LAUNCHER__=str(executable))
        command = self.command()
        source = ("import sys,time;"
                  f"assert sys.executable.lower()=={str(executable).lower()!r};"
                  f"sys.path.insert(0,{str(harnesses.HERE)!r});import harnesses;"
                  f"p=harnesses._spawn_process({command!r},stdin=-3,stdout=-3,stderr=-3);"
                  "time.sleep(60)")
        # Match CPython's multiprocessing entry: own the interpreter handle,
        # preserving the venv identity without an extra redirector parent.
        controller = subprocess.Popen([sys._base_executable, "-c", source], env=env,
                                      cwd=harnesses.HERE, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            handles = self.handles(self.ready())
            self.assertEqual(len(handles), 2)
            controller.terminate()
            controller.wait(timeout=5)
            self.assert_dead(handles, wait_ms=3000)
        finally:
            if controller.poll() is None:
                controller.kill()
            controller.wait(timeout=5)

    def test_cleanup_prevents_new_descendants_before_handle_snapshot(self):
        from libertarium.windows_process import WindowsJob
        ready, release, attempted = (self.root / name for name in ('ready', 'release', 'attempted'))
        marker = self.root / 'must-not-run'
        payload = f"from pathlib import Path;Path({str(marker)!r}).write_text('unexpected')"
        source = ("import subprocess,time;from pathlib import Path\n"
                  f"Path({str(ready)!r}).touch()\n"
                  f"while not Path({str(release)!r}).exists():time.sleep(.01)\n"
                  "try:\n"
                  f" subprocess.Popen([{sys._base_executable!r},'-c',{payload!r}]).wait()\n"
                  "except OSError:\n pass\n"
                  f"Path({str(attempted)!r}).touch()\n"
                  "time.sleep(60)\n")
        proc = harnesses._spawn_process([sys.executable, '-c', source],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(harnesses._terminate_process_tree, proc)
        deadline = time.monotonic() + 8
        while not ready.exists():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.01)
        original = WindowsJob._member_handles
        def snapshot(job):
            release.touch()
            deadline = time.monotonic() + 1
            while not attempted.exists():
                self.assertLess(time.monotonic(), deadline, 'Fixture did not attempt a concurrent child')
                time.sleep(.01)
            return original(job)
        with patch.object(WindowsJob, '_member_handles', snapshot):
            harnesses._terminate_process_tree(proc)
        self.assertFalse(marker.exists(), 'A child executed after cleanup admission closed')
        self.assertIsNone(proc._libertarium_windows_job.handle)

    def test_ownership_failure_never_dispatches_requested_executable_or_fallback(self):
        from libertarium.windows_process import WindowsJob
        marker = self.root / "must-not-execute"
        source = f"from pathlib import Path;Path({str(marker)!r}).write_text('unexpected')"
        self.api.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
        self.api.CreateEventW.restype = ctypes.c_void_p
        event = self.api.CreateEventW(None, True, False, None)
        self.assertTrue(event)
        os.set_handle_inheritable(event, True)
        run = dict(id="fixture", requested_adapter="codex", fallback_adapter="claude", adapter="codex",
                   prompt="benign", workspace=str(self.root), model="fixture", timeout=8,
                   events=[], output="", status="queued", stop_requested=False)
        harnesses._runs["fixture"] = run
        # The bootstrap inherits a real event handle, not a job. Its assignment
        # must fail before running the supplied command. The parent still owns
        # a valid empty job and must detect the failure without paid fallback.
        with patch.object(WindowsJob, "inheritable_copy", return_value=event), \
                patch.object(harnesses, "_command", return_value=[sys.executable, "-c", source]) as command:
            harnesses._run("fixture")
        self.assertFalse(marker.exists())
        self.assertEqual(command.call_count, 1)
        self.assertEqual(run["status"], "failed")
        self.assertIn("ownership failed", run["error"])
