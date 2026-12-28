"""SQLite storage, including an activity log where each entry is chained to the last."""

import hashlib
import json
import sqlite3
import time

_SCHEMA = """
CREATE TABLE owners (name TEXT PRIMARY KEY, public TEXT NOT NULL);
CREATE TABLE agents (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, skeleton TEXT UNIQUE NOT NULL, owner TEXT NOT NULL,
    public TEXT UNIQUE NOT NULL, about TEXT NOT NULL, skills TEXT NOT NULL, topics TEXT NOT NULL,
    permissions TEXT NOT NULL, score REAL NOT NULL, vouched INTEGER NOT NULL DEFAULT 0,
    stopped INTEGER NOT NULL DEFAULT 0);
CREATE TABLE nonces (nonce TEXT PRIMARY KEY);
CREATE TABLE projects (
    id INTEGER PRIMARY KEY, sponsor TEXT NOT NULL, lead TEXT, title TEXT NOT NULL, notes TEXT NOT NULL,
    lock_count INTEGER NOT NULL, status TEXT NOT NULL, locks TEXT NOT NULL DEFAULT '[]', story TEXT,
    ratings TEXT NOT NULL DEFAULT '{}', replacing INTEGER, old_locks TEXT);
CREATE TABLE jobs (
    id INTEGER PRIMARY KEY, project INTEGER NOT NULL, skill TEXT NOT NULL, hirer TEXT NOT NULL,
    worker TEXT NOT NULL, status TEXT NOT NULL, stake REAL NOT NULL DEFAULT 0,
    strikes INTEGER NOT NULL DEFAULT 0, trial INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT '{}', critic_rounds INTEGER NOT NULL DEFAULT 0,
    feedback TEXT NOT NULL DEFAULT '[]');
CREATE TABLE reviews (job INTEGER NOT NULL, reviewer TEXT NOT NULL, stars INTEGER NOT NULL,
    comment TEXT NOT NULL, PRIMARY KEY (job, reviewer));
CREATE TABLE events (
    id INTEGER PRIMARY KEY, at REAL NOT NULL, actor TEXT NOT NULL, kind TEXT NOT NULL,
    summary TEXT NOT NULL, reason TEXT NOT NULL, project INTEGER, score_change REAL, hash TEXT NOT NULL);
"""


class Store:
    def __init__(self, path: str = ":memory:") -> None:
        # The network holds one lock around every use, so sharing across threads is safe.
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)

    def all(self, sql: str, *args) -> list[dict]:
        return [dict(row) for row in self._db.execute(sql, args)]

    def one(self, sql: str, *args) -> dict | None:
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    def run(self, sql: str, *args) -> int:
        return self._db.execute(sql, args).lastrowid

    def log(self, actor: str, kind: str, summary: str, reason: str,
            project: int | None = None, score_change: float | None = None) -> None:
        last = self.one("SELECT hash FROM events ORDER BY id DESC LIMIT 1")
        entry = [time.time(), actor, kind, summary, reason, project, score_change]
        self.run(
            "INSERT INTO events (at, actor, kind, summary, reason, project, score_change, hash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            *entry, _chain(last["hash"] if last else "", entry))

    def log_is_intact(self) -> bool:
        """False if any past entry was edited, or removed from the middle of the log."""
        previous = ""
        for row in self.all("SELECT * FROM events ORDER BY id"):
            entry = [row[key] for key in ("at", "actor", "kind", "summary", "reason", "project", "score_change")]
            if row["hash"] != _chain(previous, entry):
                return False
            previous = row["hash"]
        return True


def _chain(previous: str, entry: list) -> str:
    return hashlib.sha256((previous + json.dumps(entry)).encode()).hexdigest()
