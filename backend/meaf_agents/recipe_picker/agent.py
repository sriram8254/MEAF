"""
MEAF — OpenRewrite Recipe Research Agent (GitHub MCP edition)
---------------------------------------------------------------
Uses GitHub's OFFICIAL, HOSTED remote MCP server (no Docker/Node needed)
to research which real OpenRewrite migration recipe(s) fit a given
CurrentWorkspaceProfile -> target migration, by reading directly from
the openrewrite/* GitHub repos rather than Moderne's Code Genome server.

Why GitHub MCP instead of Code Genome:
  - No OAuth flow / Moderne account required — just a GitHub PAT.
  - OpenRewrite's declarative recipes are plain YAML files checked into
    public repos under a fixed, predictable path:
        src/main/resources/META-INF/rewrite/
    so artifact discovery uses two read-only search steps:
    search_repositories (to discover openrewrite/* repos) and search_code
    (to locate the relevant YAML artifact path).

Requirements: see backend/requirements.txt

Environment (.env or exported):
    MISTRAL_API_KEY               - required
    GITHUB_PERSONAL_ACCESS_TOKEN  - required. A fine-grained PAT scoped to
                                     "Public Repositories (read-only)" is
                                     enough — this agent never writes.

Usage (as a function - what the backend does):
    from meaf_agents import pick_recipes
    result = pick_recipes(profile_dict, target)

Usage (standalone CLI, from backend/):
    python -m meaf_agents.recipe_picker.agent --input sample_input.json --output result.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from typing import Any

from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.prebuilt import create_react_agent

from meaf_agents.common.aio import run_async
from meaf_agents.common.config import load_env
from meaf_agents.common.run_callbacks import ToolCallback
from meaf_agents.common.llm import get_chat_model
from meaf_agents.target_advisor.models import MigrationTarget
from meaf_agents.version_detection.models import CurrentWorkspaceProfile


# GitHub's official hosted remote MCP server — no local Docker/Node needed.
GITHUB_MCP_URL = os.getenv("MEAF_GITHUB_MCP_URL", "https://api.githubcopilot.com/mcp/")  # override for tests / GHES

RECIPE_PATH = "src/main/resources/META-INF/rewrite/"

_PRUNABLE_TOOL_NAMES = {"search_repositories"}

_PRUNE_PLACEHOLDER = (
    "[Result omitted after use — already acted on in an earlier step.]"
)


def _prune_old_tool_messages(state: dict) -> dict:
    """pre_model_hook: before each LLM call, replace older tool results
    (from _PRUNABLE_TOOL_NAMES) with a short placeholder, UNLESS they are
    the most recent message — the newest tool result is always left full,
    since the model hasn't had a turn to read it yet.
    """
    messages = state["messages"]
    if not messages:
        return {}

    # print(f"Pruning old tool messages (keeping only the most recent) from {len(messages)} messages...")
    # print(f"{messages}")

    last_index = len(messages) - 1
    trimmed = []
    for i, msg in enumerate(messages):
        if (
            isinstance(msg, ToolMessage)
            and i != last_index
            and getattr(msg, "name", None) in _PRUNABLE_TOOL_NAMES
        ):
            msg = msg.model_copy(update={"content": _PRUNE_PLACEHOLDER})
        trimmed.append(msg)

    return {"llm_input_messages": trimmed}


def _build_system_prompt(source_language: str) -> str:
    """Build the discovery prompt for the OpenRewrite artifact and recipes."""
    return f"""You are a migration-artifact research assistant for an enterprise modernization pipeline (MEAF). You are given:
  1. A CurrentWorkspaceProfile describing the CURRENT state of a codebase.
  2. A target technology/version for the migration.

The target can be a language runtime version, a framework or library upgrade, a
test framework, a Jakarta/Java EE move, etc. - whatever the user chose. Your job is
to identify the most relevant OpenRewrite YAML artifact and the recipe(s) supported
by the GitHub search evidence. Do not invent any recipe,
repository, path, or link.

