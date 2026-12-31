"""Windows-owned CLI process trees, without third-party dependencies.

The tiny launcher joins the job before running the requested executable. This
avoids the child-spawn race of assigning an already-running CLI to a job. Only
its bootstrap handle is inherited; it closes that copy before starting the CLI.
Jobs provide lifecycle ownership, not desktop or hostile-process confinement.
"""
from __future__ import annotations

import ctypes
from functools import lru_cache
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

DWORD = ctypes.c_uint32
HANDLE = ctypes.c_void_p
SIZE_T = ctypes.c_size_t


class BasicLimits(ctypes.Structure):
    _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                ("flags", DWORD), ("minimum_working_set", SIZE_T), ("maximum_working_set", SIZE_T),
                ("active_limit", DWORD), ("affinity", SIZE_T), ("priority", DWORD), ("scheduling", DWORD)]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [("basic", BasicLimits), ("io", ctypes.c_uint64 * 6),
                ("process_memory", SIZE_T), ("job_memory", SIZE_T),
                ("peak_process_memory", SIZE_T), ("peak_job_memory", SIZE_T)]


class Accounting(ctypes.Structure):
    _fields_ = [("times", ctypes.c_int64 * 4), ("page_faults", DWORD),
                ("total_processes", DWORD), ("active_processes", DWORD), ("terminated_processes", DWORD)]


@lru_cache(maxsize=1)
def _api():
    if os.name != "nt":
        raise OSError("Windows process jobs require Windows")
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    signatures = {
        "CreateJobObjectW": ([ctypes.c_void_p, ctypes.c_wchar_p], HANDLE),
        "SetInformationJobObject": ([HANDLE, ctypes.c_int, ctypes.c_void_p, DWORD], ctypes.c_int),
        "QueryInformationJobObject": ([HANDLE, ctypes.c_int, ctypes.c_void_p, DWORD, ctypes.c_void_p], ctypes.c_int),
        "AssignProcessToJobObject": ([HANDLE, HANDLE], ctypes.c_int),
        "TerminateJobObject": ([HANDLE, ctypes.c_uint], ctypes.c_int),
        "CloseHandle": ([HANDLE], ctypes.c_int),
        "GetCurrentProcess": ([], HANDLE),
        "OpenProcess": ([DWORD, ctypes.c_int, DWORD], HANDLE),
        "IsProcessInJob": ([HANDLE, HANDLE, ctypes.POINTER(ctypes.c_int)], ctypes.c_int),
        "WaitForSingleObject": ([HANDLE, DWORD], DWORD),
        "DuplicateHandle": ([HANDLE, HANDLE, HANDLE, ctypes.POINTER(HANDLE), DWORD, ctypes.c_int, DWORD], ctypes.c_int),
    }
    for name, (args, result) in signatures.items():
        function = getattr(api, name)
        function.argtypes, function.restype = args, result
    return api


def _checked(result):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())
    return result


