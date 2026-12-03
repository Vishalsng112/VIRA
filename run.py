import asyncio
from contextlib import contextmanager
from loguru import logger
import sys
import signal
import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import uvicorn
from vira.api.kernel_host import KernelHost
from vira.api.app import create_app
from vira.identity.auth import auth, database
from vira.platform.observability.logging import configure_logging
from vira.security.auth_secret import resolve_auth_secret

# logger.remove()  # Remove default handler
# logger.add(
#     sys.stderr,
#     colorize=True,
#     format="<level>{level:<8}</level> | {name}:{function}:{line} - <level>{message}</level>"
# )


configure_logging()

# Initialize database tables before anything else
database.init_db()


class SignalAwareServer(uvicorn.Server):
    """Use the application's asyncio signal handlers instead of Uvicorn's."""

    @contextmanager
    def capture_signals(self):
        yield


async def main():
    kernel = KernelHost(config_path=os.getenv("VIRA_CONFIG", "config.yaml"))
    await kernel.boot()

    secret, source = resolve_auth_secret(kernel.config_manager)
    if source == "generated":
        logger.warning(
            "Generated a new session secret in data/auth_secret. "
            "Existing browser sessions will be signed out."
        )
    elif source == "ephemeral":
        logger.warning(
            "Could not write data/auth_secret. Using an ephemeral session secret; "
            "sessions will not survive a restart."
        )
    else:
        logger.info("Session secret loaded from {}", source)

    app = create_app(kernel)

    access_log = os.getenv("VIRA_ACCESS_LOG", "0").strip().lower() in {
        "1", "true", "yes", "on",
    }
    config = uvicorn.Config(
        app=app,
        host=os.getenv("VIRA_HOST", "0.0.0.0"),
        port=int(os.getenv("VIRA_PORT", "8000")),
        log_level=os.getenv("VIRA_UVICORN_LOG_LEVEL", "info"),
        access_log=access_log,
        proxy_headers=True,
        forwarded_allow_ips=os.getenv("VIRA_TRUSTED_PROXIES", "127.0.0.1"),
    )
    server = SignalAwareServer(config)
    loop = asyncio.get_running_loop()

    def handle_signal(signum: int) -> None:
        logger.info("Shutdown signal received")
        server.handle_exit(signum, None)

    loop.add_signal_handler(signal.SIGINT, handle_signal, signal.SIGINT)
    loop.add_signal_handler(signal.SIGTERM, handle_signal, signal.SIGTERM)

    try:
        await server.serve()
    finally:
        logger.info("Initiating shutdown...")
        await kernel.shutdown()
        logger.info("VIRA shutdown complete")

if __name__ == "__main__":
    asyncio.run(main())