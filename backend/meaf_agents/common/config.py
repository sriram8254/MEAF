"""Environment + path configuration shared by every agent."""
from __future__ import annotations
import os
from functools import lru_cache
from pathlib import Path
from dotenv import load_dotenv
BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent
_ENV_FILES = (BACKEND_DIR / '.env', BACKEND_DIR / 'app' / '.env', REPO_ROOT / 'agents' / '.env', REPO_ROOT / '.env')
_TRUE = {'1', 'true', 'yes', 'on'}
_FALSE = {'0', 'false', 'no', 'off'}

@lru_cache(maxsize=1)
def load_env() -> None:
    for f in _ENV_FILES:
        if f.is_file():
            load_dotenv(f, override=False)

def log_dir() -> Path:
    return Path(os.getenv('MEAF_LOG_DIR') or BACKEND_DIR / 'logs')

def env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default

def env_bool(name: str, default: bool) -> bool:
    raw = (os.getenv(name) or '').strip().lower()
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return False
    return default

def env_str(name: str, default: str='') -> str:
    raw = (os.getenv(name) or '').split(' #', 1)[0].strip()
    return raw or default