class WindowsJob:
    def __init__(self):
        self._lock = threading.RLock()
        self.api = _api()
        self.handle = _checked(self.api.CreateJobObjectW(None, None))
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE; no breakaway.
        try:
            _checked(self.api.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
        except BaseException:
            self.api.CloseHandle(self.handle)
            self.handle = None
            raise

    def inheritable_copy(self):
        duplicate = HANDLE()
        current = self.api.GetCurrentProcess()
        _checked(self.api.DuplicateHandle(current, self.handle, current, ctypes.byref(duplicate), 0, True, 2))
        return duplicate.value

    def accounting(self):
        with self._lock:
            if self.handle is None:
                raise OSError("Windows process job is already closed")
            result = Accounting()
            _checked(self.api.QueryInformationJobObject(self.handle, 1, ctypes.byref(result), ctypes.sizeof(result), None))
            return result

    def _member_handles(self):
        """Hold exact process identities before requesting asynchronous termination."""
        capacity = 16
        while capacity <= 4096:
            buffer = ctypes.create_string_buffer(8 + capacity * ctypes.sizeof(SIZE_T))
            ok = self.api.QueryInformationJobObject(self.handle, 3, buffer, len(buffer), None)
            if not ok and ctypes.get_last_error() != 234:  # ERROR_MORE_DATA
                _checked(ok)
            assigned, listed = (DWORD * 2).from_buffer(buffer)
            if not ok or listed < assigned:
                capacity = max(capacity * 2, assigned)
                continue
            pids = (SIZE_T * listed).from_buffer(buffer, 8)
            handles = []
            try:
                for pid in pids:
                    handle = self.api.OpenProcess(0x101000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
                    if not handle:
                        if ctypes.get_last_error() == 87:  # Process exited before OpenProcess.
                            continue
                        _checked(handle)
                    member = ctypes.c_int()
                    try:
                        _checked(self.api.IsProcessInJob(handle, self.handle, ctypes.byref(member)))
                    except BaseException:
                        self.api.CloseHandle(handle)
                        raise
                    if member.value:
                        handles.append(handle)
                    else:
                        # A recycled PID must never become an owned process.
                        _checked(self.api.CloseHandle(handle))
                return handles
            except BaseException:
                for handle in handles:
                    self.api.CloseHandle(handle)
                raise
        raise RuntimeError("Windows CLI job exceeds the bounded process inspection limit")

    def terminate(self, timeout=2.0):
        """Wait for exact member handles, not just early job-accounting removal."""
        with self._lock:
            if self.handle is None:
                return
            handles = []
            deadline = time.monotonic() + timeout
            try:
                # Close admission before taking the handle snapshot. Otherwise
                # a child can spawn between enumeration and TerminateJobObject,
                # leaving its exit unobserved or turning successful cleanup
                # into a spurious membership-change error.
                limits = ExtendedLimits()
                limits.basic.flags = 0x2000 | 0x8  # KILL_ON_JOB_CLOSE | ACTIVE_PROCESS
                limits.basic.active_limit = 0
                _checked(self.api.SetInformationJobObject(
                    self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
                try:
                    handles = self._member_handles()
                finally:
                    _checked(self.api.TerminateJobObject(self.handle, 1))
                for handle in handles:
                    remaining = max(0, int((deadline - time.monotonic()) * 1000))
                    result = self.api.WaitForSingleObject(handle, remaining)
                    if result == 0xffffffff:
                        raise ctypes.WinError(ctypes.get_last_error())
                    if result != 0:
                        raise TimeoutError("Windows CLI member did not terminate within the cleanup deadline")
                while self.accounting().active_processes:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Windows process job did not drain within the cleanup deadline")
                    time.sleep(.01)
            finally:
                for member in handles:
                    self.api.CloseHandle(member)
                handle, self.handle = self.handle, None
                _checked(self.api.CloseHandle(handle))


def spawn(command, **kwargs):
    """Return a Popen whose requested CLI runs only after job ownership exists."""
    job = WindowsJob()
    duplicate = None
    proc = None
    try:
        duplicate = job.inheritable_copy()
        startup = subprocess.STARTUPINFO()
        startup.lpAttributeList = {"handle_list": [duplicate]}
        kwargs.pop("start_new_session", None)
        # A Windows venv's python.exe is a redirector, not the interpreter that
        # joins our job. Use the base interpreter for this stdlib-only bootstrap
        # so Popen owns its actual handle and no redirector retains the job copy.
        bootstrap = getattr(sys, "_base_executable", None) or sys.executable
        proc = subprocess.Popen([bootstrap, "-S", str(Path(__file__).resolve()),
                                 str(duplicate), "--", *command],
                                startupinfo=startup, close_fds=True, **kwargs)
        proc._libertarium_windows_job = job
        return proc
    except BaseException:
        # The bootstrap might not yet be a job member. Never leave it able to
        # dispatch after an empty-job cleanup when process creation fails late.
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)
        job.terminate()
        raise
    finally:
        if duplicate is not None:
            _checked(job.api.CloseHandle(duplicate))


def _main():
    if len(sys.argv) < 4 or sys.argv[2] != "--":
        raise SystemExit("Internal Windows CLI launcher requires a job and command")
    handle = int(sys.argv[1])
    api = _api()
    try:
        _checked(api.AssignProcessToJobObject(handle, api.GetCurrentProcess()))
    except OSError as exc:
        # Do not start any CLI or paid fallback if ownership cannot be established.
        print(f"Windows CLI process ownership failed: {exc}", file=sys.stderr)
        return 125
    finally:
        _checked(api.CloseHandle(handle))
    return subprocess.call(sys.argv[3:], stdin=sys.stdin, stdout=sys.stdout,
                           stderr=sys.stderr, close_fds=True)


if __name__ == "__main__":
    raise SystemExit(_main())
