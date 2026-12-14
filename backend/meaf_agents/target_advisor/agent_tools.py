"""Ground-truth tools used by the Target Advisor Agent (Step 2) for Out-of-YAML discovery:

1. `lookup_technology_releases`: Queries endoflife.date / deps.dev / Packagist for real active
   versions, LTS flags, and EOL status.
2. `verify_recipe`: Queries GitHub's hosted MCP server under `org:openrewrite` to verify
   whether a real OpenRewrite migration recipe exists.
"""
from __future__ import annotations
from meaf_agents.common.key_steps import traced as _key_trace, detail as _key_detail
import json
import os
import re
from meaf_agents.common.aio import run_async
from meaf_agents.common.run_callbacks import ToolCallback
from meaf_agents.common.knowledge import Knowledge, load_knowledge
from meaf_agents.common.versions import less_than, parse_version
from meaf_agents.target_advisor.releases import Release, ReleaseCatalog, ReleaseInfo
_RECIPE_ID_RE = re.compile('name:\\s*(org\\.openrewrite\\.[A-Za-z0-9_.-]+)')

@_key_trace('releases')
def lookup_technology_releases(technology: str, ecosystem: str | None=None, current_version: str | None=None, *, releases: ReleaseCatalog | None=None, knowledge: Knowledge | None=None) -> tuple[ReleaseInfo | None, list[Release]]:
    """Return release info and newer supported lines (next step, newest LTS, newest)."""
    releases = releases or ReleaseCatalog()
    knowledge = knowledge or load_knowledge()
    if not releases.online:
        return (None, [])
    known = knowledge.component(technology, technology, ecosystem) if ecosystem else None
    product_slug = (known.product if known else None) or knowledge.product_for(technology)
    info: ReleaseInfo | None = None
    if product_slug:
        info = releases.product(product_slug)
    if info is None and ecosystem:
        info = releases.package(ecosystem, technology)
    if info is None:
        slug = releases.find_product(technology)
        if slug:
            info = releases.product(slug)
    if info is None:
        return (None, [])
    current = parse_version(current_version)
    pool = [r for r in info.releases if r.supported]
    if current:
        pool = [r for r in pool if less_than(current[:len(r.key)], r.key)]
    if not pool:
        return (info, [])
    picks = [pool[0], *[r for r in pool if r.lts][-1:], pool[-1]] if current else [*[r for r in pool if r.lts][-1:], pool[-1]]
    unique: dict[str, Release] = {r.line: r for r in picks}
    return (info, sorted(unique.values(), key=lambda r: r.key))

async def _verify_recipe_async(query: str, repo: str='rewrite-migrate-java') -> list[dict[str, str]]:
    token = os.getenv('GITHUB_PERSONAL_ACCESS_TOKEN')
    if not token:
        return []
    from langchain_mcp_adapters.client import MultiServerMCPClient
    from meaf_agents.recipe_picker.agent import GITHUB_MCP_URL, RECIPE_PATH
    config = {'url': GITHUB_MCP_URL, 'transport': 'streamable_http', 'headers': {'Authorization': f'Bearer {token}', 'X-MCP-Toolsets': 'repos', 'X-MCP-Readonly': 'true'}}
    client = MultiServerMCPClient({'github': config})
    tools = await client.get_tools()
    search_code = next((t for t in tools if getattr(t, 'name', None) == 'search_code'), None)
    if search_code is None:
        return []
    q = f'{query} repo:openrewrite/{repo} path:{RECIPE_PATH}'
    raw = await search_code.ainvoke({'query': q}, config={'callbacks': [ToolCallback()]})
    text = raw if isinstance(raw, str) else json.dumps(raw, default=str)
    found: list[dict[str, str]] = []
    for m in _RECIPE_ID_RE.finditer(text):
        rid = m.group(1)
        if not any((x['recipe_id'] == rid for x in found)):
            found.append({'recipe_id': rid, 'repo': repo})
    return found

@_key_trace('recipes')
def verify_recipe(query: str, repo: str='rewrite-migrate-java') -> list[dict[str, str]]:
    """Check GitHub MCP for OpenRewrite recipe matches."""
    try:
        return run_async(_verify_recipe_async(query, repo), timeout=20)
    except Exception:
        _key_detail("RECIPE_LOOKUP_UNAVAILABLE", {"query": query})
        return []
