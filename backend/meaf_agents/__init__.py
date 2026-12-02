"""MEAF agents, importable as plain Python functions."""
from meaf_agents.common.config import load_env
load_env()
__all__ = ['detect_workspace', 'discover_targets', 'pick_recipes']

def __getattr__(name: str):
    if name == 'detect_workspace':
        from meaf_agents.version_detection.service import detect_workspace
        return detect_workspace
    if name == 'discover_targets':
        from meaf_agents.target_advisor.advisor import discover_targets
        return discover_targets
    if name == 'pick_recipes':
        from meaf_agents.recipe_picker.service import pick_recipes
        return pick_recipes
    raise AttributeError(f"module 'meaf_agents' has no attribute {name!r}")
