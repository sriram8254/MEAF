"""Source / Version Detection Agent (Step 1 of the pipeline).

Uses the MCP filesystem tools + Mistral (`temperature=0.0`, `random_seed=42`) to explore the
uploaded repository freely and extract a structured `CurrentWorkspaceProfile` via Pydantic
schema validation (`LanguageVersion` pairs each language with its own version, preventing
the `Java 0` and `<modelVersion>4.0.0</modelVersion>` bugs).
All investigation steps are logged to `backend/logs/session.txt`.
"""
from __future__ import annotations
import json
import os
import re
from pathlib import Path
from typing import Any
from langgraph.prebuilt import create_react_agent
from meaf_agents.common import llm
from meaf_agents.common.aio import run_async
from meaf_agents.common.config import env_bool
from meaf_agents.common.knowledge import load_knowledge
from meaf_agents.common.versions import clean_declared_version, language_version, split_labelled_version
from meaf_agents.version_detection.logging_utils import InvestigationLogger, ToolCallLogger
from meaf_agents.version_detection.mcp_client import build_filesystem_tools
from meaf_agents.version_detection.models import AgentResponse, CurrentWorkspaceProfile, Dependency, LanguageVersion, ModuleInfo, Technology
from meaf_agents.version_detection.report import build_report
DETECTOR_VERSION = '2.1.0'
_SYSTEM_PROMPT = "You are an expert software architecture and version-detection agent for an enterprise modernization platform (MEAF).\n\nYour task is to inspect the workspace using the provided filesystem MCP tools (`list_directory`, `search_files`, `read_text_file`) and determine the exact current state of the project.\n\nGENERIC EXPLORATION GUIDELINES (WORKS FOR ANY LANGUAGE OR STACK):\n\n1. Start by listing or searching the workspace to find build manifests, dependency files, module configs, deployment descriptors, runtime/server configurations, and container files.\n2. Read the discovered build and descriptor files across root and submodules so no framework or specification is missed.\n3. Extract ONLY facts that are explicitly declared in the files:\n   - Pair each programming language with its own version in `language_details` (e.g., `Java` -> `1.8`, `Python` -> `3.11`, `TypeScript` -> `4.9`). Never mix XML schema versions (`1.0`) or HTML versions (`5`) into the primary programming language version.\n   - Only set `build_version` if the build tool's own version is explicitly declared (such as in a wrapper file). NEVER use XML format/schema headers like `<modelVersion>4.0.0</modelVersion>` as `build_version`.\n   - If a version is not explicitly stated in the files, set its version to `null` and note it in `unknowns`.\n     "

def _normalize_profile(profile: CurrentWorkspaceProfile) -> CurrentWorkspaceProfile:
    """Clean schema-level edge cases before downstream use."""
    if profile.build_system and profile.build_system.lower() == 'maven' and (profile.build_version == '4.0.0'):
        profile.build_version = None
        msg = 'Maven version is not stated in the code (no wrapper or version file).'
        if msg not in profile.unknowns:
            profile.unknowns.append(msg)
    if profile.language_details:
        langs: list[str] = []
        lvers: list[str] = []
        for ld in profile.language_details:
            if not ld.language:
                continue
            langs.append(ld.language)
            norm_v = language_version(ld.language, ld.version)
            if norm_v:
                lvers.append(f'{ld.language} {norm_v}')
        if langs:
            profile.language = langs
        if lvers:
            profile.language_versions = lvers
    elif profile.language and profile.language_versions:
        primary = profile.language[0]
        cleaned_vers: list[str] = []
        for i, raw in enumerate(profile.language_versions):
            label, ver = split_labelled_version(str(raw))
            owner = label or (profile.language[i] if i < len(profile.language) else primary)
            norm_v = language_version(owner, ver)
            if norm_v:
                cleaned_vers.append(f'{owner} {norm_v}')
        if cleaned_vers:
            profile.language_versions = cleaned_vers
    profile.detector_version = DETECTOR_VERSION
    return profile

