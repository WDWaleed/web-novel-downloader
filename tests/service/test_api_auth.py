"""Auth, CORS, shutdown, request-ID, and handshake tests."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn

from service.wndownloader_service import __version__
from service.wndownloader_service.api.errors import error_body
from service.wndownloader_service.config import (
    DATA_DIR_ENV,
    DEV_ENV,
    LOG_DIR_ENV,
    PORT_ENV,
    TOKEN_ENV,
    ServiceConfig,
)
from service.wndownloader_service.core.errors import FilesystemError
from service.wndownloader_service.logging_setup import RedactionFilter, configure_logging
from service.wndownloader_service.main import create_app
from service.wndownloader_service.run_service import (
    _require_loopback,
    create_server,
    handshake_line,
    main,
)

TOKEN = "test-token-with-enough-entropy"


def request(
    app,
    method: str,
    path: str,
    *,
    token: str | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        request_headers = dict(headers or {})
        if token is not None:
            request_headers["Authorization"] = f"Bearer {token}"
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            return await client.request(method, path, headers=request_headers)

    return asyncio.run(send())


class ApiTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)

    def config(self, *, dev: bool = False, token: str | None = TOKEN) -> ServiceConfig:
        return ServiceConfig.from_env(
            {
                DATA_DIR_ENV: str(self.temp_dir / "data"),
                LOG_DIR_ENV: str(self.temp_dir / "logs"),
                TOKEN_ENV: token or "",
                DEV_ENV: "1" if dev else "0",
            }
        )


class AuthenticationTests(ApiTestBase):
    def test_health_is_available_without_a_token(self) -> None:
        app = create_app(self.config())

        response = request(app, "GET", "/api/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_missing_and_invalid_tokens_return_401(self) -> None:
        app = create_app(self.config())

        missing = request(app, "GET", "/api/library")
        invalid = request(app, "GET", "/api/library", token="wrong")

        for response in (missing, invalid):
            self.assertEqual(response.status_code, 401)
            self.assertEqual(
                response.json(),
                error_body(
                    "validation_error", "missing or invalid bearer token."
                ),
            )
            self.assertEqual(response.headers["www-authenticate"], "Bearer")

    def test_valid_token_reaches_the_route_layer(self) -> None:
        app = create_app(self.config())

        response = request(app, "GET", "/api/library", token=TOKEN)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], 0)
        self.assertEqual(response.json()["items"], [])

    def test_no_configured_token_rejects_every_non_health_route(self) -> None:
        app = create_app(self.config(token=None))

        response = request(app, "GET", "/api/library", token="anything")

        self.assertEqual(response.status_code, 401)


class CorsTests(ApiTestBase):
    def _preflight(self, app, origin: str) -> httpx.Response:
        return request(
            app,
            "OPTIONS",
            "/api/library",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
            },
        )

    def test_tauri_origins_are_allowed(self) -> None:
        app = create_app(self.config())

        for origin in ("tauri://localhost", "http://tauri.localhost"):
            response = self._preflight(app, origin)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.headers["access-control-allow-origin"], origin
            )

    def test_vite_origin_requires_explicit_dev_mode(self) -> None:
        production = create_app(self.config())
        development = create_app(self.config(dev=True))

        rejected = self._preflight(production, "http://localhost:1420")
        allowed = self._preflight(development, "http://localhost:1420")

        self.assertEqual(rejected.status_code, 400)
        self.assertNotIn("access-control-allow-origin", rejected.headers)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(
            allowed.headers["access-control-allow-origin"],
            "http://localhost:1420",
        )

    def test_unknown_origin_is_not_allowed(self) -> None:
        app = create_app(self.config())

        response = self._preflight(app, "http://evil.example")

        self.assertEqual(response.status_code, 400)
        self.assertNotIn("access-control-allow-origin", response.headers)


class ShutdownTests(ApiTestBase):
    def test_shutdown_requires_a_token_and_sets_the_event(self) -> None:
        app = create_app(self.config())

        denied = request(app, "POST", "/api/system/shutdown")

        self.assertEqual(denied.status_code, 401)
        self.assertFalse(app.state.shutdown_event.is_set())

        accepted = request(app, "POST", "/api/system/shutdown", token=TOKEN)

        self.assertEqual(accepted.status_code, 202)
        self.assertEqual(accepted.json(), {"status": "shutting_down"})
        self.assertTrue(app.state.shutdown_event.is_set())


class RequestAndErrorTests(ApiTestBase):
    def test_request_id_is_echoed_or_generated(self) -> None:
        app = create_app(self.config())

        supplied = request(
            app, "GET", "/api/health", headers={"X-Request-ID": "request-123"}
        )
        generated = request(app, "GET", "/api/health")

        self.assertEqual(supplied.headers["x-request-id"], "request-123")
        self.assertTrue(generated.headers["x-request-id"])

    def test_service_errors_use_the_stable_envelope(self) -> None:
        app = create_app(self.config())

        @app.get("/api/boom")
        def boom() -> None:
            raise FilesystemError("disk is unavailable", retryable=True)

        response = request(app, "GET", "/api/boom", token=TOKEN)

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["code"], "filesystem_error")
        self.assertTrue(response.json()["retryable"])

    def test_validation_errors_use_the_stable_envelope(self) -> None:
        app = create_app(self.config())

        @app.get("/api/validate")
        def validate(limit: int) -> dict[str, int]:
            return {"limit": limit}

        response = request(app, "GET", "/api/validate?limit=no", token=TOKEN)

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["code"], "validation_error")
        self.assertIn("details", response.json())


class HandshakeTests(ApiTestBase):
    def test_handshake_line_is_one_json_object_without_the_token(self) -> None:
        line = handshake_line("127.0.0.1", 54321, __version__)

        self.assertNotIn("\n", line)
        payload = json.loads(line)
        self.assertEqual(payload["event"], "ready")
        self.assertEqual(payload["port"], 54321)
        self.assertEqual(payload["version"], __version__)
        self.assertNotIn(TOKEN, line)

    def test_create_server_binds_an_ephemeral_loopback_port(self) -> None:
        config = self.config()
        app = create_app(config)

        server, sock, host, port = create_server(config, app)

        try:
            self.assertEqual(host, "127.0.0.1")
            self.assertGreater(port, 0)
            self.assertIs(app.state.server, server)
            self.assertEqual(sock.getsockname()[1], port)
        finally:
            sock.close()

    def test_launcher_prints_exactly_one_handshake_line(self) -> None:
        environment = {
            DATA_DIR_ENV: str(self.temp_dir / "launcher-data"),
            LOG_DIR_ENV: str(self.temp_dir / "launcher-logs"),
            TOKEN_ENV: TOKEN,
            PORT_ENV: "0",
        }
        stdout = io.StringIO()
        with (
            patch.dict(os.environ, environment),
            patch.object(uvicorn.Server, "run", return_value=None) as run,
            redirect_stdout(stdout),
        ):
            code = main()
            self._remove_log_handlers()

        lines = stdout.getvalue().splitlines()
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 1)
        payload = json.loads(lines[0])
        self.assertEqual(payload["event"], "ready")
        self.assertGreater(payload["port"], 0)
        self.assertEqual(payload["version"], __version__)
        self.assertNotIn(TOKEN, lines[0])
        self.assertEqual(len(run.call_args.kwargs["sockets"]), 1)

    def test_non_loopback_hosts_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            _require_loopback("0.0.0.0")
        with self.assertRaises(ValueError):
            _require_loopback("example.com")
        _require_loopback("::1")
        _require_loopback("localhost")

    def _remove_log_handlers(self) -> None:
        root = logging.getLogger()
        for handler in list(root.handlers):
            if handler.name and handler.name.startswith("wndownloader-service"):
                root.removeHandler(handler)
                handler.close()


class LoggingRedactionTests(unittest.TestCase):
    def test_bearer_tokens_are_redacted_from_log_records(self) -> None:
        record = logging.LogRecord(
            "test",
            logging.INFO,
            __file__,
            1,
            "request failed with Bearer %s",
            (TOKEN,),
            None,
        )

        accepted = RedactionFilter().filter(record)

        self.assertTrue(accepted)
        self.assertNotIn(TOKEN, record.getMessage())
        self.assertIn("[redacted]", record.getMessage())

    def test_configure_logging_is_idempotent(self) -> None:
        temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, temp_dir, ignore_errors=True)

        configure_logging(temp_dir)
        handlers = [
            handler
            for handler in logging.getLogger().handlers
            if handler.name and handler.name.startswith("wndownloader-service")
        ]
        configure_logging(temp_dir)
        second = [
            handler
            for handler in logging.getLogger().handlers
            if handler.name and handler.name.startswith("wndownloader-service")
        ]

        self.assertEqual(len(handlers), len(second))
        for handler in list(second):
            logging.getLogger().removeHandler(handler)
            handler.close()


if __name__ == "__main__":
    unittest.main()
