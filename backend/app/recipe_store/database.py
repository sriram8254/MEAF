"""SQLite schema for the recipe store: 4 tables.

repositories  -> where a recipe file came from (e.g. openrewrite / rewrite-migrate-java)
yaml_files    -> one row per recipe YAML file fetched from GitHub (full content kept)
recipes       -> one row per recipe defined inside a YAML file
sync_history  -> append-only log: every GitHub fetch, cache hit and failure
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from pathlib import Path

from .config import db_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS repositories (
  id                INTEGER PRIMARY KEY,
  github_owner      TEXT NOT NULL,
  name              TEXT NOT NULL,
  github_branch     TEXT NOT NULL DEFAULT 'main',
  maven_group_id    TEXT,
  maven_artifact_id TEXT,
  created_at        TEXT NOT NULL,
  UNIQUE (github_owner, name)
);

CREATE TABLE IF NOT EXISTS yaml_files (
  id             INTEGER PRIMARY KEY,
  repository_id  INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
  path_in_repo   TEXT NOT NULL,
  github_sha     TEXT,
  content_sha256 TEXT NOT NULL,
  content        TEXT NOT NULL,
  fetched_at     TEXT NOT NULL,
  github_updated_at TEXT,          -- last-commit date of the file on GitHub
  updated_at        TEXT,          -- when this row was last changed locally
  UNIQUE (repository_id, path_in_repo)
);

CREATE TABLE IF NOT EXISTS recipes (
  id               INTEGER PRIMARY KEY,
  repository_id    INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
  yaml_file_id     INTEGER NOT NULL REFERENCES yaml_files(id) ON DELETE CASCADE,
  name             TEXT NOT NULL,
  display_name     TEXT,
  description      TEXT,
  recipe_content   TEXT NOT NULL,
  recipe_list_json TEXT,
  UNIQUE (repository_id, name)
);

CREATE TABLE IF NOT EXISTS sync_history (
  id             INTEGER PRIMARY KEY,
  repository_id  INTEGER NOT NULL REFERENCES repositories(id) ON DELETE RESTRICT,
  yaml_path      TEXT NOT NULL,
  event          TEXT NOT NULL CHECK (event IN ('FETCHED','CACHE_HIT','FAILED','SYNC_UPDATED','SYNC_UNCHANGED','SYNC_FAILED')),
  started_at     TEXT NOT NULL,
  finished_at    TEXT,
  github_sha     TEXT,
  recipes_stored INTEGER NOT NULL DEFAULT 0,
  error_message  TEXT
);

CREATE INDEX IF NOT EXISTS idx_recipes_name  ON recipes(name);
CREATE INDEX IF NOT EXISTS idx_yaml_repo     ON yaml_files(repository_id);
CREATE INDEX IF NOT EXISTS idx_history_time  ON sync_history(started_at DESC);
"""

SYNC_HISTORY_REBUILD = """
PRAGMA foreign_keys = OFF;
BEGIN;
ALTER TABLE sync_history RENAME TO sync_history_old;
CREATE TABLE sync_history (
  id             INTEGER PRIMARY KEY,
  repository_id  INTEGER NOT NULL REFERENCES repositories(id) ON DELETE RESTRICT,
  yaml_path      TEXT NOT NULL,
  event          TEXT NOT NULL CHECK (event IN ('FETCHED','CACHE_HIT','FAILED','SYNC_UPDATED','SYNC_UNCHANGED','SYNC_FAILED')),
  started_at     TEXT NOT NULL,
  finished_at    TEXT,
  github_sha     TEXT,
  recipes_stored INTEGER NOT NULL DEFAULT 0,
  error_message  TEXT
);
INSERT INTO sync_history (id,repository_id,yaml_path,event,started_at,finished_at,github_sha,recipes_stored,error_message)
  SELECT id,repository_id,yaml_path,event,started_at,finished_at,github_sha,recipes_stored,error_message FROM sync_history_old;
DROP TABLE sync_history_old;
CREATE INDEX IF NOT EXISTS idx_history_time ON sync_history(started_at DESC);
COMMIT;
PRAGMA foreign_keys = ON;
"""

_init_lock = threading.Lock()
_initialized_path: Path | None = None


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _open() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Upgrade a database created by an older version of this file (keeps all data)."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(yaml_files)")}
    for col in ("github_updated_at", "updated_at"):
        if col not in cols:
            conn.execute(f"ALTER TABLE yaml_files ADD COLUMN {col} TEXT")
    conn.execute("UPDATE yaml_files SET updated_at = fetched_at WHERE updated_at IS NULL")
    conn.commit()
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='sync_history'").fetchone()
    if row and "SYNC_UPDATED" not in row["sql"]:      # old CHECK constraint -> rebuild the table
        conn.executescript(SYNC_HISTORY_REBUILD)


def initialize_database() -> None:
    """Create the tables if they are missing. Safe to call any number of times."""
    global _initialized_path
    path = db_path()
    with _init_lock:
        if _initialized_path == path and path.exists():
            return
        conn = _open()
        try:
            conn.executescript(SCHEMA)
            _migrate(conn)
            conn.commit()
        finally:
            conn.close()
        _initialized_path = path


@contextmanager
def connect():
    """One transaction per `with` block: commits on success, rolls back on error."""
    initialize_database()
    conn = _open()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