def _fallback_inspect(root: Path) -> CurrentWorkspaceProfile:
    """Gemini's original fallback inspection when Mistral is unavailable."""
    from xml.etree import ElementTree as ET
    knowledge = load_knowledge()
    langs: list[str] = []
    lang_versions: list[str] = []
    lang_details: list[LanguageVersion] = []
    build_system: str | None = None
    build_version: str | None = None
    project_name: str | None = None
    techs: dict[str, Technology] = {}
    deps: list[Dependency] = []
    modules: list[ModuleInfo] = []
    packaging: set[str] = set()
    runtimes: set[str] = set()
    testing: set[str] = set()
    unknowns: list[str] = []
    files = sorted((p for p in root.rglob('*') if p.is_file() and (not any((part.startswith('.') or part in ('node_modules', '__pycache__', 'target', 'build') for part in p.relative_to(root).parts)))))
    poms = [p for p in files if p.name == 'pom.xml']
    props: dict[str, str] = {}
    for pom in poms:
        try:
            text = pom.read_text(encoding='utf-8', errors='replace')
            el = ET.fromstring(re.sub('xmlns="[^"]+"', '', text))
        except Exception:
            continue
        build_system = 'Maven'
        for prop in el.findall('properties/*'):
            if prop.tag and (prop.text or '').strip():
                props[prop.tag] = (prop.text or '').strip()
        art = el.findtext('artifactId')
        pkg = el.findtext('packaging') or 'jar'
        packaging.add(pkg)
        if art:
            if project_name is None:
                project_name = art.strip()
            modules.append(ModuleInfo(name=art.strip(), path=pom.parent.relative_to(root).as_posix(), type='Maven module', packaging=pkg))
        for dep in el.findall('dependencies/dependency') + el.findall('dependencyManagement/dependencies/dependency'):
            g = (dep.findtext('groupId') or '').strip()
            a = (dep.findtext('artifactId') or '').strip()
            v = (dep.findtext('version') or '').strip()
            sc = (dep.findtext('scope') or 'compile').strip()
            if v.startswith('${') and v.endswith('}'):
                v = props.get(v[2:-1], v)
            clean_v = clean_declared_version(v)
            if v and (not clean_v) and ('${' in v):
                unknowns.append(f'Version of {g}:{a} is a placeholder that could not be resolved ({v}) in {pom.relative_to(root).as_posix()}.')
            if g and a and (dep in el.findall('dependencies/dependency')):
                coord = f'{g}:{a}'
                deps.append(Dependency(name=coord, version=clean_v, scope=sc, ecosystem='maven'))
                known = knowledge.component(coord, coord, 'maven')
                if known and known.name:
                    if known.role == 'testing':
                        testing.add(f'{known.name} {clean_v}'.strip())
                    else:
                        techs[known.name] = Technology(name=known.name, version=clean_v, type=known.role or 'technology')
    for key in ('maven.compiler.release', 'maven.compiler.source', 'maven.compiler.target', 'java.version'):
        if key in props:
            jv = language_version('Java', props[key])
            if jv:
                langs = ['Java']
                lang_versions = [f'Java {jv}']
                lang_details = [LanguageVersion(language='Java', version=jv)]
                break
    for f in files:
        if f.name in ('web.xml', 'persistence.xml', 'server.xml'):
            text = f.read_text(encoding='utf-8', errors='replace')
            if f.name == 'web.xml':
                m = re.search('version="([\\d.]+)"', text)
                techs['Servlet'] = Technology(name='Servlet', version=m.group(1) if m else None, type='spec')
            elif f.name == 'persistence.xml':
                m = re.search('version="([\\d.]+)"', text)
                techs['JPA'] = Technology(name='JPA', version=m.group(1) if m else None, type='spec')
            elif f.name == 'server.xml' and '<featureManager' in text:
                runtimes.add('Liberty')
                for feat in re.findall('<feature>([^<]+)</feature>', text):
                    name, _, ver = feat.strip().rpartition('-')
                    if name.lower() == 'javaee':
                        techs['Java EE'] = Technology(name='Java EE', version=ver, type='platform')
                    elif name:
                        techs[name] = Technology(name=name, version=ver, type='spec')
    for f in [p for p in files if p.name == 'pyproject.toml']:
        import tomllib
        data = tomllib.loads(f.read_text(encoding='utf-8'))
        proj = data.get('project') or {}
        build_system = build_system or 'pip'
        project_name = project_name or proj.get('name')
        if proj.get('requires-python'):
            pv = clean_declared_version(proj['requires-python'])
            langs = ['Python']
            if pv:
                lang_versions = [f'Python {pv}']
                lang_details = [LanguageVersion(language='Python', version=pv)]
        for req in proj.get('dependencies') or []:
            m = re.match('^([A-Za-z0-9_.-]+)\\s*(.*)$', str(req))
            if m:
                pkg_name = m.group(1).lower()
                ver = clean_declared_version(m.group(2))
                deps.append(Dependency(name=pkg_name, version=ver, scope='runtime', ecosystem='pypi'))
                known = knowledge.component(pkg_name, pkg_name, 'pypi')
                if known and known.name:
                    techs[known.name] = Technology(name=known.name, version=ver, type=known.role or 'framework')
        for group, reqs in (proj.get('optional-dependencies') or {}).items():
            for req in reqs:
                m = re.match('^([A-Za-z0-9_.-]+)\\s*(.*)$', str(req))
                if m:
                    pkg_name = m.group(1).lower()
                    ver = clean_declared_version(m.group(2))
                    deps.append(Dependency(name=pkg_name, version=ver, scope='test' if 'test' in group else group, ecosystem='pypi'))
                    if 'pytest' in pkg_name:
                        testing.add(f'pytest {ver}'.strip())
    for f in [p for p in files if p.name == 'package.json']:
        data = json.loads(f.read_text(encoding='utf-8'))
        build_system = build_system or 'npm'
        project_name = project_name or data.get('name')
        eng = (data.get('engines') or {}).get('node')
        if eng:
            nv = clean_declared_version(eng)
            if nv:
                runtimes.add(f'Node.js {nv}')
        for sec, sc in (('dependencies', 'runtime'), ('devDependencies', 'dev')):
            for k, v in sorted((data.get(sec) or {}).items()):
                cv = clean_declared_version(v)
                deps.append(Dependency(name=k, version=cv, scope=sc, ecosystem='npm'))
                if k == 'typescript' and cv:
                    langs = ['TypeScript']
                    lang_versions = [f'TypeScript {cv}']
                    lang_details = [LanguageVersion(language='TypeScript', version=cv)]
                known = knowledge.component(k, k, 'npm')
                if known and known.name:
                    techs[known.name] = Technology(name=known.name, version=cv, type=known.role or 'framework')
    for f in [p for p in files if p.suffix == '.csproj']:
        from meaf_agents.common.versions import dotnet_framework
        text = f.read_text(encoding='utf-8', errors='replace')
        build_system = build_system or '.NET SDK (MSBuild)'
        project_name = project_name or f.stem
        langs = langs or ['C#']
        m = re.search('<TargetFramework>([^<]+)</TargetFramework>', text)
        if m:
            dn = dotnet_framework(m.group(1))
            if dn:
                runtimes.add(f'{dn[0]} {dn[1]}')
                if 'Sdk.Web' in text:
                    techs['ASP.NET Core'] = Technology(name='ASP.NET Core', version=dn[1], type='framework')
        for pm in re.finditer('<PackageReference\\s+Include="([^"]+)"\\s+Version="([^"]+)"', text):
            deps.append(Dependency(name=pm.group(1), version=pm.group(2), scope='runtime', ecosystem='nuget'))
    for f in [p for p in files if p.name == 'global.json']:
        data = json.loads(f.read_text(encoding='utf-8'))
        sv = (data.get('sdk') or {}).get('version') if isinstance(data, dict) else None
        if sv:
            build_version = str(sv)
    for f in [p for p in files if p.name == 'go.mod']:
        text = f.read_text(encoding='utf-8')
        build_system = build_system or 'Go modules'
        m = re.search('^go\\s+([\\d.]+)', text, re.M)
        if m:
            langs = ['Go']
            lang_versions = [f'Go {m.group(1)}']
            lang_details = [LanguageVersion(language='Go', version=m.group(1))]
        for rm in re.finditer('^\\s*([a-zA-Z0-9._/-]+.[a-zA-Z0-9._/-]+)\\s+v([\\d.]+)', text, re.M):
            if '// indirect' not in text[rm.start():text.find('\n', rm.start())]:
                deps.append(Dependency(name=rm.group(1), version=rm.group(2), scope='runtime', ecosystem='go'))
    if not langs and any((p.suffix == '.java' for p in files)):
        langs = ['Java']
    if build_system == 'Maven' and (not build_version):
        unknowns.append('Maven version is not stated in the code (no wrapper or version file).')
    return _normalize_profile(CurrentWorkspaceProfile(project_name=project_name or root.name, project_type=f"{build_system or ''} {(langs[0] if langs else '')} project".strip(), build_system=build_system, build_version=build_version, language=langs, language_versions=lang_versions, language_details=lang_details, technologies=sorted(techs.values(), key=lambda t: t.name.lower()), dependencies=sorted(deps, key=lambda d: d.name.lower()), modules=modules, packaging=sorted(packaging), runtimes=sorted(runtimes), testing_frameworks=sorted(testing), unknowns=unknowns))

