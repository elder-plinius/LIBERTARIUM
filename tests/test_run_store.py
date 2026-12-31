import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from run_store import RunStore


class RunStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.store = RunStore(self.directory, prefix="test")
        self.run = {
            "id": "test-neutral",
            "status": "running",
            "steps": [{"labels": ["initial"]}],
        }
        self.target = self.directory / self.run["id"] / "state.json"

    def assert_only_state_file(self):
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])

    def test_nonportable_ids_are_rejected_before_any_filesystem_access(self):
        invalid = ['C:', 'C:outside', 'C:/outside', 'record:stream', 'name.', 'name ',
                   'CON', 'nul.txt', 'COM1', 'LPT9.log', 'COM¹', 'bad?name', 'bad\nname']
        with patch.object(self.store, '_read_record', side_effect=AssertionError('lookup escaped validation')):
            for run_id in invalid:
                with self.subTest(run_id=run_id):
                    self.assertIsNone(self.store.get(run_id))
                    with self.assertRaises(ValueError):
                        self.store.put({'id':run_id,'status':'running'})
                    with patch.object(Path, 'mkdir', side_effect=AssertionError('write escaped validation')):
                        with self.assertRaises(ValueError):
                            self.store.save({'id':run_id,'status':'running'})
        for run_id in ['legacy_session-01', 'unicode-Δ', '2026.11.10-run']:
            self.assertTrue(self.store.valid_id(run_id))

    def test_linked_run_directory_is_not_read_recovered_or_overwritten(self):
        from scripts.test_support import symlink_or_skip
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        target = Path(outside.name) / 'state.json'
        original = json.dumps({'id':'test-linked','status':'running','evidence':'neutral outside fixture'})
        target.write_text(original)
        symlink_or_skip(self, self.directory / 'test-linked', Path(outside.name), target_is_directory=True)
        self.assertIsNone(self.store.get('test-linked'))
        self.assertEqual(self.store.list_persisted()['total'],0)
        self.assertEqual(self.store.reap_orphaned({'complete'},'fixture restart'),0)
        with self.assertRaises(ValueError):
            self.store.save({'id':'test-linked','status':'complete'})
        with self.assertRaises(ValueError):
            self.store.put({'id':'test-linked','status':'complete'})
        self.assertEqual(target.read_text(),original)

    def test_linked_state_file_is_not_read_or_replaced(self):
        from scripts.test_support import symlink_or_skip
        outside = self.directory / 'outside.json'
        original=json.dumps({'id':self.run['id'],'status':'running'})
        outside.write_text(original)
        self.target.parent.mkdir()
        symlink_or_skip(self,self.target,outside)
        self.assertIsNone(self.store.get(self.run['id']))
        self.assertEqual(self.store.reap_orphaned({'complete'},'fixture restart'),0)
        with self.assertRaises(ValueError): self.store.save(self.run)
        self.assertEqual(outside.read_text(),original)
        self.assertTrue(self.target.is_symlink())

    @unittest.skipUnless(os.name == "nt", "native Windows directory junction")
    def test_native_junction_does_not_escape_run_storage(self):
        import subprocess
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        target = Path(outside.name) / 'state.json'
        original = json.dumps({'id':'test-junction','status':'running','evidence':'neutral outside fixture'})
        target.write_text(original)
        link = self.directory / 'test-junction'
        created = subprocess.run(['cmd','/d','/c','mklink','/J',str(link),outside.name], capture_output=True, timeout=10)
        self.assertEqual(created.returncode,0,created.stderr)
        self.assertFalse(link.is_symlink(), 'Exercise a junction rather than the symbolic-link branch')
        self.assertIsNone(self.store.get('test-junction'))
        self.assertEqual(self.store.list_recent(), [])
        self.assertEqual(self.store.reap_orphaned({'complete'},'fixture restart'),0)
        with self.assertRaises(ValueError): self.store.save({'id':'test-junction','status':'complete'})
        self.assertEqual(target.read_text(),original)

    def test_recent_history_reads_only_selected_newest_valid_bodies(self):
        for number in range(30):
            rid = f"recent-{number:03d}"
            self.store.save(dict(id=rid, status="complete"))
            os.utime(self.directory / rid / "state.json", (number + 1, number + 1))
        with patch.object(self.store, "_read_record", wraps=self.store._read_record) as read:
            rows = self.store.list_recent(limit=2)
        self.assertEqual([r["id"] for r in rows], ["recent-029", "recent-028"])
        self.assertEqual(read.call_count, 2)
        for invalid in (True, 0, 501):
            with self.assertRaises(ValueError):
                self.store.list_recent(limit=invalid)

    def test_recent_history_isolates_latest_cached_snapshot_after_publication(self):
        self.store.put(self.run)
        self.store.save(self.run)
        self.run["status"] = "failed"
        rows = self.store.list_recent()
        self.assertEqual(rows[0]["status"], "failed")
        rows[0]["status"] = "tampered"
        self.assertEqual(self.store.get(self.run["id"])["status"], "failed")

    def test_get_isolates_nested_data_in_both_directions(self):
        self.store.put(self.run)

        snapshot = self.store.get(self.run["id"])
        snapshot["steps"][0]["labels"].append("reader edit")
        snapshot["steps"].append({"labels": []})

        self.assertEqual(self.run["steps"], [{"labels": ["initial"]}])
        with self.store.lock:
            self.store.get_ref(self.run["id"])["steps"][0]["labels"].append("worker edit")
        self.assertEqual(snapshot["steps"][0]["labels"], ["initial", "reader edit"])
        self.assertEqual(
            self.store.get(self.run["id"])["steps"][0]["labels"],
            ["initial", "worker edit"],
        )

    def test_all_in_memory_returns_independent_nested_snapshots(self):
        self.store.put(self.run)

        snapshots = self.store.all_in_memory()
        snapshots[0]["steps"][0]["labels"].clear()
        snapshots.append({"id": "reader-only"})

        self.assertEqual(self.store.all_in_memory(), [self.run])
        self.assertEqual(self.run["steps"][0]["labels"], ["initial"])

    def test_disk_reads_do_not_share_nested_state(self):
        self.store.save(self.run)
        first = self.store.get(self.run["id"])
        first["steps"][0]["labels"].clear()

        self.assertEqual(self.store.get(self.run["id"]), self.run)
        self.assertIsNone(self.store.get("missing"))

    def test_disk_readers_reject_corrupt_shapes_and_mismatched_ids_without_rewriting(self):
        self.target.parent.mkdir()
        invalid = (b'[]', b'null', b'7', b'{}', b'\xff',
                   b'{"id":"another-run","status":"running"}',
                   b'{"id":"test-neutral","status":[]}')
        for raw in invalid:
            with self.subTest(record=raw):
                self.target.write_bytes(raw)
                self.assertIsNone(self.store.get(self.run["id"]))
                self.assertEqual(self.store.list_disk(), [])
                self.assertEqual(self.store.list_recent(), [])
                self.assertEqual(self.store.list_persisted()["total"], 0)
                self.assertEqual(self.target.read_bytes(), raw)

    def test_restart_recovers_healthy_runs_after_invalid_records_and_preserves_evidence(self):
        broken = {"a-array": b'[]', "b-invalid-utf8": b'\xff',
                  "c-mismatch": b'{"id":"other","status":"running"}',
                  "d-invalid-status": b'{"id":"d-invalid-status","status":[]}'}
        for run_id, raw in broken.items():
            directory = self.directory / run_id
            directory.mkdir()
            (directory / "state.json").write_bytes(raw)
        self.store.save({"id": "z-active", "status": "running"})
        self.store.save({"id": "z-complete", "status": "complete"})
        recovered = self.store.reap_orphaned({"complete"}, "Fixture restart")
        self.assertEqual(recovered, 1)
        self.assertEqual(self.store.get("z-active")["status"], "interrupted")
        self.assertEqual(self.store.get("z-active")["stop_reason"], "Fixture restart")
        self.assertEqual(self.store.get("z-complete")["status"], "complete")
        self.assertEqual(self.store.reap_orphaned({"complete"}, "Second restart"), 0)
        for run_id, raw in broken.items():
            self.assertEqual((self.directory / run_id / "state.json").read_bytes(), raw)
        self.assertFalse((self.directory / "other").exists())

    def test_untrusted_ids_cannot_read_or_write_outside_run_directory(self):
        outside = self.directory / "outside"
        outside.mkdir()
        (outside / "state.json").write_text('{"private":"fixture"}')
        store = RunStore(self.directory / "runs", prefix="test")
        for run_id in ("../outside", str(outside), "..", ".", "", "x/y", "x\\y", "x\x00y", None):
            with self.subTest(run_id=run_id):
                self.assertIsNone(store.get(run_id))
                with self.assertRaises(ValueError):
                    store.save({"id": run_id})
                with self.assertRaises(ValueError):
                    store.put({"id": run_id})
        self.assertEqual(json.loads((outside / "state.json").read_text()), {"private": "fixture"})

    def test_repeated_history_pages_read_only_requested_unchanged_records(self):
        for index in range(20):
            self.store.save({'id':f'test-{index:03d}','status':'complete','response':'fixture'*100})
        cold = self.store.list_persisted(limit=1)
        self.assertEqual(cold['total'],20)
        with patch.object(self.store,'_read_record',wraps=self.store._read_record) as read:
            warm = self.store.list_persisted(limit=1,offset=7)
        self.assertEqual(warm['runs'][0]['id'],'test-012')
        self.assertEqual(read.call_count,1)
        warm['runs'][0]['response'] = 'Reader edit'
        self.assertEqual(self.store.list_persisted(limit=1,offset=7)['runs'][0]['response'],'fixture'*100)

    def test_history_cache_revalidates_replacements_corruption_repairs_and_deletions(self):
        self.store.save({'id':'test-a','status':'complete'})
        self.store.save({'id':'test-b','status':'complete'})
        self.assertEqual(self.store.list_persisted(limit=1)['total'],2)
        path = self.directory/'test-a'/'state.json'
        previous = path.stat()
        # Preserve size and mtime deliberately; inode/ctime must still cause
        # validation after an external replacement outside RunStore.save().
        replacement = path.with_suffix('.replacement')
        replacement.write_bytes(b' ' * previous.st_size)
        os.utime(replacement,ns=(previous.st_atime_ns,previous.st_mtime_ns))
        os.replace(replacement,path)
        self.assertEqual(self.store.list_persisted(limit=1)['total'],1)
        path.write_text('{"id":"test-a","status":"complete"}')
        self.assertEqual(self.store.list_persisted(limit=1)['total'],2)
        path.unlink()
        self.assertEqual(self.store.list_persisted(limit=1)['total'],1)

    def test_save_safe_uses_mutable_worker_reference(self):
        self.store.put(self.run)
        with self.store.lock:
            reference = self.store.get_ref(self.run["id"])
            self.assertIs(reference, self.run)
            reference["steps"][0]["labels"].append("completed")
            self.store.save_safe(self.run["id"])

        self.assertEqual(json.loads(self.target.read_text()), self.run)
        self.assert_only_state_file()

    def test_save_preserves_legacy_string_conversion(self):
        self.run["output_path"] = Path("neutral-result.txt")
        self.store.save(self.run)

        self.assertEqual(json.loads(self.target.read_text())["output_path"], "neutral-result.txt")
        self.assert_only_state_file()

    def test_eviction_retains_pinned_completed_workers_until_unpinned(self):
        store = RunStore(self.directory, prefix="test", max_in_memory=1)
        pinned = {"id": "old-completed-worker", "status": "complete", "started_at": "1"}
        finished = {"id": "finished", "status": "complete", "started_at": "2"}
        running = {"id": "running", "status": "running", "started_at": "3"}
        for run in (pinned, finished, running):
            store.put(run)

        with store.lock:
            store.evict_completed(exclude_ids=iter([pinned["id"]]))
            self.assertIs(store.get_ref(pinned["id"]), pinned)
            self.assertIs(store.get_ref(running["id"]), running)
            self.assertIsNone(store.get_ref(finished["id"]))
            store.evict_completed()
            self.assertIsNone(store.get_ref(pinned["id"]))
            self.assertIs(store.get_ref(running["id"]), running)

    def test_concurrent_saves_publish_complete_records(self):
        workers = 8
        start = threading.Barrier(workers)
        replacements = []
        replacements_lock = threading.Lock()
        real_replace = os.replace

        def observe_replace(source, target):
            record = json.loads(Path(source).read_text())
            self.assertEqual(record["values"], [record["sequence"]] * 100)
            real_replace(source, target)
            with replacements_lock:
                replacements.append(record)

        def write_records(worker):
            start.wait(timeout=5)
            for index in range(5):
                sequence = worker * 5 + index
                self.store.save({
                    "id": self.run["id"], "sequence": sequence,
                    "values": [sequence] * 100,
                })

        with patch("run_store.os.replace", side_effect=observe_replace):
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(write_records, worker) for worker in range(workers)]
                for future in futures:
                    future.result(timeout=10)

        self.assertEqual(len(replacements), workers * 5)
        self.assertEqual(json.loads(self.target.read_text()), replacements[-1])
        self.assert_only_state_file()

    def test_failed_records_are_evicted_after_persistence(self):
        store = RunStore(self.directory, prefix="test", max_in_memory=1)
        failed = {"id": "failed", "status": "error", "started_at": "1"}
        active = {"id": "active", "status": "hunting", "started_at": "2"}
        for run in (failed, active):
            store.put(run)
            store.save(run)
        with store.lock:
            store.evict_completed()
            self.assertIsNone(store.get_ref(failed["id"]))
            self.assertIs(store.get_ref(active["id"]), active)
        self.assertEqual(store.get(failed["id"]), failed)

    def test_save_respects_worker_lock(self):
        started = threading.Event()
        published = threading.Event()

        def save():
            started.set()
            self.store.save(self.run)
            published.set()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with self.store.lock:
                future = pool.submit(save)
                self.assertTrue(started.wait(timeout=5))
                self.assertFalse(published.wait(timeout=0.05))
                self.run["status"] = "complete"
            future.result(timeout=5)

        self.assertEqual(json.loads(self.target.read_text())["status"], "complete")

    def test_transient_windows_replace_conflict_retries_without_losing_snapshot(self):
        conflict = PermissionError('Windows sharing conflict')
        conflict.winerror = 32
        original = os.replace
        calls = []
        def replace(source, target):
            calls.append(source)
            if len(calls) == 1:
                raise conflict
            return original(source, target)
        with patch('run_store.os.replace', side_effect=replace), patch('run_store.time.sleep'):
            self.store.save(self.run)
        self.assertEqual(len(calls), 2)
        self.assertEqual(json.loads(self.target.read_text()), self.run)
        self.assertFalse(list(self.target.parent.glob('.state.*.tmp')))

    def test_persistent_replace_conflict_raises_and_preserves_previous_snapshot(self):
        self.store.save(self.run)
        previous = self.target.read_bytes()
        conflict = PermissionError('Windows sharing conflict')
        conflict.winerror = 32
        changed = dict(self.run, status='different')
        with patch('run_store.os.replace', side_effect=conflict) as replace, \
                patch('run_store.time.sleep'):
            with self.assertRaises(PermissionError):
                self.store.save(changed)
        self.assertLessEqual(replace.call_count, 5)
        self.assertEqual(self.target.read_bytes(), previous)
        self.assertFalse(list(self.target.parent.glob('.state.*.tmp')))

    def test_store_instances_use_distinct_temporary_files(self):
        other = RunStore(self.directory, prefix="test")
        ready_to_publish = threading.Barrier(2)
        real_replace = os.replace
        temporary_paths = []
        paths_lock = threading.Lock()
        records = [{"id": self.run["id"], "writer": writer} for writer in (1, 2)]

        def overlap_replace(source, target):
            with paths_lock:
                first_attempt = Path(source) not in temporary_paths
                if first_attempt:
                    temporary_paths.append(Path(source))
            if first_attempt:
                ready_to_publish.wait(timeout=5)
            real_replace(source, target)

        with patch("run_store.os.replace", side_effect=overlap_replace):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(store.save, record)
                           for store, record in zip((self.store, other), records)]
                for future in futures:
                    future.result(timeout=10)

        self.assertEqual(len(set(temporary_paths)), 2)
        self.assertIn(json.loads(self.target.read_text()), records)
        self.assert_only_state_file()

    def test_serialization_failure_keeps_previous_record_and_removes_partial_file(self):
        self.store.put(self.run)
        self.store.save(self.run)
        original_bytes = self.target.read_bytes()
        invalid = {"id": self.run["id"], "status": "replacement"}
        invalid["circular"] = invalid

        with self.assertRaises(ValueError):
            self.store.save(invalid)

        self.assertEqual(self.target.read_bytes(), original_bytes)
        self.assertEqual(self.store.get(self.run["id"]), self.run)
        self.assert_only_state_file()

    def test_write_sync_and_replace_failures_keep_previous_record_and_clean_up(self):
        self.store.put(self.run)
        self.store.save(self.run)
        original_bytes = self.target.read_bytes()
        replacement = {"id": self.run["id"], "status": "complete"}

        def partial_write(run, output, **kwargs):
            output.write('{"partial":')
            raise OSError("simulated full disk")

        failures = (
            ("run_store.json.dump", partial_write),
            ("run_store.os.fsync", OSError("simulated sync failure")),
            ("run_store.os.replace", OSError("simulated replace failure")),
        )
        for name, failure in failures:
            with self.subTest(operation=name):
                with patch(name, side_effect=failure):
                    with self.assertRaises(OSError):
                        self.store.save(replacement)
                self.assertEqual(self.target.read_bytes(), original_bytes)
                self.assertEqual(self.store.get(self.run["id"]), self.run)
                self.assert_only_state_file()

        self.store.save(replacement)
        self.assertEqual(json.loads(self.target.read_text()), replacement)
        self.assert_only_state_file()


if __name__ == "__main__":
    unittest.main()
