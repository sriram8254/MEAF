"""Fetch ONE file from GitHub (no cloning, no building)."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import urllib.error
import urllib.request
from urllib.parse import parse_qs, quote, unquote, urlparse

from meaf_agents.common.run_logging import logged_urlopen

from .config import GITHUB_TIMEOUT_SECONDS, github_token

_BLOB_URL = re.compile(r"^https://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.+?)/?$")
_RAW_URL = re.compile(r"^https://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/(.+?)/?$")
_API_REPOS_CONTENTS = re.compile(r"^/repos/([^/]+)/([^/]+)/contents/(.+?)/?$")
_API_REPO_ID_CONTENTS = re.compile(r"^/repositories/(\d+)/contents/(.+?)/?$")
_COMMIT_SHA = re.compile(r"^[0-9a-fA-F]{40}$")

_REPO_META_CACHE: dict[str, dict[str, str]] = {}


class GitHubFetchError(RuntimeError):
    pass


def _repo_metadata(*, owner: str | None = None, repo: str | None = None, repo_id: str | None = None) -> dict[str, str]:
    cache_key = f"id:{repo_id}" if repo_id else f"repo:{owner}/{repo}"
    if cache_key in _REPO_META_CACHE:
        return _REPO_META_CACHE[cache_key]

    url = (
        f"https://api.github.com/repositories/{repo_id}"
        if repo_id
        else f"https://api.github.com/repos/{quote(owner or '')}/{quote(repo or '')}"
    )
    try:
        data = json.loads(_get(url))
    except Exception as exc:  # noqa: BLE001
        raise GitHubFetchError(f"Could not resolve GitHub repository metadata for {url}: {exc}") from exc

    resolved_owner = (data.get("owner") or {}).get("login")
    resolved_repo = data.get("name")
    default_branch = data.get("default_branch")
    if not resolved_owner or not resolved_repo or not default_branch:
        raise GitHubFetchError(f"Incomplete repository metadata returned by GitHub for {url}")

    meta = {"owner": resolved_owner, "repo": resolved_repo, "default_branch": default_branch}
    _REPO_META_CACHE[f"repo:{resolved_owner}/{resolved_repo}"] = meta
    if repo_id or data.get("id"):
        _REPO_META_CACHE[f"id:{repo_id or data['id']}"] = meta
    return meta


def resolve_branch(owner: str, repo: str, ref: str) -> str:
    """Return a branch name for `repositories.github_branch` (resolving commit SHAs to default_branch)."""
    if not _COMMIT_SHA.fullmatch(ref):
        return ref
    try:
        return _repo_metadata(owner=owner, repo=repo)["default_branch"]
    except GitHubFetchError:
        return ref


def parse_github_link(link: str) -> tuple[str, str, str, str]:
    """GitHub blob / raw / Contents API URL -> (owner, repo, ref, path)."""
    text = (link or "").strip()
    parsed = urlparse(text)
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
    ):
        raise GitHubFetchError(f"Unsupported GitHub link (expected HTTPS GitHub URL): {link or '(empty)'}")

    clean_url = f"https://{parsed.hostname}{parsed.path}"
    match = _BLOB_URL.match(clean_url) or _RAW_URL.match(clean_url)
    if match:
        owner, repo, ref, path = match.groups()
        return unquote(owner), unquote(repo), unquote(ref), unquote(path)

    if parsed.hostname == "api.github.com":
        ref = (parse_qs(parsed.query).get("ref") or [None])[0]
        api_match = _API_REPOS_CONTENTS.match(parsed.path)
        if api_match:
            owner, repo, path = api_match.groups()
            owner, repo = unquote(owner), unquote(repo)
            resolved_ref = unquote(ref) if ref else _repo_metadata(owner=owner, repo=repo)["default_branch"]
            return owner, repo, resolved_ref, unquote(path).lstrip("/")

        id_match = _API_REPO_ID_CONTENTS.match(parsed.path)
        if id_match:
            repo_id, path = id_match.groups()
            meta = _repo_metadata(repo_id=repo_id)
            resolved_ref = unquote(ref) if ref else meta["default_branch"]
            return meta["owner"], meta["repo"], resolved_ref, unquote(path).lstrip("/")

    raise GitHubFetchError(f"Unsupported GitHub link (expected a GitHub blob, raw, or Contents API URL): {link or '(empty)'}")


def _get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "meaf-recipe-store", "Accept": "application/vnd.github+json"})
    token = github_token()
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with logged_urlopen(request, timeout=GITHUB_TIMEOUT_SECONDS) as response:  # noqa: S310 (github hosts only)
        return response.read()


def fetch_file(owner: str, repo: str, ref: str, path: str) -> dict:
    """Return {"content": <text>, "sha": <git blob sha or None>}."""
    api_url = f"https://api.github.com/repos/{owner}/{repo}/contents/{quote(path)}?ref={quote(ref)}"
    api_error = None
    try:
        data = json.loads(_get(api_url))
        if isinstance(data, dict) and data.get("content") is not None:
            encoding = data.get("encoding")
            if encoding == "base64":
                return {"content": base64.b64decode(data["content"]).decode("utf-8-sig"), "sha": data.get("sha")}
            if encoding in (None, "utf-8", "utf8"):
                return {"content": str(data["content"]).lstrip("\ufeff"), "sha": data.get("sha")}
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise GitHubFetchError(f"File not found on GitHub: {owner}/{repo}@{ref}/{path}") from exc
        api_error = f"HTTP {exc.code}"          # e.g. rate limited -> try raw below
    except Exception as exc:  # noqa: BLE001
        api_error = str(exc)

    raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{quote(ref)}/{quote(path)}"
    try:
        return {"content": _get(raw_url).decode("utf-8-sig"), "sha": None}
    except Exception as exc:  # noqa: BLE001
        raise GitHubFetchError(f"Could not download {owner}/{repo}@{ref}/{path} (api: {api_error}; raw: {exc})") from exc


def fetch_last_commit_date(owner: str, repo: str, ref: str, path: str) -> str | None:
    """ISO date of the newest commit that touched `path` on `ref` (GitHub's 'updated at'). None if unavailable."""
    url = f"https://api.github.com/repos/{owner}/{repo}/commits?path={quote(path)}&sha={quote(ref)}&per_page=1"
    try:
        data = json.loads(_get(url))
        if isinstance(data, list) and data:
            commit = data[0].get("commit", {})
            return (commit.get("committer") or commit.get("author") or {}).get("date")
    except Exception:  # noqa: BLE001  (best effort)
        pass
    return None


def fetch_folder_shas(owner: str, repo: str, ref: str, folder: str) -> dict[str, str]:
    """{file_path: git blob sha} for every file directly inside `folder`.
    ONE api call, no file content is downloaded. Raises on any error."""
    url = f"https://api.github.com/repos/{owner}/{repo}/contents/{quote(folder)}?ref={quote(ref)}"
    data = json.loads(_get(url))
    if not isinstance(data, list):
        raise GitHubFetchError(f"{owner}/{repo}/{folder} is not a folder")
    return {item["path"]: item["sha"] for item in data if item.get("type") == "file"}


def git_blob_sha(text: str) -> str:
    """The sha GitHub shows for a file, computed locally: sha1(b'blob <size>' + NUL + bytes)."""
    data = text.encode("utf-8")
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()
