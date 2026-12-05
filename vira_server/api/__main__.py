"""Run the new VIRA Server API."""

from __future__ import annotations

import argparse

import uvicorn

from vira_server.api.app import create_app
from vira_server.platform.logging import configure_logging
from vira_server.platform.settings import load_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vira-server")
    parser.add_argument("--config", default=None)
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args(argv)
    settings = load_settings(args.config)
    configure_logging(settings.log_level, json_logs=settings.log_json)
    host = args.host or settings.api_host
    port = args.port or settings.api_port
    uvicorn.run(
        create_app(settings),
        host=host,
        port=port,
        log_level=settings.uvicorn_log_level.lower(),
        access_log=settings.access_log,
        proxy_headers=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
