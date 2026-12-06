import json
import os
import sqlite3
from pathlib import Path

from stepik_solver.domain.inventory import VERSION
from stepik_solver.shared.clock import stamp


class Checkpoint:
    def __init__(self, path, account, parameters, restart=False):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path.parent.chmod(0o700)
        if self.path.is_symlink():
            raise ValueError("audit_checkpoint_symlink_forbidden")
        # Ensure SQLite creates WAL/SHM with the same private permissions.
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        self.path.chmod(0o600)
        self.db = sqlite3.connect(self.path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS pages (page INTEGER PRIMARY KEY, signature TEXT NOT NULL, has_next INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY, attempt INTEGER NOT NULL, step INTEGER NOT NULL, status TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS history_step ON history(step);
            CREATE TABLE IF NOT EXISTS ever_correct (step INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS sections (key TEXT PRIMARY KEY, course INTEGER NOT NULL, section INTEGER NOT NULL,
                manifest TEXT NOT NULL, items TEXT NOT NULL, exclusions TEXT NOT NULL, checked_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS courses (id INTEGER PRIMARY KEY, manifest TEXT NOT NULL, completed_at TEXT NOT NULL);
        """)
        binding = {"version": VERSION, "account": account, "parameters": parameters}
        old = self.get("binding")
        # Daily quota does not affect any read/eligibility decision. Migrate a
        # quota-only edit while retaining verified pages; all audit-policy,
        # scope, account and read-limit changes still fail closed.
        if old is not None and old != binding and not restart:
            comparable_old = dict(old, parameters={k: v for k, v in old.get("parameters", {}).items() if k != "target"})
            comparable_new = dict(binding, parameters={k: v for k, v in parameters.items() if k != "target"})
            if comparable_old == comparable_new:
                with self.db:
                    self.put("quota_binding_migrations", self.get("quota_binding_migrations", 0) + 1)
                old = binding
        if old is not None and old != binding and not restart:
            self.db.close()
            raise ValueError("audit_checkpoint_account_or_parameters_mismatch")
        if restart:
            if old and old.get("account") != account:
                self.db.close()
                raise ValueError("audit_checkpoint_belongs_to_another_account")
            with self.db:
                for table in ("pages", "history", "sections", "courses", "meta"):
                    self.db.execute("DELETE FROM " + table)
        with self.db:
            self.put("binding", binding)
            if self.get("created_at") is None:
                self.put("created_at", stamp())

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, json.dumps(value)))

    def invalidate_history(self):
        with self.db:
            self.db.execute("DELETE FROM pages")
            self.db.execute("DELETE FROM history")
            self.db.execute("DELETE FROM sections")
            self.db.execute("DELETE FROM courses")
            self.put("history_complete", False)
            self.put("history_invalidations", self.get("history_invalidations", 0) + 1)

    def close(self):
        self.db.close()
