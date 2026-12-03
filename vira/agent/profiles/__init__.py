"""Agent profiles: built-in markdown definitions and the user profile catalog."""
from .catalog import catalog, delete_profile, profiles_dir, save_profile
from .loader import (
    AgentDefinition,
    agent_spec_from_record,
    definitions_version,
    load_definitions,
    merge_agent_sources,
    parse_definition,
    register_definition,
    selectable_profiles,
    unregister_definitions,
)

__all__ = [
    "AgentDefinition",
    "agent_spec_from_record",
    "catalog",
    "definitions_version",
    "delete_profile",
    "load_definitions",
    "merge_agent_sources",
    "parse_definition",
    "profiles_dir",
    "register_definition",
    "save_profile",
    "selectable_profiles",
    "unregister_definitions",
]
