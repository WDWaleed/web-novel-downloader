"""SQLite connection factory and transactional schema migrations.

The desktop library uses one SQLite file in WAL mode. Every operation opens its
own short-lived connection so FastAPI's thread pool and the single job worker
cannot share a connection across threads. Migrations are applied in a
``BEGIN IMMEDIATE`` transaction and recorded in both ``schema_migrations`` and
``PRAGMA user_version``.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from service.wndownloader_service.config import resolve_resources_dir

logger = logging.getLogger(__name__)

BUSY_TIMEOUT_MS = 5000
_MIGRATION_PATTERN = re.compile(
    r"^(?P<version>\d{3})_(?P<name>[A-Za-z0-9_]+)\.sql$"
)

BackupHook = Callable[[Path, Path], Path]


class MigrationError(RuntimeError):
    """A migration file or applied schema is inconsistent with the app."""


@dataclass(frozen=True, slots=True)
class Migration:
    """One ordered SQL migration."""

    version: int
    name: str
    path: Path


def utc_now() -> str:
    """Return the persisted UTC timestamp format (ISO-8601 with ``Z``)."""
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def connect(path: str | Path) -> sqlite3.Connection:
    """Open a configured SQLite connection for ``path``.

    Autocommit mode is deliberate: callers that need multiple statements use
    :func:`transaction`, and migrations can manage their own boundary.
    """
    database_path = Path(path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        str(database_path),
        timeout=BUSY_TIMEOUT_MS / 1000,
        isolation_level=None,
    )
    connection.row_factory = sqlite3.Row
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    connection.execute("PRAGMA foreign_keys = ON")
    mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()
    if mode is not None and str(mode[0]).casefold() != "wal":
        logger.warning("SQLite journal mode is %r, expected WAL.", mode[0])
    return connection


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run statements in an immediate write transaction and always resolve it."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        connection.rollback()
        raise
    else:
        connection.commit()


def backup_database(source: Path, backup_dir: Path) -> Path:
    """Copy ``source`` to a timestamped file under ``backup_dir``."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    destination = backup_dir / f"{source.stem}-{timestamp}.db"
    with (
        closing(sqlite3.connect(str(source))) as source_connection,
        closing(sqlite3.connect(str(destination))) as destination_connection,
    ):
        source_connection.backup(destination_connection)
    logger.info("Backed up %s to %s before migration.", source, destination)
    return destination


class Database:
    """A path plus its migration and backup policy."""

    def __init__(
        self,
        path: str | Path,
        *,
        migrations_dir: str | Path | None = None,
        backup_dir: str | Path | None = None,
        backup_hook: BackupHook | None = None,
    ) -> None:
        self.path = Path(path).expanduser().resolve()
        self.migrations_dir = (
            Path(migrations_dir)
            if migrations_dir is not None
            else resolve_resources_dir() / "migrations"
        )
        self.backup_dir = (
            Path(backup_dir).expanduser().resolve()
            if backup_dir is not None
            else self.path.parent / "backups"
        )
        self._backup_hook = backup_hook or backup_database
        self._initialized = False
        self._lock = threading.Lock()

    def connect(self) -> sqlite3.Connection:
        """Open a new configured connection to this database."""
        return connect(self.path)

    def initialize(self) -> int:
        """Apply pending migrations once per process and return the version."""
        with self._lock:
            if self._initialized:
                return self.version()
            with closing(self.connect()) as connection:
                version = migrate(
                    connection,
                    self.migrations_dir,
                    database_path=self.path,
                    backup_dir=self.backup_dir,
                    backup_hook=self._backup_hook,
                )
            self._initialized = True
            return version

    def version(self) -> int:
        """Read ``PRAGMA user_version`` without applying migrations."""
        with closing(self.connect()) as connection:
            row = connection.execute("PRAGMA user_version").fetchone()
        return int(row[0]) if row is not None else 0


def discover_migrations(migrations_dir: str | Path) -> list[Migration]:
    """Return the contiguous, ordered migrations in ``migrations_dir``."""
    directory = Path(migrations_dir)
    if not directory.is_dir():
        raise MigrationError(f"migrations directory not found: {directory}")

    migrations: list[Migration] = []
    seen: set[int] = set()
    for path in sorted(directory.iterdir()):
        if path.suffix != ".sql":
            continue
        match = _MIGRATION_PATTERN.fullmatch(path.name)
        if match is None:
            raise MigrationError(
                f"migration filename {path.name!r} must look like 001_name.sql"
            )
        version = int(match.group("version"))
        if version in seen:
            raise MigrationError(f"duplicate migration version {version}")
        seen.add(version)
        migrations.append(Migration(version=version, name=match.group("name"), path=path))

    if not migrations:
        raise MigrationError(f"no migrations found in {directory}")
    versions = [migration.version for migration in migrations]
    expected = list(range(1, len(migrations) + 1))
    if versions != expected:
        raise MigrationError(
            f"migration versions must be contiguous from 1: found {versions}"
        )
    return migrations


def migrate(
    connection: sqlite3.Connection,
    migrations_dir: str | Path,
    *,
    database_path: Path | None = None,
    backup_dir: Path | None = None,
    backup_hook: BackupHook | None = None,
) -> int:
    """Apply pending migrations and return the resulting schema version."""
    migrations = discover_migrations(migrations_dir)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        )
        """
    )
    row = connection.execute("PRAGMA user_version").fetchone()
    current = int(row[0]) if row is not None else 0
    if current > len(migrations):
        raise MigrationError(
            f"database schema version {current} is newer than the "
            f"latest migration {len(migrations)}"
        )

    pending = [migration for migration in migrations if migration.version > current]
    if not pending:
        return current
    if current > 0 and database_path is not None and database_path.is_file():
        hook = backup_hook or backup_database
        hook(database_path, backup_dir or database_path.parent / "backups")

    # Table-rebuild migrations need foreign_keys off; SQLite ignores the pragma
    # inside a transaction, so toggle it around the pending migration batch.
    foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()
    had_foreign_keys = bool(foreign_keys and foreign_keys[0])
    if had_foreign_keys:
        connection.execute("PRAGMA foreign_keys = OFF")
    try:
        for migration in pending:
            if migration.version != current + 1:
                raise MigrationError(
                    f"cannot apply migration {migration.version} after {current}"
                )
            script = migration.path.read_text(encoding="utf-8")
            connection.execute("BEGIN IMMEDIATE")
            try:
                for statement in _iter_statements(script):
                    connection.execute(statement)
                connection.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                    (migration.version, utc_now()),
                )
                connection.execute(f"PRAGMA user_version = {migration.version}")
            except Exception as exc:
                connection.rollback()
                raise MigrationError(
                    f"migration {migration.version} ({migration.name}) failed: {exc}"
                ) from exc
            else:
                connection.commit()
            current = migration.version
            logger.info(
                "Applied database migration %03d_%s.",
                migration.version,
                migration.name,
            )
    finally:
        if had_foreign_keys:
            connection.execute("PRAGMA foreign_keys = ON")
    if had_foreign_keys:
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise MigrationError(
                f"foreign key check failed after migrations: {len(violations)} violation(s)"
            )
    return current


def _iter_statements(script: str) -> Iterator[str]:
    """Yield complete SQL statements without relying on ``executescript``."""
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement:
                yield statement
            buffer = ""
    if buffer.strip():
        raise MigrationError("migration SQL ended with an incomplete statement")
