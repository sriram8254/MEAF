"""Scheduled GitHub -> SQLite sync (metadata first, download only when something changed).

Every SYNC_INTERVAL_HOURS (config.py, default 48 h) for every YAML file stored in SQLite:

    1. ask GitHub for the file's blob sha (one call per folder) and last-commit date  -> NO download
    2. compare with the stored github_sha / github_updated_at
    3. identical  -> SYNC_UNCHANGED, nothing downloaded
       different  -> download the file, replace the yaml_files row + its recipes, SYNC_UPDATED
    4. any error  -> old copy is kept, SYNC_FAILED

The timer: next run = (newest SYNC_* row in sync_history) + SYNC_INTERVAL_HOURS.
"""
from __future__ import annotations

import hashlib
import json
import logging
import posixpath
import threading
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import yaml

from . import config
from .database import connect, now_utc
from .github_fetch import fetch_file, fetch_folder_shas, fetch_last_commit_date, git_blob_sha
from .repository import _fetch_lock, _recipe_docs

log = logging.getLogger("meaf.recipe_sync")

_run_lock = threading.Lock()          # only one sync at a time (scheduled or manual)
_stop = threading.Event()
_thread: threading.Thread | None = None

# --------------------------------------------------------------------------- last-run time
_SYNC_EVENTS = ("SYNC_UPDATED", "SYNC_UNCHANGED", "SYNC_FAILED")
_last_run: datetime | None = None     # in-memory marker for this process (covers "no rows yet" / empty store)


def _parse(ts: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(ts) if ts else None
    except ValueError:
        return None


def _last_run_at() -> datetime | None:
    """Latest of: newest SYNC_* row in sync_history, and this process's in-memory marker."""
    with connect() as conn:
        row = conn.execute("SELECT MAX(started_at) AS t FROM sync_history WHERE event IN (?,?,?)", _SYNC_EVENTS).fetchone()
    db_time = _parse(row["t"]) if row and row["t"] else None
    times = [t for t in (db_time, _last_run) if t]
    return max(times) if times else None


def _log(repository_id: int, path: str, event: str, started: str, sha: str | None = None,
         stored: int = 0, error: str | None = None) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO sync_history(repository_id,yaml_path,event,started_at,finished_at,github_sha,recipes_stored,error_message) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (repository_id, path, event, started, now_utc(), sha, stored, error[:2000] if error else None))


# --------------------------------------------------------------------------- one file
def _sync_one(row, remote_sha: str | None) -> str:
    """Compare one stored YAML file with GitHub. Returns 'updated' | 'unchanged' | 'failed'."""
    started = now_utc()
    repo_id, path = row["repository_id"], row["path_in_repo"]
    owner, repo, branch = row["github_owner"], row["repo_name"], row["github_branch"]
    try:
        if remote_sha is None:
            raise RuntimeError("file not found in GitHub folder listing (deleted or moved?)")

        # ---- step 1+2: metadata only, nothing is downloaded here
        remote_date = fetch_last_commit_date(owner, repo, branch, path) if config.SYNC_CHECK_COMMIT_DATE else None
        stored_sha = row["github_sha"] or git_blob_sha(row["content"])   # NULL sha (raw fallback) -> compute it
        sha_differs = remote_sha != stored_sha
        date_differs = (remote_date is not None and row["github_updated_at"] is not None
                        and remote_date != row["github_updated_at"])

        # ---- step 3: nothing changed -> no download
        # (to let the sha alone decide, use:  changed = sha_differs)
        changed = sha_differs or date_differs
        if not changed:
            if (not row["github_sha"]) or (remote_date and not row["github_updated_at"]):
                with connect() as conn:                                  # back-fill missing metadata
                    conn.execute("UPDATE yaml_files SET github_sha=?, github_updated_at=COALESCE(github_updated_at,?) WHERE id=?",
                                 (remote_sha, remote_date, row["id"]))
            _log(repo_id, path, "SYNC_UNCHANGED", started, remote_sha)
            return "unchanged"

        # ---- step 4: changed -> download now
        fetched = fetch_file(owner, repo, branch, path)
        text = fetched["content"]
        docs = _recipe_docs(text)          # raises if the new version has no recipe -> old copy is kept
        new_sha = fetched["sha"] or remote_sha
        now = now_utc()
        with _fetch_lock, connect() as conn:   # one transaction: file + recipes + history
            conn.execute(
                "UPDATE yaml_files SET github_sha=?, content_sha256=?, content=?, fetched_at=?, github_updated_at=?, updated_at=? WHERE id=?",
                (new_sha, hashlib.sha256(text.encode("utf-8")).hexdigest(), text, now,
                 remote_date or row["github_updated_at"], now, row["id"]))
            conn.execute("DELETE FROM recipes WHERE yaml_file_id=?", (row["id"],))
            for doc in docs:
                conn.execute(
                    "INSERT OR REPLACE INTO recipes(repository_id,yaml_file_id,name,display_name,description,recipe_content,recipe_list_json) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (repo_id, row["id"], doc["name"], doc.get("displayName"), doc.get("description"),
                     yaml.safe_dump(doc, sort_keys=False, allow_unicode=True),
                     json.dumps(doc.get("recipeList") or [], ensure_ascii=False)))
            conn.execute(
                "INSERT INTO sync_history(repository_id,yaml_path,event,started_at,finished_at,github_sha,recipes_stored) "
                "VALUES(?,?,?,?,?,?,?)", (repo_id, path, "SYNC_UPDATED", started, now, new_sha, len(docs)))
        log.info("updated %s/%s %s (sha_differs=%s date_differs=%s)", owner, repo, path, sha_differs, date_differs)
        return "updated"
    except Exception as exc:  # noqa: BLE001 - one bad file must not stop the run
        log.warning("sync failed for %s/%s %s: %s", owner, repo, path, exc)
        _log(repo_id, path, "SYNC_FAILED", started, row["github_sha"], error=str(exc))
        return "failed"


