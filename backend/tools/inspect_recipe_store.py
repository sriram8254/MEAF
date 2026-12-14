"""Diagnose why a given recipe name is still (or isn't) in the local recipe-store cache.

Looks directly at the recipe store's SQLite database (backend/data/recipes/recipes.db by
default, or MEAF_RECIPE_STORE_DIR if you've set it) and prints:
  - every row in `recipes` whose name matches (exact or partial, case-insensitive),
  - which yaml_file / github path each one came from, and its last sync metadata,
  - that file's recent sync_history entries (SYNC_UPDATED / SYNC_UNCHANGED / SYNC_FAILED, and
    any error - this is the part the API doesn't expose anywhere).

Usage (from the backend folder):
    python tools\\inspect_recipe_store.py RemoveExtraSemicolonsFromHandwrittenJava
    python tools\\inspect_recipe_store.py RemoveIllegalSemicolons
"""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent


def db_path() -> Path:
    raw = os.getenv("MEAF_RECIPE_STORE_DIR")
    store_dir = Path(raw).expanduser().resolve() if raw else (BACKEND_DIR / "data" / "recipes").resolve()
    return store_dir / "recipes.db"


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python tools\\inspect_recipe_store.py <recipe name or partial name>")
        return 2
    needle = sys.argv[1]

    path = db_path()
    if not path.exists():
        print(f"No database at {path} - has the recipe store ever synced?")
        return 1

    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row

    print(f"Database: {path}\n")

    rows = conn.execute(
        "SELECT r.id AS recipe_id, r.name, r.yaml_file_id, y.path_in_repo, y.github_sha, "
        "y.github_updated_at, y.fetched_at, y.updated_at AS row_updated_at, "
        "rep.id AS repository_id, rep.github_owner, rep.name AS repo_name, rep.github_branch "
        "FROM recipes r "
        "JOIN yaml_files y ON y.id = r.yaml_file_id "
        "JOIN repositories rep ON rep.id = y.repository_id "
        "WHERE r.name LIKE ? COLLATE NOCASE ORDER BY r.name",
        (f"%{needle}%",),
    ).fetchall()

    if not rows:
        print(f"No recipe matching '{needle}' found anywhere in the local cache.")
        print("That means the recipe-picker is NOT getting this name from the recipe store - "
              "it's coming from somewhere else (the LLM's own suggestion, a catalog file, etc.).")
    else:
        print(f"{len(rows)} match(es) for '{needle}':\n")
        for row in rows:
            print(f"  recipe id      : {row['recipe_id']}")
            print(f"  name           : {row['name']}")
            print(f"  repo           : {row['github_owner']}/{row['repo_name']}@{row['github_branch']}")
            print(f"  yaml path      : {row['path_in_repo']}")
            print(f"  github_sha     : {row['github_sha']}")
            print(f"  github_updated : {row['github_updated_at']}")
            print(f"  fetched_at     : {row['fetched_at']}")
            print(f"  row updated_at : {row['row_updated_at']}")

            history = conn.execute(
                "SELECT event, started_at, finished_at, github_sha, recipes_stored, error_message "
                "FROM sync_history WHERE repository_id=? AND yaml_path=? "
                "ORDER BY started_at DESC LIMIT 5",
                (row["repository_id"], row["path_in_repo"]),
            ).fetchall()
            print(f"  recent sync_history for {row['path_in_repo']}:")
            if not history:
                print("    (no sync_history rows at all for this file - it may have been seeded "
                      "once and never actually synced since)")
            for h in history:
                err = f"  error={h['error_message']!r}" if h["error_message"] else ""
                print(f"    {h['started_at']}  {h['event']}  sha={h['github_sha']}  stored={h['recipes_stored']}{err}")
            print()

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
