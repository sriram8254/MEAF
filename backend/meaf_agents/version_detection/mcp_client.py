"""Filesystem MCP client for the Source / Version Detection Agent (Step 1).
Provides read-only MCP filesystem tools (`list_directory`, `read_text_file`, `search_files`)
scoped strictly inside the extracted workspace root."""
from __future__ import annotations
from pathlib import Path
from typing import Any
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field
from meaf_agents.version_detection.workspace import SKIP_DIRS

class _ListDirArgs(BaseModel):
    path: str = Field(description='Directory path inside the workspace.')

class _ReadFileArgs(BaseModel):
    path: str = Field(description='File path inside the workspace.')

class _SearchFilesArgs(BaseModel):
    path: str = Field(description='Root directory to search from.')
    pattern: str = Field(description='Substring or glob pattern to match file names.')

def _safe_resolve(root: Path, user_path: str) -> Path:
    base = root.resolve()
    candidate = Path(user_path)
    target = (candidate if candidate.is_absolute() else base / candidate).resolve()
    if target != base and base not in target.parents:
        raise ValueError(f'Access outside workspace is not allowed: {user_path}')
    return target

def build_filesystem_tools(root: Path) -> list[Any]:
    """Return read-only filesystem tools scoped to root."""
    base = root.resolve()

    def list_directory(path: str='.') -> str:
        target = _safe_resolve(base, path)
        if not target.is_dir():
            return f'Not a directory: {path}'
        entries = []
        for entry in sorted(target.iterdir(), key=lambda p: p.name.lower()):
            if entry.name.lower() in SKIP_DIRS:
                continue
            prefix = '[DIR]' if entry.is_dir() else '[FILE]'
            entries.append(f'{prefix} {entry.relative_to(base).as_posix()}')
        return '\n'.join(entries) if entries else '(empty directory)'

    def read_text_file(path: str) -> str:
        target = _safe_resolve(base, path)
        if not target.is_file():
            return f'File not found: {path}'
        try:
            text = target.read_text(encoding='utf-8', errors='replace')
            return text[:50000]
        except OSError as exc:
            return f'Error reading {path}: {exc}'

    def search_files(path: str='.', pattern: str='*') -> str:
        target = _safe_resolve(base, path)
        if not target.is_dir():
            return f'Not a directory: {path}'
        needle = pattern.lower().strip('*')
        matches: list[str] = []
        for p in sorted(target.rglob('*'), key=lambda x: x.as_posix().lower()):
            if any((part.lower() in SKIP_DIRS for part in p.relative_to(base).parts)):
                continue
            if p.is_file() and (not needle or needle in p.name.lower()):
                matches.append(p.relative_to(base).as_posix())
                if len(matches) >= 200:
                    break
        return '\n'.join(matches) if matches else 'No matching files found.'
    return [StructuredTool.from_function(func=list_directory, name='list_directory', description='List files and subdirectories inside a workspace directory.', args_schema=_ListDirArgs), StructuredTool.from_function(func=read_text_file, name='read_text_file', description='Read the text contents of a file inside the workspace.', args_schema=_ReadFileArgs), StructuredTool.from_function(func=search_files, name='search_files', description='Search for files by name pattern inside the workspace.', args_schema=_SearchFilesArgs)]
