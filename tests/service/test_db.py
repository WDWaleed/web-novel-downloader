"""Offline tests for the SQLite schema and migration runner."""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import Any

from service.wndownloader_service.db import (
    Database,
    MigrationError,
    discover_migrations,
    transaction,
)

EXPECTED_TABLES = {
    "schema_migrations",
    "novels",
    "chapters",
    "jobs",
    "job_events",
    "service_events",
    "settings",
}
EXPECTED_INDEXES = {
    "idx_chapters_novel_ordinal",
    "idx_chapters_novel_state",
    "idx_jobs_status_created",
    "idx_jobs_novel_created",
    "idx_novels_next_check",
    "idx_job_events_job_id",
    "idx_service_events_ts",
    "idx_service_events_novel",
    "idx_service_events_job",
}


class DatabaseTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.db_path = self.temp_dir / "library.db"

    def database(self, **kwargs: Any) -> Database:
        return Database(self.db_path, **kwargs)

    def table_names(self) -> set[str]:
        with self.database().connect() as connection:
            rows = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        return {str(row[0]) for row in rows}

    def index_names(self) -> set[str]:
        with self.database().connect() as connection:
            rows = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        return {str(row[0]) for row in rows}

    def insert_fixture(self, connection: sqlite3.Connection) -> None:
        connection.execute(
            """
            INSERT INTO novels(
                id, source, source_novel_id, source_url, slug, title,
                created_at, updated_at
            ) VALUES ('novel-1', 'novelight', '42', 'https://example.test/1',
                      'novel-1', 'Novel One', '2027-01-22T12:00:00Z',
                      '2027-01-22T12:00:00Z')
            """
        )
        connection.execute(
            """
            INSERT INTO chapters(
                novel_id, source_chapter_id, ordinal, title, source_url
            ) VALUES ('novel-1', 'chapter-1', 1, 'Chapter One',
                      'https://example.test/1/1')
            """
        )
        connection.execute(
            """
            INSERT INTO jobs(id, novel_id, type, status, created_at)
            VALUES ('job-1', 'novel-1', 'download', 'succeeded',
                    '2027-01-22T12:00:00Z')
            """
        )
        connection.execute(
            """
            INSERT INTO job_events(job_id, ts, level, message)
            VALUES ('job-1', '2027-01-22T12:00:00Z', 'info', 'done')
            """
        )


class FreshDatabaseTests(DatabaseTestBase):
    def test_initialize_creates_every_table_and_index(self) -> None:
        version = self.database().initialize()

        self.assertEqual(version, 5)
        self.assertTrue(EXPECTED_TABLES.issubset(self.table_names()))
        self.assertTrue(EXPECTED_INDEXES.issubset(self.index_names()))

    def test_epub_metadata_columns_exist(self) -> None:
        database = self.database()
        database.initialize()

        with database.connect() as connection:
            columns = {
                str(row["name"])
                for row in connection.execute("PRAGMA table_info(novels)").fetchall()
            }

        self.assertIn("epub_size_bytes", columns)
        self.assertIn("epub_chapter_count", columns)

    def test_connections_use_wal_foreign_keys_and_busy_timeout(self) -> None:
        self.database().initialize()

        with self.database().connect() as connection:
            journal = connection.execute("PRAGMA journal_mode").fetchone()[0]
            foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
            busy_timeout = connection.execute("PRAGMA busy_timeout").fetchone()[0]

        self.assertEqual(str(journal).casefold(), "wal")
        self.assertEqual(foreign_keys, 1)
        self.assertEqual(busy_timeout, 5000)

    def test_restart_does_not_reapply_migrations(self) -> None:
        self.database().initialize()
        before = self._migration_rows()

        reopened = self.database().initialize()

        self.assertEqual(reopened, 5)
        self.assertEqual(self._migration_rows(), before)
        self.assertEqual(self._migration_rows(), [1, 2, 3, 4, 5])

    def test_database_creates_its_parent_directory(self) -> None:
        nested = self.temp_dir / "one" / "two" / "library.db"

        Database(nested).initialize()

        self.assertTrue(nested.is_file())

    def _migration_rows(self) -> list[int]:
        with self.database().connect() as connection:
            rows = connection.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
        return [int(row[0]) for row in rows]


