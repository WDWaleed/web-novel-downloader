"""Launch the local service and print one JSON handshake line.

Rust generates ``WNDOWNLOADER_API_TOKEN`` with a CSPRNG, passes it in the child
environment, and reads the port from stdout. Logs and diagnostics go to stderr
so stdout contains exactly one machine-readable line.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import socket
import sys

import uvicorn
from fastapi import FastAPI

from service.wndownloader_service.config import ServiceConfig
from service.wndownloader_service.db import Database
from service.wndownloader_service.logging_setup import configure_logging
from service.wndownloader_service.main import create_app

logger = logging.getLogger(__name__)


def handshake_line(host: str, port: int, version: str) -> str:
    """Return the one-line stdout contract consumed by the Rust supervisor."""
    return json.dumps(
        {
            "event": "ready",
            "host": host,
            "port": port,
            "version": version,
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def create_server(
    config: ServiceConfig,
    app: FastAPI,
    *,
    host: str | None = None,
    port: int | None = None,
) -> tuple[uvicorn.Server, socket.socket, str, int]:
    """Bind a loopback socket now so the handshake can report the real port."""
    bind_host = host or config.host
    _require_loopback(bind_host)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((bind_host, config.port if port is None else port))
    actual_port = int(sock.getsockname()[1])
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=bind_host,
            port=actual_port,
            log_config=None,
            access_log=False,
            lifespan="on",
        )
    )
    app.state.server = server
    return server, sock, bind_host, actual_port


def main() -> int:
    """Run the service until shutdown or Ctrl+C."""
    config = ServiceConfig.from_env()
    configure_logging(config.log_dir)
    config.ensure_directories()
    database = Database(config.database_path)
    database.initialize()
    app = create_app(config, database=database)
    server, sock, host, port = create_server(config, app)
    if not config.api_token:
        logger.warning(
            "WNDOWNLOADER_API_TOKEN is not set; all routes except /api/health "
            "will return 401."
        )
    print(handshake_line(host, port, config.version), flush=True)
    try:
        server.run(sockets=[sock])
    finally:
        try:
            sock.close()
        except OSError:
            pass
        app.state.context.close()
    return 0


def _require_loopback(host: str) -> None:
    if host == "localhost":
        return
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ValueError(f"service host must be a loopback address: {host!r}") from exc
    if not address.is_loopback:
        raise ValueError(f"service host must be loopback-only: {host!r}")


if __name__ == "__main__":  # pragma: no cover - exercised through __main__
    sys.exit(main())
