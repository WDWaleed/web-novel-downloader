"""Health-only application factory tests."""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import httpx

from service.wndownloader_service import __version__
from service.wndownloader_service.config import ServiceConfig
from service.wndownloader_service.main import create_app


def get_json(app, path: str) -> httpx.Response:
    """Call the ASGI app without importing the deprecated Starlette test client."""

    async def request() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            return await client.get(path)

    return asyncio.run(request())


class AppFactoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)

    def _config(self) -> ServiceConfig:
        return ServiceConfig.from_env(
            {
                "WNDOWNLOADER_DATA_DIR": os.path.join(self.temp_dir, "data"),
                "WNDOWNLOADER_LOG_DIR": os.path.join(self.temp_dir, "logs"),
            }
        )

    def test_factory_runs_without_arguments(self) -> None:
        app = create_app()

        self.assertEqual(app.state.config.version, __version__)

    def test_health_is_available_without_authentication(self) -> None:
        app = create_app(self._config())

        response = get_json(app, "/api/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "status": "ok",
                "service": "wndownloader",
                "version": __version__,
            },
        )

    def test_factory_does_not_change_the_working_directory(self) -> None:
        original = Path.cwd()
        os.chdir(self.temp_dir)
        self.addCleanup(os.chdir, original)

        app = create_app(self._config())

        self.assertEqual(Path.cwd(), Path(self.temp_dir))
        self.assertTrue(app.state.config.styles_path.is_file())


if __name__ == "__main__":
    unittest.main()
