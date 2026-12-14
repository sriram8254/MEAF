"""Safe ZIP extraction and generic workspace root detection (no pre-scanned checklists)."""
from __future__ import annotations
import shutil
import tempfile
from pathlib import Path
from zipfile import BadZipFile, ZipFile
SKIP_DIRS = {'.git', '.hg', '.svn', '__pycache__', '.venv', 'venv', 'node_modules', '.idea', '.vscode', '__MACOSX'}

def should_skip(path: Path) -> bool:
    return any((part.lower() in SKIP_DIRS for part in path.parts))

def find_workspace_root(extracted: Path) -> Path:
    visible_entries = [p for p in extracted.iterdir() if not should_skip(p.relative_to(extracted))]
    if len(visible_entries) == 1 and visible_entries[0].is_dir():
        return visible_entries[0]
    return extracted

def safe_extract(zip_path: Path) -> tuple[Path, Path]:
    temp_dir = Path(tempfile.mkdtemp(prefix='workspace-agent-'))
    try:
        with ZipFile(zip_path) as zf:
            base = temp_dir.resolve()
            for member in zf.infolist():
                target = (temp_dir / member.filename).resolve()
                if target != base and base not in target.parents:
                    raise ValueError(f'Unsafe ZIP entry detected: {member.filename}')
                zf.extract(member, temp_dir)
        return (find_workspace_root(temp_dir), temp_dir)
    except (BadZipFile, OSError, ValueError):
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise

def prepare_input(path_string: str) -> tuple[Path, Path | None]:
    path = Path(path_string).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(path)
    if path.is_dir():
        return (path, None)
    if path.suffix.lower() == '.zip':
        return safe_extract(path)
    raise ValueError('Input must be a directory or ZIP file.')
