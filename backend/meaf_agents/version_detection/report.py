"""Writes the human-readable Markdown discovery report from CurrentWorkspaceProfile."""
from __future__ import annotations
from meaf_agents.version_detection.models import CurrentWorkspaceProfile

def _bullets(items: list[str], empty: str='none found') -> list[str]:
    return [f'- {i}' for i in items] if items else [f'- {empty}']

def build_report(p: CurrentWorkspaceProfile, steps: list[str] | None=None) -> str:
    lines = [f"# Workspace report: {p.project_name or 'unnamed project'}", '']
    lines += ['## Summary', f"- Project type: {p.project_type or 'not determined'}", f"- Languages: {', '.join(p.language) or 'not determined'}", f"- Language versions: {', '.join(p.language_versions) or 'not stated in the build files'}", f"- Build system: {p.build_system or 'not determined'}" + (f' {p.build_version}' if p.build_version else ' (version not stated)' if p.build_system else ''), f'- Modules: {len(p.modules)}', f'- Dependencies: {len(p.dependencies)}', '']
    lines += ['## Technologies (read from the files)']
    lines += _bullets([f"{t.name} {t.version or '(version not stated)'}" + (f' - {t.evidence[0].file}' + (f':{t.evidence[0].line}' if t.evidence[0].line else '') if t.evidence else '') for t in p.technologies])
    lines += ['', '## Runtime and platform']
    lines += _bullets([f"Runtimes: {', '.join(p.runtimes)}"] if p.runtimes else [], 'no runtime stated')
    for label, values in (('Databases', p.databases), ('Testing', p.testing_frameworks), ('Packaging', p.packaging), ('Deployment', p.deployment_platforms)):
        if values:
            lines.append(f"- {label}: {', '.join(values)}")
    lines += ['', '## Not known'] + _bullets(p.unknowns, 'nothing important is missing')
    if p.warnings:
        lines += ['', '## Warnings'] + _bullets(p.warnings)
    if steps:
        lines += ['', '## How this was produced'] + _bullets(steps)
    return '\n'.join(lines)
