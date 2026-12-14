"""Version parsing and normalization helpers shared by Step 1 and Step 2."""
from __future__ import annotations
import re
Version = tuple[int, ...]
_VERSION_RE = re.compile('(?<![A-Za-z0-9])[vV]?(\\d+(?:\\.\\d+)*)')
_UNRESOLVED_RE = re.compile('\\$\\{|\\$\\(|%\\(|@[A-Za-z.]+@|\\{\\{')
_NOT_A_VERSION_WORDS = ('latest', '*', 'x', 'any', 'stable', 'lts', 'inferred', 'unknown')
_NOT_A_VERSION_PREFIXES = ('workspace:', 'file:', 'link:', 'git+', 'git:', 'git@', 'http:', 'https:', 'github:', 'npm:', 'path:', 'portal:')

def parse_version(text: str | None) -> Version | None:
    if not text:
        return None
    m = _VERSION_RE.search(str(text))
    return tuple((int(p) for p in m.group(1).split('.'))) if m else None

def normalize_java(v: Version | None) -> Version | None:
    """Java 8 is written '1.8'. Leave '1.0' and plain '1' alone."""
    if v and len(v) > 1 and (v[0] == 1) and (v[1] >= 2):
        return v[1:]
    return v

def less_than(a: Version, b: Version) -> bool:
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) < b + (0,) * (n - len(b))

def fmt(v: Version | None) -> str | None:
    return '.'.join(map(str, v)) if v else None

def norm_name(text: str) -> str:
    return re.sub('[^a-z0-9]', '', text.lower())

def is_unresolved(raw: str | None) -> bool:
    return bool(raw) and bool(_UNRESOLVED_RE.search(raw))

def clean_declared_version(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip().strip('"\'')
    if not text or is_unresolved(text):
        return None
    low = text.lower()
    if low in _NOT_A_VERSION_WORDS or low.startswith(_NOT_A_VERSION_PREFIXES):
        return None
    if 'not detected' in low or 'not stated' in low or 'unknown' in low:
        return None
    m = _VERSION_RE.search(text)
    return m.group(1) if m else None

def is_prerelease(raw: str) -> bool:
    return bool(re.search('(?i)(alpha|beta|rc\\d*|cr\\d*|snapshot|preview|dev|nightly|canary|pre|\\bm\\d+\\b|-b\\d+|ea\\b)', raw))
_DOTNET_TFM = re.compile('(?i)^(netcoreapp|netstandard|net)(\\d+(?:\\.\\d+)*)(?:-[a-z0-9.]+)?$')

def dotnet_framework(tfm: str) -> tuple[str, str] | None:
    t = tfm.strip()
    if re.fullmatch('(?i)v\\d+(\\.\\d+)+', t):
        return ('.NET Framework', t[1:])
    m = _DOTNET_TFM.match(t)
    if not m:
        return None
    kind, num = (m.group(1).lower(), m.group(2))
    if kind == 'netcoreapp':
        return ('.NET Core', num)
    if kind == 'netstandard':
        return ('.NET Standard', num)
    if '.' in num:
        return ('.NET', num)
    return ('.NET Framework', '.'.join(num))

def language_version(language: str, raw: str | None) -> str | None:
    cleaned = clean_declared_version(raw)
    if cleaned is None:
        return None
    if language.lower() == 'java':
        return fmt(normalize_java(parse_version(cleaned)))
    return cleaned

def split_labelled_version(text: str) -> tuple[str | None, str]:
    t = text.strip()
    m = re.match('^([A-Za-z][A-Za-z0-9.+#/ _-]*?)\\s+v?(\\d[\\w.+-]*)$', t)
    return (m.group(1).strip(), m.group(2)) if m else (None, t)
