"""Access providers for reachable server addresses."""
from vira.devices.access.provider import AccessEndpoint, AccessProvider, AccessResolution
from vira.devices.access.providers import (
    CloudflareProvider,
    CustomProvider,
    LanProvider,
    RequestProvider,
    TailscaleProvider,
)
from vira.devices.access.resolver import AccessResolver, access_status, resolve_access

__all__ = [
    "AccessEndpoint",
    "AccessProvider",
    "AccessResolution",
    "AccessResolver",
    "CloudflareProvider",
    "CustomProvider",
    "LanProvider",
    "RequestProvider",
    "TailscaleProvider",
    "access_status",
    "resolve_access",
]
