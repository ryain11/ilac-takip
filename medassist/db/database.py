"""SQLite connection management and schema initialization."""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import threading
from typing import Iterator

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
SCHEMA_VERSION = 1
SCHEMA_NAME = "initial_schema"


def utc_now_iso() -> str:
    """Return the current UTC time as an ISO-8601 string with milliseconds."""
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


_SYNCHRONOUS_MODES = {"OFF", "NORMAL", "FULL", "EXTRA"}


class Database:
    """Small wrapper around SQLite that enables foreign keys and transactions."""

    def __init__(self, path: str | Path, *, synchronous: str = "FULL") -> None:
        mode = str(synchronous).upper()
        if mode not in _SYNCHRONOUS_MODES:
            raise ValueError(f"Unsupported synchronous mode: {synchronous}")
        self.path = Path(path)
        self.synchronous = mode
        self._memory_conn: sqlite3.Connection | None = None
        self._memory_lock = threading.RLock()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        in_memory = str(self.path) == ":memory:"
        # An in-memory database only exists while its one connection is open.
        with self._memory_lock if in_memory else nullcontext():
            if in_memory:
                if self._memory_conn is None:
                    self._memory_conn = sqlite3.connect(
                        ":memory:", check_same_thread=False
                    )
                conn = self._memory_conn
            else:
                conn = sqlite3.connect(str(self.path))
            try:
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA foreign_keys = ON")
                conn.execute(f"PRAGMA synchronous = {self.synchronous}")
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                if not in_memory:
                    conn.close()

    def initialize(self) -> None:
        """Create the schema and record the migration (idempotent)."""
        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(schema)
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, name, applied_at) "
                "VALUES (?, ?, ?)",
                (SCHEMA_VERSION, SCHEMA_NAME, utc_now_iso()),
            )

    def is_initialized(self) -> bool:
        # Connecting would create an empty file, or fail if the folder is missing.
        if str(self.path) != ":memory:" and not self.path.is_file():
            return False
        with self.connect() as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name='schema_migrations'"
            ).fetchone()
            return row is not None

    def schema_version(self) -> int | None:
        with self.connect() as conn:
            try:
                row = conn.execute(
                    "SELECT MAX(version) AS version FROM schema_migrations"
                ).fetchone()
            except sqlite3.OperationalError:
                return None
            return int(row["version"]) if row and row["version"] is not None else None
