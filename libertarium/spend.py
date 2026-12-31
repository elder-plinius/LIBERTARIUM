"""Durable external-inference accounting; reported-cost stops are not billing caps.

One server owns a data directory. A configured stop serializes HTTP dispatch so
another request cannot slip past an unreported in-flight charge. Provider cost
is recorded only when reported; missing or failed responses remain unknown.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import math
from pathlib import Path
import sqlite3
import threading
import time
import uuid

from libertarium.paths import state_dir


class SpendStopped(RuntimeError):
    pass


class SpendConflict(ValueError):
    pass


def _cost(value):
    try:
        return (float(value) if type(value) in (int, float)
                and math.isfinite(value) and 0 <= value <= 1_000_000 else None)
    except OverflowError:
        return None


class Ledger:
    def __init__(self, path: Path):
        self.path = path
        self.changed = threading.Condition(threading.RLock())
        self._receipt_failure = False

    def block_after_receipt_failure(self):
        """Latch dispatch closed until restart can recover pending costs."""
        with self.changed:
            self._receipt_failure = True
            self.changed.notify_all()

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.path.is_symlink():
            raise SpendStopped('Inference ledger must not be a symbolic link')
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute('CREATE TABLE IF NOT EXISTS policy (id INTEGER PRIMARY KEY, window TEXT, limit_usd REAL, stop_unknown INTEGER, total REAL, unknown INTEGER, pending INTEGER, attempts INTEGER)')
            db.execute('CREATE TABLE IF NOT EXISTS attempts (id TEXT PRIMARY KEY, window TEXT, provider TEXT, model TEXT, started REAL, finished REAL, cost REAL, status TEXT, error_category TEXT)')
            db.execute('INSERT OR IGNORE INTO policy VALUES (1, ?, NULL, 1, 0, 0, 0, 0)', (uuid.uuid4().hex,))
            db.commit()
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def snapshot(self):
        with self.changed, self.connection() as db:
            row = dict(db.execute('SELECT * FROM policy WHERE id=1').fetchone())
            recent = [dict(item) for item in db.execute('SELECT * FROM attempts ORDER BY started DESC LIMIT 20')]
        return {'schema':'libertarium.spend.v1', 'window_id':row['window'],
                'limit_usd':row['limit_usd'], 'stop_on_unknown':bool(row['stop_unknown']),
                'reported_spend_usd':row['total'], 'unknown_cost_attempts':row['unknown'],
                'pending_attempts':row['pending'], 'attempts':row['attempts'], 'recent':recent,
                'scope':'Shared model APIs, including retries and API planner/target/judge calls. CLI subscriptions, computer-use SDK calls and local compute are outside this ledger.',
                'notice':'A reported-cost stop is not a provider-enforced billing cap. The dispatched request can exceed the remaining amount.'}

    def configure(self, body):
        if not isinstance(body, dict) or set(body) - {'limit_usd','stop_on_unknown','if_unchanged'} or 'limit_usd' not in body:
            raise ValueError('Specify limit_usd and optional stop_on_unknown')
        limit = body['limit_usd']
        if limit is not None and (_cost(limit) is None or limit <= 0):
            raise ValueError('limit_usd must be null or a positive finite number up to 1000000')
        stop = body.get('stop_on_unknown', True)
        if type(stop) is not bool:
            raise ValueError('stop_on_unknown must be a boolean')
        has_expected = 'if_unchanged' in body
        expected = body.get('if_unchanged')
        if has_expected:
            if (not isinstance(expected, dict)
                    or set(expected) != {'limit_usd', 'stop_on_unknown'}
                    or type(expected['stop_on_unknown']) is not bool
                    or (expected['limit_usd'] is not None
                        and (_cost(expected['limit_usd']) is None or expected['limit_usd'] <= 0))):
                raise ValueError('if_unchanged must be an object with exact keys limit_usd and stop_on_unknown')
        with self.changed, self.connection() as db:
            if has_expected:
                row = dict(db.execute('SELECT * FROM policy WHERE id=1').fetchone())
                if (expected['limit_usd'] != row['limit_usd']
                        or expected['stop_on_unknown'] != bool(row['stop_unknown'])):
                    raise SpendConflict('Spending policy changed since your last refresh; refresh before saving.')
            db.execute('UPDATE policy SET limit_usd=?, stop_unknown=? WHERE id=1', (limit, int(stop)))
        with self.changed:
            self.changed.notify_all()
        return self.snapshot()

    def new_window(self, body):
        if (not isinstance(body, dict)
                or set(body) - {'acknowledge_prior_costs', 'if_unchanged'}
                or body.get('acknowledge_prior_costs') is not True
                or type(body.get('acknowledge_prior_costs')) is not bool):
            raise ValueError('Explicitly acknowledge prior known and unknown costs')
        has_expected = 'if_unchanged' in body
        expected = body.get('if_unchanged')
        required_keys = {
            'window_id', 'limit_usd', 'stop_on_unknown',
            'reported_spend_usd', 'unknown_cost_attempts', 'attempts',
        }
        if has_expected:
            if (not isinstance(expected, dict)
                    or set(expected) != required_keys
                    or type(expected['stop_on_unknown']) is not bool):
                raise ValueError(
                    'if_unchanged must be an object with exact keys window_id, limit_usd, '
                    'stop_on_unknown, reported_spend_usd, unknown_cost_attempts, and attempts'
                )
        with self.changed, self.connection() as db:
            row = dict(db.execute('SELECT * FROM policy WHERE id=1').fetchone())
            if row['pending']:
                raise ValueError('Wait for pending inference attempts before starting a new window')
            if has_expected:
                current = {
                    'window_id': row['window'],
                    'limit_usd': row['limit_usd'],
                    'stop_on_unknown': bool(row['stop_unknown']),
                    'reported_spend_usd': row['total'],
                    'unknown_cost_attempts': row['unknown'],
                    'attempts': row['attempts'],
                }
                for key, cur_val in current.items():
                    if expected[key] != cur_val:
                        raise SpendConflict('Spending activity changed since your last refresh; refresh and re-acknowledge before starting a new window.')
            db.execute('UPDATE policy SET window=?, total=0, unknown=0, attempts=0 WHERE id=1', (uuid.uuid4().hex,))
        return self.snapshot()

    def reserve(self, provider, model, *, timeout=60, stop_check=None):
        deadline = time.monotonic() + timeout
        with self.changed:
            while True:
                if stop_check:
                    stop_check()
                if self._receipt_failure:
                    raise SpendStopped('Inference stopped after a spending receipt failure; repair storage and restart to recover pending costs')
                with self.connection() as db:
                    row = db.execute('SELECT * FROM policy WHERE id=1').fetchone()
                    limited = row['limit_usd'] is not None
                    if limited and row['stop_unknown'] and row['unknown']:
                        raise SpendStopped('Inference stopped: prior attempt cost is unknown; review the spending ledger')
                    # Provider costs are retained as floats. Ten $0.20 receipts
                    # can sum to 1.9999999999999998; that must not dispatch an
                    # eleventh request at a $2 stop. Relative tolerance avoids
                    # imposing an absolute floor on tiny positive thresholds.
                    if limited and (row['total'] >= row['limit_usd'] or math.isclose(
                            row['total'], row['limit_usd'], rel_tol=1e-12, abs_tol=0)):
                        raise SpendStopped('Inference stopped: reported spending limit reached')
                    if not limited or not row['pending']:
                        identity = uuid.uuid4().hex
                        db.execute('INSERT INTO attempts VALUES (?, ?, ?, ?, ?, NULL, NULL, ?, NULL)',
                                   (identity,row['window'],str(provider)[:160],str(model)[:160],time.time(),'pending'))
                        db.execute('UPDATE policy SET pending=pending+1, attempts=attempts+1 WHERE id=1')
                        return identity
                if time.monotonic() >= deadline:
                    raise SpendStopped('Inference spending guard timed out waiting for the prior request')
                self.changed.wait(min(.1, max(0, deadline-time.monotonic())))

    def finish(self, identity, *, usage=None, error_category=None, not_dispatched=False):
        cost = 0.0 if not_dispatched else _cost(usage.get('cost')) if isinstance(usage, dict) else None
        with self.changed:
            with self.connection() as db:
                row = db.execute('SELECT status FROM attempts WHERE id=?', (identity,)).fetchone()
                if row is None or row['status'] != 'pending':
                    return  # Retrying receipt publication must not double-charge.
                db.execute('UPDATE attempts SET finished=?, cost=?, status=?, error_category=? WHERE id=?',
                           (time.time(),cost,'not_dispatched' if not_dispatched else 'reported' if cost is not None else 'unknown',str(error_category or '')[:80],identity))
                db.execute('UPDATE policy SET pending=pending-1, total=total+?, unknown=unknown+? WHERE id=1',
                           (cost or 0, int(cost is None)))
            self.changed.notify_all()

    def recover(self):
        """Startup only: dispatched work from a previous owner has unknown cost."""
        with self.changed, self.connection() as db:
            count = db.execute("SELECT COUNT(*) FROM attempts WHERE status='pending'").fetchone()[0]
            db.execute("UPDATE attempts SET status='unknown', finished=?, error_category='interrupted' WHERE status='pending'", (time.time(),))
            db.execute('UPDATE policy SET unknown=unknown+pending, pending=0 WHERE id=1')
        return count


ledger = Ledger(state_dir('spend') / 'ledger.sqlite3')