async def run_investigation_async(root: Path, logs_dir: Path) -> AgentResponse:
    root = root.resolve()
    logger = InvestigationLogger(logs_dir)
    tools = build_filesystem_tools(root)
    tool_logger = ToolCallLogger(logger)
    logger.write('DISCOVERY CONFIG', {'workspace_root': str(root), 'mode': 'MCP filesystem agent + Mistral structured extraction', 'detector_version': DETECTOR_VERSION, 'mistral_model': llm.model_name('detection')})
    if env_bool('MEAF_DETECTION_LLM', True) and llm.llm_available():
        try:
            model = llm.get_chat_model(model=llm.model_name('detection'), temperature=0.0)
            react_agent = create_react_agent(model, tools, prompt=_SYSTEM_PROMPT)
            user_msg = f'The workspace root path is: {root}\nExplore the repository using the filesystem tools, inspect all relevant build and configuration files, and summarize your findings.'
            state = await react_agent.ainvoke({'messages': [{'role': 'user', 'content': user_msg}]}, config={'callbacks': [tool_logger]})
            final_text = state['messages'][-1].content
            if not isinstance(final_text, str):
                final_text = json.dumps(final_text, default=str)
            profile = llm.ask_structured(CurrentWorkspaceProfile, 'Convert the workspace investigation findings into the exact CurrentWorkspaceProfile schema. Pair each language with its own version in `language_details`, and leave any unconfirmed version as null.', final_text, model=llm.model_name('detection'))
            profile = _normalize_profile(profile)
        except Exception as exc:
            logger.write('LLM FALLBACK', f'{type(exc).__name__}: {exc}')
            profile = _fallback_inspect(root)
            profile.warnings.append(f'LLM agent fallback used ({type(exc).__name__}).')
    else:
        profile = _fallback_inspect(root)
    report = build_report(profile, ['MCP filesystem investigation + structured profile extraction'])
    logger.write('FINAL STRUCTURED PROFILE', profile.model_dump_json(indent=2))
    logger.close(report)
    return AgentResponse(profile=profile, detailed_report=report, session_id=logger.session_id, log_path=str(logger.path), tool_call_count=tool_logger.tool_call_count, available_tools=[t.name for t in tools], called_tools=tool_logger.called_tools or ['mcp-filesystem'])

def run_investigation(root: Path, logs_dir: Path, timeout: float | None=None) -> AgentResponse:
    return run_async(run_investigation_async(root, logs_dir), timeout=timeout)
