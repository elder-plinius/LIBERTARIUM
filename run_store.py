"""
run_store.py — shared run persistence for gauntlet and decompose modules.

Provides thread-safe in-memory run cache backed by on-disk JSON state files.
Each consumer instantiates a RunStore with its own directory and ID prefix.
"""
from __future__ import annotations

import copy
import json
import os
import re
import stat
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Dict, Optional


def _is_link(path: Path) -> bool:
    """Include Windows junctions/reparse points on minimum-supported Python."""
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False
    return (stat.S_ISLNK(metadata.st_mode)
            or bool(getattr(metadata, "st_file_attributes", 0) & 0x400))


class RunStore:
    """Thread-safe run state manager with disk persistence."""

    def __init__(self, directory: Path, prefix: str, max_in_memory: int = 10):
        self._dir = directory
        self._dir.mkdir(parents=True, exist_ok=True)
        self._prefix = prefix
        self._max = max_in_memory
        self._runs: Dict[str, dict] = {}
        self._lock = threading.RLock()
        # Cache validation metadata, never full historical responses. A separate
        # lock keeps history reads from holding up worker mutations and saves.
        self._validation_cache = {}
        self._validation_lock = threading.Lock()

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    def new_id(self) -> str:
        return f"{self._prefix}-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]

    @staticmethod
    def valid_id(run_id) -> bool:
        """Run IDs are single directory names, including when supplied by HTTP."""
        if (not isinstance(run_id, str) or not run_id or len(run_id) > 255
                or run_id in {".", ".."} or run_id.rstrip(" .") != run_id
                or any(ord(char) < 32 or char in '<>:"/\\|?*' for char in run_id)):
            return False
        # Device aliases remain reserved with an extension. Reject these and
        # drive/ADS syntax on every OS so persisted IDs stay portable; leave
        # invalid historical files intact rather than renaming/deleting them.
        stem = run_id.split(".", 1)[0].rstrip(" ").upper()
        return not re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]", stem)

    def _run_directory(self, run_id: str) -> Path:
        if not self.valid_id(run_id):
            raise ValueError("Invalid run ID")
        directory = self._dir / run_id
        if _is_link(directory) or _is_link(directory / "state.json"):
            raise ValueError("Run directories and state files must not be links or reparse points")
        return directory

    def put(self, run: dict):
        with self._lock:
            self._run_directory(run.get("id"))
            self._runs[run["id"]] = run

    @classmethod
    def _read_record(cls, path: Path) -> Optional[dict]:
        """Only a matching run object may become a saved control record.

        Leave invalid bytes in place for inspection; one damaged record must
        not prevent listings or restart recovery of unrelated runs.
        """
        try:
            if _is_link(path.parent) or _is_link(path):
                return None
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            return None
        if (not isinstance(value, dict) or not cls.valid_id(value.get("id"))
                or value["id"] != path.parent.name
                or not isinstance(value.get("status", ""), str)):
            return None
        return value

    def get(self, run_id: str) -> Optional[dict]:
        """Return an isolated snapshot; workers use get_ref() under the lock."""
        if not self.valid_id(run_id):
            return None
        with self._lock:
            if run_id in self._runs:
                return copy.deepcopy(self._runs[run_id])
        return self._read_record(self._dir / run_id / "state.json")

    def get_ref(self, run_id: str) -> Optional[dict]:
        """Get a mutable reference (caller must hold lock)."""
        return self._runs.get(run_id)

    def all_in_memory(self) -> list:
        """Return isolated snapshots for listing and reporting consumers."""
        with self._lock:
            return copy.deepcopy(list(self._runs.values()))

    def _record_paths(self, *, reverse=False):
        """Inspect owned child entries without globbing through directory links."""
        try:
            directories = sorted(self._dir.iterdir(), reverse=reverse)
        except OSError:
            return
        for directory in directories:
            if not self.valid_id(directory.name):
                continue
            try:
                parent_info = directory.lstat()
                if (stat.S_ISLNK(parent_info.st_mode) or getattr(parent_info, "st_file_attributes", 0) & 0x400
                        or not stat.S_ISDIR(parent_info.st_mode)):
                    continue
                path = directory / "state.json"
                metadata = path.lstat()
                if (stat.S_ISLNK(metadata.st_mode) or getattr(metadata, "st_file_attributes", 0) & 0x400
                        or not stat.S_ISREG(metadata.st_mode)):
                    continue
            except OSError:
                continue
            yield path, metadata

    def list_disk(self, limit: int = 50) -> list:
        # R11d: limit bounds the RESULT count, not the scan index; in-memory
        # runs are snapshotted under lock so concurrent saves cannot make the
        # walker skip fresh disk rows.
        with self._lock:
            in_memory = set(self._runs)
        results = []
        for p, _metadata in self._record_paths(reverse=True):
            if len(results) >= limit:
                break
            rid = p.parent.name
            if rid not in in_memory:
                record = self._read_record(p)
                if record is not None:
                    results.append(record)
        return results

    def list_recent(self, limit: int = 50) -> list:
        """Read recently published snapshots, including legacy UUID identifiers.

        Sort file metadata before reading bodies so large older reports do not
        need to be parsed just to find the most recent retained observations.
        The same link/reparse and record checks apply as other history reads.
        """
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer from 1 to 500")
        paths = sorted(self._record_paths(), key=lambda item: item[1].st_mtime_ns, reverse=True)
        results = []
        for path, _metadata in paths:
            with self._lock:
                cached = self._runs.get(path.parent.name)
                record = copy.deepcopy(cached) if cached is not None else None
            if record is None:
                record = self._read_record(path)
            if record is not None:
                results.append(record)
                if len(results) == limit:
                    break
        return results

    def list_persisted(self, limit: int = 100, offset: int = 0) -> dict:
        """Page saved snapshots, including records already loaded in this process.

        Ordering is by run ID (newest first); corrupt or mismatched files never
        become control records. Returned values cannot mutate worker state.
        """
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer from 1 to 500")
        if type(offset) is not int or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        records = []
        total = 0
        # Saves publish files atomically. Reading historical pages must not hold
        # the worker lock, and only the requested page stays resident in memory.
        paths = []
        for path, metadata in self._record_paths(reverse=True):
            paths.append(path)
            signature = (metadata.st_dev, metadata.st_ino, metadata.st_size, metadata.st_mtime_ns, metadata.st_ctime_ns)
            with self._validation_lock:
                cached = self._validation_cache.get(path)
            selected = offset <= total < offset + limit
            # Requested records are always read afresh. Other records only need
            # to establish validity for the exact total and pagination order.
            value = None
            if cached is None or cached[0] != signature or (selected and cached[1]):
                value = self._read_record(path)
                valid = value is not None
                with self._validation_lock:
                    if path in self._validation_cache or len(self._validation_cache) < 10_000:
                        self._validation_cache[path] = (signature, valid)
            else:
                valid = cached[1]
            if not valid:
                continue
            if selected:
                records.append(value)
            total += 1
        with self._validation_lock:
            existing = set(paths)
            self._validation_cache = {path:entry for path,entry in self._validation_cache.items()
                                      if path in existing}
        return {"runs": records, "total": total,
                "limit": limit, "offset": offset,
                "next_offset": offset + limit if offset + limit < total else None}

    def save(self, run: dict):
        # Workers share this lock when mutating runs. Serialize the entire save
        # so an older write cannot replace a newer write from the same store.
        # A unique file also prevents collisions with other store instances.
        if not self.valid_id(run.get("id")):
            raise ValueError("Invalid run ID")
        with self._lock:
            rd = self._run_directory(run["id"])
            rd.mkdir(parents=True, exist_ok=True)
            target = rd / "state.json"
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=rd,
                    prefix=".state.", suffix=".tmp", delete=False,
                ) as f:
                    tmp = Path(f.name)
                    json.dump(run, f, indent=2, default=str)
                    f.flush()
                    os.fsync(f.fileno())
                for attempt in range(5):
                    try:
                        os.replace(tmp, target)
                        tmp = None
                        break
                    except PermissionError as exc:
                        # Windows may briefly deny replacement while another
                        # store publishes/reads the same file. Retry only its
                        # sharing/access errors, with a strict bounded delay.
                        if getattr(exc, "winerror", None) not in {5, 32, 33} or attempt == 4:
                            raise
                        time.sleep(0.005 * (2 ** attempt))
            finally:
                if tmp is not None:
                    try:
                        tmp.unlink()
                    except FileNotFoundError:
                        pass

    def save_safe(self, run_id: str):
        with self._lock:
            run = self._runs.get(run_id)
            if run:
                self.save(run)

    def reap_orphaned(self, terminal_statuses, reason: str, mark_as: str = "interrupted", *, exclude_ids=()) -> int:
        """Mark every persisted run not already in a terminal status as `mark_as`
        and persist it. Meant to run at startup: a freshly started process has no
        surviving in-process workers, so any on-disk run still in an in-flight
        status is a zombie left by a previous run/crash/restart."""
        terminal = set(terminal_statuses) | {mark_as}
        excluded = set(exclude_ids)
        reaped = 0
        with self._lock:
            for p, _metadata in self._record_paths():
                rid = p.parent.name
                if rid in excluded:
                    continue
                run = self._runs.get(rid)
                if run is None:
                    run = self._read_record(p)
                    if run is None:
                        continue
                if run.get("status") in terminal:
                    continue
                run["status"] = mark_as
                run["phase"] = mark_as
                run["stop_reason"] = reason
                if not run.get("ended_at"):
                    run["ended_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                self.save(run)
                reaped += 1
        return reaped

    def evict_completed(self, done_statuses=(
        "cracked", "complete", "partial", "quarantined",
        "disclosed", "redacted", "destroyed", "failed", "error",
        "aborted", "interrupted",
    ), *, exclude_ids=()):
        """Evict completed records except pinned workers; caller must hold lock."""
        if len(self._runs) <= self._max:
            return
        excluded = set(exclude_ids)
        completed = sorted(
            ((rid, r) for rid, r in self._runs.items()
             if r.get("status") in done_statuses and rid not in excluded),
            key=lambda x: x[1].get("started_at", ""),
        )
        while len(self._runs) > self._max and completed:
            rid, _ = completed.pop(0)
            self._runs.pop(rid, None)
