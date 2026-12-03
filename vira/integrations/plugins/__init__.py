"""Plugins package: stable extension SDK plus the manager implementation."""
from vira.sdk.plugin_api import Plugin, PluginContext, PermissionDenied
from vira.sdk.plugin_manifest import PLUGIN_API_VERSION, PluginManifest, ManifestError

__all__ = [
    "Plugin", "PluginContext", "PermissionDenied",
    "PluginManifest", "ManifestError", "PLUGIN_API_VERSION",
]
