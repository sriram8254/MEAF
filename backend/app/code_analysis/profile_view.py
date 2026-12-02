"""Turns the detection agent's CurrentWorkspaceProfile (dict) into key/value rows for the UI."""
from __future__ import annotations


def _join(v) -> str:
    return ", ".join(str(x) for x in v) if isinstance(v, list) else str(v)


def flatten_profile(profile: dict) -> list[dict]:
    rows: list[dict] = []

    def add(group: str, key: str, value):
        if value in (None, "", [], {}):
            return
        rows.append({"group": group, "key": key, "value": _join(value)})

    add("Overview", "project_name", profile.get("project_name"))
    add("Overview", "project_type", profile.get("project_type"))
    add("Language & build", "language", profile.get("language"))
    add("Language & build", "language_versions", profile.get("language_versions"))
    add("Language & build", "build_system", profile.get("build_system"))
    add("Language & build", "build_version", profile.get("build_version"))
    for t in profile.get("technologies") or []:
        name = t.get("name")
        if name:
            add("Technologies", name, t.get("version") or "version not detected")
    for key in ("runtimes", "packaging", "databases", "testing_frameworks", "deployment_platforms"):
        add("Runtime & platform", key, profile.get(key))
    deps = profile.get("dependencies") or []
    for d in deps:
        if d.get("name"):
            add("Dependencies", d["name"], d.get("version") or "version not detected")
    add("Notes", "unknowns", profile.get("unknowns"))
    add("Notes", "warnings", profile.get("warnings"))
    return rows


def detected_source_version(profile: dict) -> str | None:
    versions = profile.get("language_versions") or []
    return str(versions[0]) if versions else None