class RetryMigrationTests(DatabaseTestBase):
    def test_retry_job_type_is_allowed_and_existing_events_survive_rebuild(
        self,
    ) -> None:
        migrations = Path(__file__).resolve().parents[2] / "service" / "resources" / "migrations"
        target = self.temp_dir / "migrations"
        shutil.copytree(migrations, target)
        (target / "005_retry_jobs.sql").unlink()
        database = Database(self.db_path, migrations_dir=target)
        self.assertEqual(database.initialize(), 4)
        with database.connect() as connection, transaction(connection):
            self.insert_fixture(connection)

        (target / "005_retry_jobs.sql").write_text(
            (migrations / "005_retry_jobs.sql").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        self.assertEqual(Database(self.db_path, migrations_dir=target).initialize(), 5)

        with database.connect() as connection, transaction(connection):
            connection.execute(
                """
                INSERT INTO jobs(id, novel_id, type, status, created_at)
                VALUES ('job-retry', 'novel-1', 'retry', 'queued',
                        '2027-01-22T12:01:00Z')
                """
            )
            events = connection.execute(
                "SELECT COUNT(*) FROM job_events WHERE job_id = 'job-1'"
            ).fetchone()[0]
            foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        self.assertEqual(events, 1)
        self.assertEqual(foreign_keys, 1)
        self.assertEqual(violations, [])


class ForeignKeyTests(DatabaseTestBase):
    def test_deleting_a_novel_cascades_chapters_and_detaches_jobs(self) -> None:
        self.database().initialize()
        with self.database().connect() as connection, transaction(connection):
            self.insert_fixture(connection)

        with self.database().connect() as connection, transaction(connection):
            connection.execute("DELETE FROM novels WHERE id = 'novel-1'")
            chapters = connection.execute("SELECT COUNT(*) FROM chapters").fetchone()[0]
            job = connection.execute(
                "SELECT novel_id FROM jobs WHERE id = 'job-1'"
            ).fetchone()
            events = connection.execute(
                "SELECT COUNT(*) FROM job_events"
            ).fetchone()[0]

        self.assertEqual(chapters, 0)
        self.assertIsNone(job[0])
        self.assertEqual(events, 1)

    def test_deleting_a_job_cascades_events(self) -> None:
        self.database().initialize()
        with self.database().connect() as connection, transaction(connection):
            self.insert_fixture(connection)

        with self.database().connect() as connection, transaction(connection):
            connection.execute("DELETE FROM jobs WHERE id = 'job-1'")
            events = connection.execute(
                "SELECT COUNT(*) FROM job_events"
            ).fetchone()[0]

        self.assertEqual(events, 0)


class MigrationFailureTests(DatabaseTestBase):
    def _migrations_copy(self) -> Path:
        source = Path(__file__).resolve().parents[2] / "service" / "resources" / "migrations"
        target = self.temp_dir / "migrations"
        shutil.copytree(source, target)
        return target

    def test_failed_migration_rolls_back_schema_and_version(self) -> None:
        migrations = self._migrations_copy()
        database = Database(self.db_path, migrations_dir=migrations)
        self.assertEqual(database.initialize(), 5)

        (migrations / "006_broken.sql").write_text(
            "CREATE TABLE should_roll_back (id INTEGER PRIMARY KEY);\n"
            "INSERT INTO missing_table(id) VALUES (1);\n",
            encoding="utf-8",
        )
        with self.assertRaises(MigrationError):
            Database(self.db_path, migrations_dir=migrations).initialize()

        self.assertEqual(Database(self.db_path, migrations_dir=migrations).version(), 5)
        self.assertNotIn("should_roll_back", self.table_names())
        with Database(self.db_path, migrations_dir=migrations).connect() as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM schema_migrations"
            ).fetchone()[0]
        self.assertEqual(count, 5)

    def test_backup_hook_runs_before_a_later_migration(self) -> None:
        migrations = self._migrations_copy()
        Database(self.db_path, migrations_dir=migrations).initialize()
        (migrations / "006_add_note.sql").write_text(
            "CREATE TABLE note (id INTEGER PRIMARY KEY);\n", encoding="utf-8"
        )
        calls: list[tuple[Path, Path]] = []

        def hook(source: Path, backup_dir: Path) -> Path:
            calls.append((source, backup_dir))
            return self.temp_dir / "backup.db"

        version = Database(
            self.db_path, migrations_dir=migrations, backup_hook=hook
        ).initialize()

        self.assertEqual(version, 6)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], self.db_path)

    def test_non_contiguous_migrations_are_rejected(self) -> None:
        migrations = self._migrations_copy()
        (migrations / "007_gap.sql").write_text(
            "CREATE TABLE gap (id INTEGER PRIMARY KEY);\n", encoding="utf-8"
        )

        with self.assertRaises(MigrationError):
            discover_migrations(migrations)

    def test_a_newer_database_is_not_downgraded(self) -> None:
        migrations = self._migrations_copy()
        Database(self.db_path, migrations_dir=migrations).initialize()
        with Database(self.db_path, migrations_dir=migrations).connect() as connection:
            connection.execute("PRAGMA user_version = 9")

        with self.assertRaises(MigrationError):
            Database(self.db_path, migrations_dir=migrations).initialize()


if __name__ == "__main__":
    unittest.main()
