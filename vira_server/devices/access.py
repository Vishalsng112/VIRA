"""LAN, Tailscale and Cloudflare access endpoint providers."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess

from vira_server.devices.contracts import AccessEndpoint
from vira_server.platform.settings import ServerSettings


class LanAccessProvider:
    name = "lan"

    def __init__(self, settings: ServerSettings) -> None:
        self.settings = settings

    def describe(self) -> AccessEndpoint:
        if self.settings.public_base_url:
            url = self.settings.public_base_url.rstrip("/")
        else:
            host = _local_address()
            url = f"http://{host}:{self.settings.api_port}" if host else ""
        return AccessEndpoint(
            provider=self.name,
            available=bool(url),
            url=url,
            detail="reachable on the local network" if url else "no local address detected",
        )


class TailscaleAccessProvider:
    name = "tailscale"

    def __init__(self, settings: ServerSettings) -> None:
        self.settings = settings

    def describe(self) -> AccessEndpoint:
        binary = shutil.which("tailscale")
        if binary is None:
            return AccessEndpoint(
                provider=self.name,
                available=False,
                detail="tailscale binary not installed",
            )
        try:
            result = subprocess.run(
                [binary, "status", "--json"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return AccessEndpoint(
                provider=self.name,
                available=False,
                detail=f"tailscale status failed: {exc}",
            )
        if result.returncode != 0:
            return AccessEndpoint(
                provider=self.name,
                available=False,
                detail=result.stderr.strip() or "tailscale is not connected",
            )
        try:
            status = json.loads(result.stdout or "{}")
            addresses = status.get("Self", {}).get("TailscaleIPs", [])
        except (json.JSONDecodeError, AttributeError):
            addresses = []
        if not addresses:
            return AccessEndpoint(
                provider=self.name,
                available=False,
                detail="no tailscale address assigned",
            )
        url = f"http://{addresses[0]}:{self.settings.api_port}"
        return AccessEndpoint(
            provider=self.name,
            available=True,
            url=url,
            detail="reachable over the tailnet",
        )


class CloudflareAccessProvider:
    name = "cloudflare"

    def __init__(self, settings: ServerSettings) -> None:
        self.settings = settings

    def describe(self) -> AccessEndpoint:
        hostname = self.settings.cloudflare_tunnel_hostname.strip()
        if not hostname:
            return AccessEndpoint(
                provider=self.name,
                available=False,
                detail="cloudflare tunnel hostname is not configured",
            )
        return AccessEndpoint(
            provider=self.name,
            available=True,
            url=f"https://{hostname}".rstrip("/"),
            detail="reachable through the Cloudflare tunnel",
        )


class AccessProviderRegistry:
    def __init__(self, settings: ServerSettings) -> None:
        self.providers = (
            LanAccessProvider(settings),
            TailscaleAccessProvider(settings),
            CloudflareAccessProvider(settings),
        )

    def describe(self) -> list[AccessEndpoint]:
        return [provider.describe() for provider in self.providers]


def _local_address() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("10.255.255.255", 1))
            return probe.getsockname()[0]
    except OSError:
        return ""