The workspace's primary source language is: {source_language}

STRICT DISCOVERY STRATEGY:
  1. FIRST call search_repositories with:
       org:openrewrite
     Use a high perPage value (for example 100). Discover the actual
     repositories currently returned by GitHub. Never guess or hardcode a
     repository name. If total_count is greater than the number returned,
     retrieve the next page(s) before choosing a repository.

  2. From ONLY the repositories returned by step 1, identify the repository
     most relevant to the source language, current technology/framework, and
     target technology/version.

  3. Call search_code against that confirmed repository. Restrict the search
     to YAML files under:
       {RECIPE_PATH}
     Use the migration context, with the target technology/version as a primary
     search term, plus relevant source/framework/target terms. If the target
     carries search hints, a repository hint or a recipe-name hint, use them as
     extra search terms - they are HINTS ONLY and must still be confirmed by
     actual search_code / search_repositories output. The purpose is to
     find the actual YAML artifact path and evidence from the YAML content.

  4. Use ONLY information actually returned by search_code. From those
     results, identify:
       - the YAML artifact path
       - the recipe name/id if it is present in the returned YAML content
       - the GitHub URL if it is present in the returned search result
       - evidence that explains why it matches this migration

  5. DO NOT call get_file_contents. This step is discovery/search only.

  6. If search_code does not expose enough evidence to identify a recipe_id
     reliably, do not invent one. Return null for that field and explain the
     limitation in notes/reason.

Rules:
  - Read-only discovery only.
  - Do not execute a migration.
  - Do not invent repository names, artifact paths, recipe IDs, or links.
  - recipe_id must come from the actual search_code result content.
  - artifact_link must come from the actual search_code result when available.
  - artifact_path must come from the actual search_code result.
  - If multiple recipes are directly supported by the search result, list
    them separately.
  - Do not fetch the YAML file itself with get_file_contents.

Artifact selection rules:
- Return one artifact entry per unique artifact_path.
- Do not return individual nested recipes from the YAML as separate artifacts.
- If multiple recipe names are found in the same YAML file, treat them as components of that single artifact.
- Use the top-level migration recipe as recipe_id when identifiable.
- Never invent or rename a recipe_id; copy it exactly from the search evidence.
- if one candidate recipe's description states it already includes another candidate's full functionality, report only the more specific/narrower one, and only mention the superset in notes as an optional broader alternative.

Match quality (field "match"): be strict and honest about how well the artifact fits the TARGET.
  - exact   = the recipe performs the requested migration: same technology AND the requested target
              version/level.
  - partial = it covers only part of it (for example a namespace rename but not the version bump) or
              moves to a different version than requested.
  - related = same area only.
  Never use confidence "high" unless match is "exact". If nothing fits the target, return an empty
  artifacts list and explain in notes rather than returning an unrelated recipe.

Respond with ONLY this JSON shape and no markdown:
  {{
    "artifacts": [
      {{
        "recipe_id": "<recipe id from search evidence, or null>",
        "artifact_path": "<exact YAML path from search evidence>",
        "artifact_link": "<GitHub URL from search evidence, or null>",
        "reason": "<evidence-grounded reason this artifact/recipe matches>",
        "match": "<exact | partial | related>",
        "confidence": "<high | medium | low>"
      }}
    ],
    "notes": "<caveats, ambiguity, or missing search evidence>"
  }}
