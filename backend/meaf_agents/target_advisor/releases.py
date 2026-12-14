"""Live release metadata fetcher (endoflife.date, deps.dev, packagist.org) with in-memory per-run lookup."""
from __future__ import annotations
import json
import threading
import urllib.parse
import urllib.request
from meaf_agents.common.run_logging import event, logged_urlopen
from dataclasses import dataclass, field
from typing import Any, Callable
from meaf_agents.common.config import env_bool, env_int
from meaf_agents.common.versions import is_prerelease, norm_name, parse_version
EOL_API = 'https://endoflife.date/api'
DEPS_DEV = 'https://api.deps.dev/v3/systems/{system}/packages/{name}'
PACKAGIST = 'https://repo.packagist.org/p2/{name}.json'
DEPS_DEV_SYSTEMS = {'maven': 'MAVEN', 'npm': 'NPM', 'pypi': 'PYPI', 'nuget': 'NUGET', 'go': 'GO', 'cargo': 'CARGO', 'rubygems': 'RUBYGEMS'}
Fetcher = Callable[[str], Any]

@dataclass(frozen=True)
class Release:
    line: str
    latest: str
    lts: bool = False
    supported: bool = True
    date: str | None = None

    @property
    def key(self) -> tuple[int, ...]:
        return parse_version(self.line) or (0,)

@dataclass(frozen=True)
class ReleaseInfo:
    source: str
    ident: str
    releases: tuple[Release, ...]

def default_fetch(url: str) -> Any:
    req = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'meaf-target-advisor'})
    with logged_urlopen(req, timeout=env_int('MEAF_RELEASE_TIMEOUT', 15)) as resp:
        return json.load(resp)

def _truthy_date(value: Any) -> bool:
    return bool(value) and value is not False

def _today() -> str:
    import datetime
    return datetime.date.today().isoformat()

def _parse_endoflife(data: Any) -> list[Release]:
    if isinstance(data, dict):
        result = data.get('result')
        rows = result.get('releases', []) if isinstance(result, dict) else []
    else:
        rows = data
    out: list[Release] = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        line = str(r.get('name') or r.get('cycle') or '').strip()
        if not parse_version(line):
            continue
        latest = r.get('latest')
        latest = latest.get('name') if isinstance(latest, dict) else latest
        if 'isEol' in r:
            ended = bool(r.get('isEol'))
        else:
            eol = r.get('eol')
            ended = eol is True or (isinstance(eol, str) and eol <= _today())
        lts = bool(r.get('isLts')) if 'isLts' in r else _truthy_date(r.get('lts'))
        out.append(Release(line=line, latest=str(latest or line), lts=lts, supported=not ended, date=r.get('releaseDate') or None))
    return sorted(out, key=lambda x: x.key)

def _one_per_major(stable: list[tuple[tuple[int, ...], str, bool]]) -> list[Release]:
    best: dict[tuple[int, ...], tuple[tuple[int, ...], str]] = {}
    for parsed, raw, _ in stable:
        line = parsed[:1] if parsed[0] > 0 else parsed[:2]
        if line not in best or best[line][0] < parsed:
            best[line] = (parsed, raw)
    return [Release(line='.'.join(map(str, line)), latest=raw) for line, (_, raw) in sorted(best.items())]

def _parse_deps_dev(data: Any) -> list[Release]:
    stable: list[tuple[tuple[int, ...], str, bool]] = []
    for v in (data or {}).get('versions', []) if isinstance(data, dict) else []:
        raw = str((v.get('versionKey') or {}).get('version') or '')
        parsed = parse_version(raw)
        if parsed and (not is_prerelease(raw)) and (not v.get('isDeprecated')):
            stable.append((parsed, raw.lstrip('vV'), bool(v.get('isDefault'))))
    return _one_per_major(stable)

def _parse_packagist(data: Any, name: str) -> list[Release]:
    stable = []
    for v in ((data or {}).get('packages') or {}).get(name, []) if isinstance(data, dict) else []:
        raw = str(v.get('version') or '')
        parsed = parse_version(raw)
        if parsed and (not is_prerelease(raw)):
            stable.append((parsed, raw.lstrip('vV'), False))
    return _one_per_major(stable)

@dataclass
class ReleaseCatalog:
    fetch: Fetcher | None = None
    degraded: bool = False
    errors: list[str] = field(default_factory=list)
    _memory: dict[str, Any] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def online(self) -> bool:
        return self.fetch is not None or env_bool('MEAF_RELEASE_LOOKUP', True)

    def _json(self, url: str, *, missing_ok: bool=True) -> Any | None:
        with self._lock:
            if url in self._memory:
                event('RELEASE_LOOKUP_REUSED', {'url': url, 'network_request': False})
                return self._memory[url]
        data = None
        if self.online:
            try:
                data = {'ok': True, 'body': (self.fetch or default_fetch)(url)}
            except Exception as exc:
                not_found = '404' in str(exc)
                if not_found and missing_ok:
                    data = {'ok': False, 'body': None}
                else:
                    self.degraded = True
                    self.errors.append(f'{urllib.parse.urlsplit(url).netloc}: {type(exc).__name__}')
        with self._lock:
            self._memory[url] = data
        return data

    def _body(self, url: str) -> Any | None:
        data = self._json(url)
        return data.get('body') if isinstance(data, dict) and data.get('ok') else None

    def product(self, slug: str) -> ReleaseInfo | None:
        slug = slug.strip().lower()
        body = self._body(f"{EOL_API}/v1/products/{urllib.parse.quote(slug, safe='')}")
        if body is None:
            body = self._body(f"{EOL_API}/{urllib.parse.quote(slug, safe='')}.json")
        releases = _parse_endoflife(body) if body is not None else []
        return ReleaseInfo('endoflife.date', slug, tuple(releases)) if releases else None

    def find_product(self, name: str) -> str | None:
        wanted = norm_name(name)
        if not wanted:
            return None
        body = self._body(f'{EOL_API}/v1/products')
        rows = body.get('result', []) if isinstance(body, dict) else None
        if rows is None:
            legacy = self._body(f'{EOL_API}/all.json')
            rows = [{'name': s} for s in legacy] if isinstance(legacy, list) else []
        for row in sorted((r for r in rows if isinstance(r, dict) and r.get('name')), key=lambda r: str(r['name'])):
            names = [row.get('name'), row.get('label'), *(row.get('aliases') or [])]
            if any((norm_name(str(n)) == wanted for n in names if n)):
                return str(row['name'])
        return None

    def package(self, ecosystem: str, name: str) -> ReleaseInfo | None:
        eco = (ecosystem or '').lower()
        if eco == 'packagist':
            body = self._body(PACKAGIST.format(name=urllib.parse.quote(name.lower(), safe='/')))
            releases = _parse_packagist(body, name.lower()) if body is not None else []
            return ReleaseInfo('packagist.org', name, tuple(releases)) if releases else None
        system = DEPS_DEV_SYSTEMS.get(eco)
        if not system:
            return None
        body = self._body(DEPS_DEV.format(system=system, name=urllib.parse.quote(name, safe='')))
        releases = _parse_deps_dev(body) if body is not None else []
        return ReleaseInfo('deps.dev', f'{eco}:{name}', tuple(releases)) if releases else None
