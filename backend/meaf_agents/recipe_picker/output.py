"""Parse recipe-picker replies from strings or lists of text blocks."""

from __future__ import annotations

import json
from typing import Any


def content_to_text(content: Any) -> str:
    """Read visible text from the model response."""
    if isinstance(content, str):
        return content

    if isinstance(content, (list, tuple)):
        return "".join(content_to_text(block) for block in content)

    if isinstance(content, dict):
        if content.get("type") in (None, "text", "output_text"):
            text = content.get("text")

            if isinstance(text, str):
                return text

        return ""

    return ""


def parse_agent_output(raw_content: Any) -> dict[str, Any]:
    """Convert the response into the expected recipe result."""
    raw_text = content_to_text(raw_content)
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