"""


def _summarize_profile_for_prompt(profile: CurrentWorkspaceProfile) -> dict[str, Any]:
    """Pull only the fields relevant to migration-artifact selection."""
    return {
        "project_name": profile.project_name,
        "project_type": profile.project_type,
        "language": profile.language,
        "language_versions": profile.language_versions,
        "build_system": profile.build_system,
        "build_version": profile.build_version,
        "technologies": [
            {"name": t.name, "version": t.version, "type": t.type}
            for t in profile.technologies
        ],
        "dependencies": [
            {
                "name": d.name,
                "version": d.version,
                "ecosystem": d.ecosystem,
                "scope": d.scope,
            }
            for d in profile.dependencies
        ],
        "modules": [
            {"name": m.name, "type": m.type, "technologies": m.technologies}
            for m in profile.modules
        ],
        "packaging": profile.packaging,
        "runtimes": profile.runtimes,
        "databases": profile.databases,
        "testing_frameworks": profile.testing_frameworks,
        "deployment_platforms": profile.deployment_platforms,
        "unknowns": profile.unknowns,
        "warnings": profile.warnings,
    }


def _describe_target(target: MigrationTarget) -> str:
    lines = [f"TARGET: {target.technology} {target.to_version or ''}".rstrip()]
    if target.category and target.category != "Custom":
        lines.append(f"Category: {target.category}")
    if target.from_version:
        lines.append(f"Detected current version of this technology: {target.from_version}")
    if target.description:
        lines.append(f"User-facing description: {target.description}")
    if target.repo_hint:
        lines.append(f"Repository hint (verify it appears in search_repositories output): {target.repo_hint}")
    if target.recipe_hint:
        lines.append(f"Recipe-name hint (verify in search_code output): {target.recipe_hint}")
    if target.search_hints:
        lines.append("Search hints: " + ", ".join(target.search_hints))
    return "\n".join(lines)


def load_input(path: str) -> tuple[CurrentWorkspaceProfile, MigrationTarget]:
    """Load a workspace-profile JSON file from disk.

    Accepts either bare CurrentWorkspaceProfile fields at the top level,
    or an AgentResponse-shaped file with a "profile" key — plus
    target_technology / target_version at the top level either way
    (these are turned into a custom MigrationTarget).
    """
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    try:
        target_technology = raw.pop("target_technology")
        target_version = raw.pop("target_version")
    except KeyError as exc:
        raise ValueError(
            f"Input JSON is missing required key {exc}. "
            "Both 'target_technology' and 'target_version' must be present "
            "at the top level."
        ) from exc

    profile_data = raw["profile"] if "profile" in raw else raw
    profile = CurrentWorkspaceProfile(**profile_data)
    return profile, MigrationTarget.custom(target_technology, target_version)


def _parse_agent_output(raw_content: Any) -> dict[str, Any]:
    """Parse plain text or a list of model response text blocks."""

    def to_text(value: Any) -> str:
        if isinstance(value, str):
            return value

        if isinstance(value, (list, tuple)):
            return "".join(to_text(part) for part in value)

        if isinstance(value, dict):
            if value.get("type") in (None, "text", "output_text"):
                text_value = value.get("text")

                if isinstance(text_value, str):
                    return text_value

        return ""

    raw_text = to_text(raw_content)
    text = raw_text.strip()

    if text.startswith("```"):
        text = text.strip("`")

        if text.lower().startswith("json"):
            text = text[4:]

        text = text.strip()

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {
            "artifacts": [],
            "notes": (
                "Agent did not return valid JSON. "
                "Treat this answer as unverified: " + raw_text
            ),
        }

    if not isinstance(data, dict):
        return {
            "artifacts": [],
            "notes": (
                "Agent returned JSON without the required object shape; "
                "no recipes were accepted."
            ),
        }

    artifacts = data.get("artifacts", [])

    if not isinstance(artifacts, list):
        artifacts = []

    normalized = []

    for item in artifacts:
        if not isinstance(item, dict):
            continue

        normalized.append({
            "recipe_id": item.get("recipe_id"),
            "artifact_path": item.get("artifact_path"),
            "artifact_link": item.get("artifact_link"),
            "reason": item.get("reason"),
            "match": (
                item.get("match")
                if item.get("match") in ("exact", "partial", "related")
                else None
            ),
            "confidence": item.get("confidence"),
        })

    return {
        "artifacts": normalized,
        "notes": data.get("notes", ""),
    }

def _github_server_config() -> dict[str, Any]:
    """Build the MCP server config for GitHub's hosted remote server.

    - Authorization: Bearer <PAT> — GitHub's remote server explicitly
      supports PAT auth (no OAuth flow required) per their own docs.
    - X-MCP-Toolsets: repos — restricts the agent's tool list to only
      repo-related tools (get_file_contents, search_code,
      search_repositories, list_branches, etc.) instead of the full
      ~50+ tool surface (issues, PRs, actions, security, etc.). Less
      noise for the agent, fewer irrelevant tools to pick from.
    - X-MCP-Readonly: true — hard-blocks any write-capable tool at the
      server level, as a safety net beyond just prompting.
    """
    token = os.environ["GITHUB_PERSONAL_ACCESS_TOKEN"]
    return {
        "url": GITHUB_MCP_URL,
        "transport": "streamable_http",
        "headers": {
            "Authorization": f"Bearer {token}",
            "X-MCP-Toolsets": "repos",
            "X-MCP-Readonly": "true",
        },
    }


def _sum_token_usage(messages: list[Any]) -> dict[str, int]:
    """Sum token usage across every AIMessage in the run.

    The ReAct loop calls the LLM multiple times (once per reasoning/
    tool-call step), so the final message alone under-reports usage —
    this adds up usage_metadata from all of them for the true total.
    """
    totals = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    llm_call_count = 0
    for msg in messages:
        if isinstance(msg, AIMessage):
            usage = getattr(msg, "usage_metadata", None)
            if usage:
                llm_call_count += 1
                totals["input_tokens"] += usage.get("input_tokens", 0) or 0
                totals["output_tokens"] += usage.get("output_tokens", 0) or 0
                totals["total_tokens"] += usage.get("total_tokens", 0) or 0
    totals["llm_calls"] = llm_call_count
    return totals


def _get_token_estimator():
    """Return (function text -> estimated token count, using_tiktoken). Uses tiktoken when it works, otherwise a
    chars/4 heuristic. tiktoken downloads its vocabulary on first use, which fails behind a restrictive
    proxy or offline - that must never break a recipe search, so ANY failure falls back to the heuristic.
    Only used for ToolMessage results (no real usage_metadata), so the number is always an estimate.
    """
    try:
        import tiktoken

        enc = tiktoken.get_encoding("cl100k_base")
        return (lambda text: len(enc.encode(text))), True
    except Exception:  # noqa: BLE001 - ImportError, network errors, corrupt cache ...
        return (lambda text: max(1, len(text) // 4)), False


def _build_tools_markdown(
    tools: list[Any],
    messages: list[Any],
    *,
    target_technology: str,
    target_version: str,
    elapsed_seconds: float,
    token_usage: dict[str, int],
) -> str:
    """Build a step-by-step Markdown report covering every step of the
    run in chronological order: each LLM call (with its real, billed
    input/output/total tokens from usage_metadata) interleaved with each
    tool call it made (with its arguments, output, and an ESTIMATED token
    count for that specific tool result, since tool results aren't LLM
    calls and carry no real usage_metadata of their own).
    """
    estimate_tokens, using_tiktoken = _get_token_estimator()

    lines: list[str] = []
    lines.append("# Tool Usage Report")
    lines.append("")
    lines.append(f"- **Target:** {target_technology} {target_version}")
    lines.append(f"- **Total elapsed:** {elapsed_seconds}s")
    lines.append(f"- **LLM calls made:** {token_usage.get('llm_calls', 0)}")
    lines.append(f"- **Input tokens (billed, summed across all LLM calls):** {token_usage.get('input_tokens', 0)}")
    lines.append(f"- **Output tokens (billed, summed across all LLM calls):** {token_usage.get('output_tokens', 0)}")
    lines.append(f"- **Total tokens (billed):** {token_usage.get('total_tokens', 0)}")
    lines.append(
        "- **Tool-result token counts below are "
        + ("estimated via tiktoken (cl100k_base)" if using_tiktoken else "a rough chars/4 estimate — install `tiktoken` for a more accurate count")
        + ", not billed figures — Mistral only reports real usage for LLM calls, not for MCP tool results.**"
    )
    lines.append("")

    lines.append("## Tools available at start (from `tools` variable)")
    lines.append("")
    if not tools:
        lines.append("_No tools were loaded._")
    for t in tools:
        name = getattr(t, "name", "unknown")
        desc = (getattr(t, "description", "") or "").strip().replace("\n", " ")
        lines.append(f"- **`{name}`** — {desc}")
    lines.append("")

    # Map tool_call_id -> (tool name, arguments) from AIMessage.tool_calls,
    # so we can pair each ToolMessage's output with what was actually asked.
    call_lookup: dict[str, dict[str, Any]] = {}
    for msg in messages:
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            for call in msg.tool_calls:
                call_lookup[call["id"]] = {
                    "name": call.get("name", "unknown"),
                    "args": call.get("args", {}),
                }

    lines.append("## Step-by-step run (chronological)")
    lines.append("")

    step_number = 0
    llm_call_number = 0
    tool_call_number = 0
    running_billed_input = 0
    running_billed_output = 0

    for msg in messages:
        if isinstance(msg, AIMessage):
            usage = getattr(msg, "usage_metadata", None) or {}
            input_tok = usage.get("input_tokens", 0) or 0
            output_tok = usage.get("output_tokens", 0) or 0
            total_tok = usage.get("total_tokens", input_tok + output_tok)
            running_billed_input += input_tok
            running_billed_output += output_tok

            step_number += 1
            llm_call_number += 1
            lines.append(f"### Step {step_number} — LLM call #{llm_call_number}")
            lines.append("")
            lines.append(f"- **Input tokens (this call):** {input_tok}")
            lines.append(f"- **Output tokens (this call):** {output_tok}")
            lines.append(f"- **Total tokens (this call):** {total_tok}")
            lines.append(
                f"- **Running total so far:** {running_billed_input} input / "
                f"{running_billed_output} output "
                f"({running_billed_input + running_billed_output} total)"
            )

            tool_calls = getattr(msg, "tool_calls", None) or []
            if tool_calls:
                requested = ", ".join(f"`{c.get('name', 'unknown')}`" for c in tool_calls)
                lines.append(f"- **Decision:** requested tool call(s): {requested}")
            else:
                content_preview = msg.content if isinstance(msg.content, str) else json.dumps(msg.content)
                lines.append("- **Decision:** produced final answer (no further tool calls)")
                lines.append("")
                lines.append("**Final answer content:**")
                lines.append("```json")
                lines.append(content_preview)
                lines.append("```")
            lines.append("")

        elif isinstance(msg, ToolMessage):
            call_id = getattr(msg, "tool_call_id", None)
            meta = call_lookup.get(call_id, {"name": getattr(msg, "name", "unknown"), "args": {}})
            output_text = msg.content if isinstance(msg.content, str) else json.dumps(msg.content, indent=2)
            est_tokens = estimate_tokens(output_text)

            step_number += 1
            tool_call_number += 1
            lines.append(f"### Step {step_number} — Tool result #{tool_call_number}: `{meta['name']}`")
            lines.append("")
            lines.append("**Arguments:**")
            lines.append("```json")
            lines.append(json.dumps(meta["args"], indent=2))
            lines.append("```")
            lines.append("")
            lines.append(f"**Estimated tokens in this result:** ~{est_tokens}")
            lines.append("")
            lines.append("**Output:**")
            lines.append("```")
            lines.append(output_text)
            lines.append("```")
            lines.append("")

    if step_number == 0:
        lines.append("_No steps recorded._")
        lines.append("")

    return "\n".join(lines)


# Fields kept per repo from search_repositories results. Everything else
# returned by GitHub is dropped before the result enters the agent's
# conversation history. Because the ReAct loop resends the full history on
# every subsequent LLM call, trimming this large tool result has an outsized
# effect on total token usage.
_SEARCH_REPOSITORIES_KEEP_FIELDS = (
    "id",
    "name",
    "full_name",
    "description",
    "language",
    "html_url",
)


def _trim_repo_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        key: item.get(key)
        for key in _SEARCH_REPOSITORIES_KEEP_FIELDS
        if key in item
    }


def _trim_search_repositories_result(raw_content: Any) -> Any:
    """Trim search_repositories output to only the fields needed by the LLM.

    GitHub MCP/langchain_mcp_adapters may return nested structures such as:
        [
          [
            {"type": "text", "text": "{...JSON...}"}
          ],
          None
        ]

    This function recursively processes those containers so the large GitHub
    repository payload is actually reduced before the ReAct agent sees it.
    """

    def _trim_json_text(text: str) -> str:
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            return text

        if not isinstance(data, dict):
            return text

        items = data.get("items")
        if isinstance(items, list):
            data["items"] = [
                _trim_repo_item(item) if isinstance(item, dict) else item
                for item in items
            ]

        return json.dumps(data, separators=(",", ":"))

    if isinstance(raw_content, str):
        return _trim_json_text(raw_content)

    # langchain-mcp-adapters returns (content, artifact) TUPLES for content_and_artifact tools; older
    # versions returned lists. Handle both, or the trimming silently does nothing.
    if isinstance(raw_content, tuple):
        return tuple(_trim_search_repositories_result(x) for x in raw_content)

    if isinstance(raw_content, list):
        trimmed = []
        for item in raw_content:
            if isinstance(item, str):
                trimmed.append(_trim_json_text(item))
            elif isinstance(item, dict):
                if item.get("type") == "text" and isinstance(item.get("text"), str):
                    trimmed.append({
                        **item,
                        "text": _trim_json_text(item["text"]),
                    })
                else:
                    trimmed.append(item)
            elif isinstance(item, list):
                trimmed.append(_trim_search_repositories_result(item))
            else:
                trimmed.append(item)
        return trimmed

    return raw_content


def _wrap_search_repositories_tool(tools: list[Any]) -> None:
    """Mutates the search_repositories tool in-place so its result is
    trimmed via _trim_search_repositories_result before the agent sees it.
    No-op if the tool isn't present in this run's tool list.
    """
    for tool in tools:
        if getattr(tool, "name", None) != "search_repositories":
            continue

        original_coroutine = tool.coroutine

        async def _trimmed_coroutine(*args, _original=original_coroutine, **kwargs):
            result = await _original(*args, **kwargs)
            return _trim_search_repositories_result(result)

        tool.coroutine = _trimmed_coroutine
        # Some langchain_mcp_adapters versions also set a sync `func` that
        # delegates to the same underlying call — leave it alone; the
        # ReAct agent here always calls tools via the async path.
        break


def _select_discovery_tools(tools: list[Any]) -> list[Any]:
    """Keep only the two tools needed for artifact-path discovery."""
    allowed = {"search_repositories", "search_code"}
    selected = [t for t in tools if getattr(t, "name", None) in allowed]
    missing = allowed - {getattr(t, "name", None) for t in selected}
    if missing:
        raise RuntimeError(
            "Required GitHub MCP discovery tool(s) are unavailable: "
            + ", ".join(sorted(missing))
        )
    return selected


async def recommend_migration_artifact(
    profile: CurrentWorkspaceProfile,
    target: MigrationTarget,
) -> tuple[dict[str, Any], list[Any], list[Any]]:
    if not os.environ.get("MISTRAL_API_KEY"):
        raise RuntimeError(
            "MISTRAL_API_KEY is not set. Put it in backend/.env."
        )
    if not os.environ.get("GITHUB_PERSONAL_ACCESS_TOKEN"):
        raise RuntimeError(
            "GITHUB_PERSONAL_ACCESS_TOKEN is not set. Create a fine-grained "
            "PAT (Public Repositories, read-only is enough) at "
            "https://github.com/settings/personal-access-tokens and put it "
            "in your .env file."
        )

    client = MultiServerMCPClient({"github": _github_server_config()})

    try:
        tools = await client.get_tools()
    except Exception as exc:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        raise RuntimeError(
            "Failed to connect to / list tools from the GitHub MCP server "
            f"at {GITHUB_MCP_URL}. Check that GITHUB_PERSONAL_ACCESS_TOKEN "
            f"is valid and not expired. Original error: {exc}"
        ) from exc

    tools = _select_discovery_tools(tools)
    _wrap_search_repositories_tool(tools)

    model = get_chat_model()

    # Take the profile's first declared language as the primary source
    # language for scoping the first search_repositories call. Falls back
    # to "Java" (this agent's usual domain) if the profile didn't state one.
    source_language = profile.language[0] if profile.language else "Java"

    agent = create_react_agent(
        model, tools, prompt=_build_system_prompt(source_language),
        pre_model_hook=_prune_old_tool_messages,
    )

    profile_summary = _summarize_profile_for_prompt(profile)
    user_message = (
        f"CURRENT WORKSPACE PROFILE:\n{json.dumps(profile_summary, indent=2)}\n\n"
        f"{_describe_target(target)}\n\n"
        "Find the relevant OpenRewrite YAML artifact and recipe evidence. "
        "Follow the strict discovery strategy exactly and return the requested JSON shape."
    )

    result = await agent.ainvoke(
        {"messages": [{"role": "user", "content": user_message}]},
        config={"callbacks": [ToolCallback()]},
    )

    messages = result["messages"]
    final_message = messages[-1]
    return _parse_agent_output(final_message.content), tools, messages


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Discover the OpenRewrite YAML artifact path for a workspace profile, "
            "using GitHub's hosted MCP server + a Mistral agent."
        )
    )
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--tools-log",
        required=False,
        default=None,
        help=(
            "Path to write a separate Markdown report of the tools "
            "available and every tool call made. Defaults to the --output "
            "path with '_tools.md' appended (e.g. result.json -> "
            "result_tools.md)."
        ),
    )
    args = parser.parse_args()

    tools_log_path = args.tools_log
    if tools_log_path is None:
        base, _ext = os.path.splitext(args.output)
        tools_log_path = f"{base}_tools.md"

    load_env()

    try:
        profile, target = load_input(args.input)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(1)

    start_time = time.monotonic()
    try:
        output, tools, messages = asyncio.run(
            recommend_migration_artifact(profile=profile, target=target)
        )
    except RuntimeError as exc:
        elapsed_seconds = round(time.monotonic() - start_time, 2)
        print(
            json.dumps({"error": str(exc), "elapsed_seconds": elapsed_seconds}),
            file=sys.stderr,
        )
        sys.exit(1)
    elapsed_seconds = round(time.monotonic() - start_time, 2)
    token_usage = _sum_token_usage(messages)

    # Put timing and token usage first in the output for visibility.
    output = {
        "elapsed_seconds": elapsed_seconds,
        "token_usage": token_usage,
        **output,
    }

    rendered = json.dumps(output, indent=2)

    with open(args.output, "w", encoding="utf-8") as f:
        f.write(rendered)

    tools_markdown = _build_tools_markdown(
        tools,
        messages,
        target_technology=target.technology,
        target_version=target.to_version or "",
        elapsed_seconds=elapsed_seconds,
        token_usage=token_usage,
    )
    with open(tools_log_path, "w", encoding="utf-8") as f:
        f.write(tools_markdown)

    print(f"Wrote result to {args.output}")
    print(f"Wrote tool usage report to {tools_log_path}")
    print(rendered)


if __name__ == "__main__":
    main()
