"""Load recipe YAML from GitHub blob, raw and Contents API URLs."""

from __future__ import annotations

import re
from urllib.parse import urlparse

import yaml

from app.recipe_store.repository import get_yaml


_BLOB = re.compile(
    r"^https://github\.com/([^/]+)/([^/]+)/blob/(.+)$"
)

_API_CONTENTS = re.compile(
    r"^/(?:repos/[^/]+/[^/]+|repositories/\d+)"
    r"/contents/.+\.(?:yml|yaml)$"
)


def to_raw_url(link: str) -> str:
    if not isinstance(link, str) or not link.strip():
        raise ValueError(
            "The recipe result did not include an artifact link."
        )

    link = link.strip()
    parsed = urlparse(link)

    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
    ):
        raise ValueError(
            "The artifact link must be an HTTPS GitHub URL."
        )

    match = _BLOB.match(link)

    if match:
        owner, repo, rest = match.groups()
        return (
            f"https://raw.githubusercontent.com/"
            f"{owner}/{repo}/{rest}"
        )

    if parsed.hostname == "raw.githubusercontent.com":
        return link

    if (
        parsed.hostname == "api.github.com"
        and _API_CONTENTS.fullmatch(parsed.path)
    ):
        return link

    raise ValueError(
        "Unsupported artifact link. Use a GitHub blob, raw "
        "or Contents API YAML URL."
    )


def fetch_text(link: str, timeout: int = 20) -> str:
    to_raw_url(link)
    return get_yaml(link)


def _entry(item) -> dict:
    if isinstance(item, str):
        return {
            "name": item,
            "options": None,
        }

    if isinstance(item, dict) and item:
        name, options = next(iter(item.items()))

        return {
            "name": str(name),
            "options": options or None,
        }

    return {
        "name": str(item),
        "options": None,
    }


def parse_recipes(
    yaml_text: str,
    recipe_id: str | None,
) -> dict:
    docs = [
        document
        for document in yaml.safe_load_all(yaml_text)
        if isinstance(document, dict)
    ]

    recipes = [
        document
        for document in docs
        if document.get("recipeList")
    ]

    if not recipes:
        raise ValueError(
            "No recipe with a recipeList was found "
            "in the YAML file."
        )

    top = next(
        (
            document
            for document in recipes
            if document.get("name") == recipe_id
        ),
        None,
    )

    if top is None and recipe_id:
        top = next(
            (
                document
                for document in recipes
                if str(document.get("name", "")).endswith(
                    recipe_id.split(".")[-1]
                )
            ),
            None,
        )

    if top is None:
        top = recipes[0]

    return {
        "name": top.get("name"),
        "display_name": top.get("displayName"),
        "description": (
            top.get("description") or ""
        ).strip() or None,
        "matched_recipe_id": top.get("name") == recipe_id,
        "recipes": [
            _entry(item)
            for item in top["recipeList"]
        ],
        "other_recipes_in_file": [
            document.get("name")
            for document in recipes
            if document is not top and document.get("name")
        ],
    }


def load_recipes(
    artifact_link: str,
    recipe_id: str | None,
) -> dict:
    return parse_recipes(
        fetch_text(artifact_link),
        recipe_id,
    )
