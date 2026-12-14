"""The recipe store flow:

    get_yaml(link):
        1. look in SQLite                         -> found: return it  (history: CACHE_HIT)
        2. not there: download from GitHub
        3. store the YAML file + its recipes in SQLite
        4. return it                              (history: FETCHED, or FAILED on error)
"""
from __future__ import annotations

import hashlib
import json
import threading

import yaml

from .database import connect, now_utc
from .github_fetch import GitHubFetchError, fetch_file, fetch_last_commit_date, parse_github_link, resolve_branch

_fetch_lock = threading.Lock()   # two requests for the same file must not download it twice


class RecipeNotAvailableError(FileNotFoundError):
    pass


# --------------------------------------------------------------------------- helpers
def _recipe_docs(text: str) -> list[dict]:
    """The recipe definitions inside a YAML file. Raises if the file has none."""
    docs = [d for d in yaml.safe_load_all(text) if isinstance(d, dict)]
    recipes = [d for d in docs if isinstance(d.get("name"), str) and d["name"].strip()
               and (d.get("recipeList") is not None or str(d.get("type", "")).endswith("/recipe"))]
    if not recipes:
        raise ValueError("The file contains no OpenRewrite recipe definition.")
    return recipes


def _lookup(owner: str, repo: str, path: str):
    with connect() as conn:
        return conn.execute(
            "SELECT y.id, y.content, y.github_sha, y.repository_id FROM yaml_files y "
            "JOIN repositories r ON r.id = y.repository_id "
            "WHERE r.github_owner=? AND r.name=? AND y.path_in_repo=?", (owner, repo, path)).fetchone()


def _upsert_repository(conn, owner: str, repo: str, branch: str) -> int:
    group = "org.openrewrite.recipe" if owner == "openrewrite" else None
    conn.execute(
        "INSERT INTO repositories(github_owner,name,github_branch,maven_group_id,maven_artifact_id,created_at) "
        "VALUES(?,?,?,?,?,?) ON CONFLICT(github_owner,name) DO UPDATE SET github_branch=excluded.github_branch",
        (owner, repo, branch, group, repo if group else None, now_utc()))
    return int(conn.execute("SELECT id FROM repositories WHERE github_owner=? AND name=?", (owner, repo)).fetchone()["id"])


def _log(repository_id: int, path: str, event: str, started: str, sha: str | None = None,
         stored: int = 0, error: str | None = None) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO sync_history(repository_id,yaml_path,event,started_at,finished_at,github_sha,recipes_stored,error_message) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (repository_id, path, event, started, now_utc(), sha, stored, error[:2000] if error else None))


# --------------------------------------------------------------------------- main entry point
def get_yaml(link: str) -> str:
    """YAML text for a GitHub link. Served from SQLite; downloaded and stored first if missing."""
    try:
        owner, repo, ref, path = parse_github_link(link)
    except GitHubFetchError as exc:
        raise RecipeNotAvailableError(str(exc)) from exc

    started = now_utc()
    row = _lookup(owner, repo, path)
    if row:
        _log(row["repository_id"], path, "CACHE_HIT", started, row["github_sha"])
        return row["content"]

    with _fetch_lock:
        row = _lookup(owner, repo, path)               # another thread may just have stored it
        if row:
            _log(row["repository_id"], path, "CACHE_HIT", started, row["github_sha"])
            return row["content"]
        return _download_and_store(owner, repo, ref, path, started)


def _download_and_store(owner: str, repo: str, ref: str, path: str, started: str) -> str:
    branch = resolve_branch(owner, repo, ref)
    with connect() as conn:
        repository_id = _upsert_repository(conn, owner, repo, branch)
    try:
        fetched = fetch_file(owner, repo, ref, path)
        text, sha = fetched["content"], fetched["sha"]
        docs = _recipe_docs(text)
        gh_updated = fetch_last_commit_date(owner, repo, ref, path)
    except Exception as exc:  # noqa: BLE001
        _log(repository_id, path, "FAILED", started, error=str(exc))
        raise RecipeNotAvailableError(f"Could not fetch {owner}/{repo}/{path}: {exc}") from exc

    now = now_utc()
    with connect() as conn:                              # one transaction: file + recipes + history
        cur = conn.execute(
            "INSERT INTO yaml_files(repository_id,path_in_repo,github_sha,content_sha256,content,fetched_at,github_updated_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
            (repository_id, path, sha, hashlib.sha256(text.encode("utf-8")).hexdigest(), text, now, gh_updated, now))
        yaml_id = cur.lastrowid
        for doc in docs:
            conn.execute(
                "INSERT OR REPLACE INTO recipes(repository_id,yaml_file_id,name,display_name,description,recipe_content,recipe_list_json) "
                "VALUES(?,?,?,?,?,?,?)",
                (repository_id, yaml_id, doc["name"], doc.get("displayName"), doc.get("description"),
                 yaml.safe_dump(doc, sort_keys=False, allow_unicode=True),
                 json.dumps(doc.get("recipeList") or [], ensure_ascii=False)))
        conn.execute(
            "INSERT INTO sync_history(repository_id,yaml_path,event,started_at,finished_at,github_sha,recipes_stored) "
            "VALUES(?,?,?,?,?,?,?)", (repository_id, path, "FETCHED", started, now, sha, len(docs)))
    return text


# --------------------------------------------------------------------------- read-only views (used by the API)
def store_status(history_limit: int = 20) -> dict:
    with connect() as conn:
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("repositories", "yaml_files", "recipes", "sync_history")}
        history = [dict(r) for r in conn.execute(
            "SELECT h.id,h.event,h.yaml_path,h.started_at,h.recipes_stored,h.error_message,r.github_owner||'/'||r.name AS repository "
            "FROM sync_history h JOIN repositories r ON r.id=h.repository_id ORDER BY h.id DESC LIMIT ?", (history_limit,))]
    return {"counts": counts, "recent_history": history}