# --------------------------------------------------------------------------- whole run
def run_sync(trigger: str = "scheduled") -> dict:
    """Check every stored YAML file against GitHub. Returns counts. Skips if a sync is already running."""
    global _last_run
    if not _run_lock.acquire(blocking=False):
        return {"status": "already_running"}
    try:
        started = now_utc()
        _last_run = datetime.now(timezone.utc)
        with connect() as conn:
            rows = conn.execute(
                "SELECT y.id, y.repository_id, y.path_in_repo, y.github_sha, y.content, y.github_updated_at, "
                "r.github_owner, r.name AS repo_name, r.github_branch "
                "FROM yaml_files y JOIN repositories r ON r.id = y.repository_id ORDER BY y.id").fetchall()

        # one folder-listing call per (repo, branch, folder) gives the blob sha of every file in it
        groups = defaultdict(list)
        for row in rows:
            groups[(row["github_owner"], row["repo_name"], row["github_branch"], posixpath.dirname(row["path_in_repo"]))].append(row)

        counts = {"updated": 0, "unchanged": 0, "failed": 0}
        log.info("recipe sync (%s) started: %d file(s) in %d folder(s)", trigger, len(rows), len(groups))
        for (owner, repo, branch, folder), files in groups.items():
            try:
                shas = fetch_folder_shas(owner, repo, branch, folder)
            except Exception as exc:  # noqa: BLE001 - whole folder unreachable
                for row in files:
                    _log(row["repository_id"], row["path_in_repo"], "SYNC_FAILED", now_utc(), row["github_sha"], error=f"folder listing failed: {exc}")
                    counts["failed"] += 1
                continue
            for row in files:
                counts[_sync_one(row, shas.get(row["path_in_repo"]))] += 1
        log.info("recipe sync finished: %s", counts)
        return {"status": "finished", "trigger": trigger, "started_at": started, "checked": len(rows), **counts}
    finally:
        _run_lock.release()


# --------------------------------------------------------------------------- scheduler
def _interval() -> timedelta | None:
    hours = config.SYNC_INTERVAL_HOURS
    return timedelta(hours=hours) if hours and hours > 0 else None


def next_run_at() -> datetime | None:
    interval = _interval()
    last = _last_run_at()
    return (last + interval) if (interval and last) else None


def _loop() -> None:
    global _last_run
    interval = _interval()
    if interval is None:
        log.info("recipe sync scheduler is OFF (SYNC_INTERVAL_HOURS <= 0)")
        return
    if _last_run_at() is None:                                # no history yet = very first start
        if config.SYNC_RUN_ON_STARTUP:
            run_sync("startup")
        else:
            _last_run = datetime.now(timezone.utc)            # countdown starts now
    log.info("recipe sync scheduler ON: every %s h, next run %s", config.SYNC_INTERVAL_HOURS, next_run_at())
    while not _stop.is_set():
        due = next_run_at()
        wait = (due - datetime.now(timezone.utc)).total_seconds() if due else interval.total_seconds()
        if wait <= 0:
            try:
                run_sync("scheduled")
            except Exception:  # noqa: BLE001 - the scheduler itself must never die
                log.exception("recipe sync run crashed")
            _stop.wait(5)                                     # never spin, even if a run was skipped
            continue
        _stop.wait(min(wait, 60))                             # wake up at least once a minute


def start_scheduler() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="recipe-sync-scheduler", daemon=True)
    _thread.start()


def stop_scheduler() -> None:
    _stop.set()


def scheduler_status() -> dict:
    nxt = next_run_at()
    last = _last_run_at()
    return {
        "enabled": _interval() is not None,
        "interval_hours": config.SYNC_INTERVAL_HOURS,
        "last_run_at": last.isoformat(timespec="seconds") if last else None,
        "next_run_at": nxt.isoformat(timespec="seconds") if nxt else None,
        "running_now": _run_lock.locked(),
    }
