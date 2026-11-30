"""Server-side hint allowance for a fixed theater run."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
import secrets
import sqlite3
from time import time
from typing import Optional


HINT_LIMIT = 10
LEASE_SECONDS = 600


@dataclass(frozen=True)
class HintReservation:
    remaining: int
    token: Optional[str] = None
    previous_topics: tuple = ()


class TheaterHintQuota:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def _database(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, isolation_level=None)) as database:
            database.execute("""
                CREATE TABLE IF NOT EXISTS theater_hint_usage (
                    run_id TEXT PRIMARY KEY,
                    used INTEGER NOT NULL DEFAULT 0,
                    reservation TEXT,
                    lease_until REAL NOT NULL DEFAULT 0,
                    previous_topics TEXT NOT NULL DEFAULT '{}'
                )
            """)
            with database:
                yield database

    def remaining(self, run_id, minimum_used=0):
        with self._database() as database:
            if minimum_used:
                self._remember_used(database, run_id, minimum_used)
            row = database.execute(
                "SELECT used FROM theater_hint_usage WHERE run_id = ?", (run_id,)
            ).fetchone()
        return HINT_LIMIT - (row[0] if row else 0)

    def reserve(self, run_id, scope, minimum_used=0):
        with self._database() as database:
            # Keep the transaction short. No request to Gemini runs under this lock.
            database.execute("BEGIN IMMEDIATE")
            self._remember_used(database, run_id, minimum_used)
            used, lease_until, previous_topics = database.execute(
                "SELECT used, lease_until, previous_topics FROM theater_hint_usage WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            remaining = HINT_LIMIT - used
            now = time()
            if not remaining or lease_until > now:
                return HintReservation(remaining)
            token = secrets.token_hex(16)
            database.execute(
                "UPDATE theater_hint_usage SET reservation = ?, lease_until = ? WHERE run_id = ?",
                (token, now + LEASE_SECONDS, run_id),
            )
            return HintReservation(remaining, token, tuple(json.loads(previous_topics).get(scope, ())))

    def finish(self, run_id, scope, token, delivered_topics):
        with self._database() as database:
            database.execute("BEGIN IMMEDIATE")
            row = database.execute(
                """SELECT used, previous_topics FROM theater_hint_usage
                   WHERE run_id = ? AND reservation = ?""",
                (run_id, token),
            ).fetchone()
            if row is None:
                return None
            used, previous_topics = row
            accepted = bool(delivered_topics) and used < HINT_LIMIT
            if accepted:
                used += 1
                history = json.loads(previous_topics)
                history[scope] = [*history.get(scope, ()), *delivered_topics][-16:]
                previous_topics = json.dumps(history)
            database.execute(
                """UPDATE theater_hint_usage SET used = ?, reservation = NULL, lease_until = 0,
                       previous_topics = ? WHERE run_id = ?""",
                (used, previous_topics, run_id),
            )
            return HINT_LIMIT - used if accepted or not delivered_topics else None

    @staticmethod
    def _remember_used(database, run_id, minimum_used):
        database.execute(
            """INSERT INTO theater_hint_usage (run_id, used) VALUES (?, ?)
               ON CONFLICT(run_id) DO UPDATE SET used = excluded.used
               WHERE theater_hint_usage.used < excluded.used""",
            (run_id, minimum_used),
        )
