"""Versioned SQL migrations for the project database.

Migrations are ``NNNN_name.sql`` files in ``migrations/``, applied in version
order, each in its own transaction, and recorded in ``ops.schema_migration``
with a checksum. An applied file must never be edited; add a new migration.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import psycopg

MIGRATIONS_DIR = Path(__file__).with_name("migrations")
_FILENAME = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")

_BOOTSTRAP = """
CREATE SCHEMA IF NOT EXISTS ops;
CREATE TABLE IF NOT EXISTS ops.schema_migration (
    version    text PRIMARY KEY,
    name       text NOT NULL,
    checksum   text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
);
"""


class MigrationError(RuntimeError):
    """The migration files or the database's migration history are inconsistent."""


@dataclass(frozen=True)
class Migration:
    version: str
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class MigrationState:
    version: str
    name: str
    state: str  # applied, pending, changed (file edited after applying) or unknown (not on disk)


def discover(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    found: dict[str, Migration] = {}
    for path in sorted(directory.glob("*.sql")):
        match = _FILENAME.match(path.name)
        if not match:
            raise MigrationError(f"Migration file {path.name!r} is not named NNNN_name.sql.")
        version, name = match.groups()
        if version in found:
            raise MigrationError(f"Two migration files share version {version}.")
        # Line endings are normalised so a Windows checkout has the same checksum as Linux.
        sql = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        found[version] = Migration(version, name, sql)
    return [found[v] for v in sorted(found)]


def applied_versions(conn: psycopg.Connection) -> dict[str, str]:
    if conn.execute("SELECT to_regclass('ops.schema_migration')").fetchone()[0] is None:
        return {}
    return dict(conn.execute("SELECT version, checksum FROM ops.schema_migration").fetchall())


def status(conn: psycopg.Connection, migrations: list[Migration] | None = None) -> list[MigrationState]:
    migrations = discover() if migrations is None else migrations
    applied = applied_versions(conn)
    states = []
    for m in migrations:
        if m.version not in applied:
            state = "pending"
        elif applied[m.version] != m.checksum:
            state = "changed"
        else:
            state = "applied"
        states.append(MigrationState(m.version, m.name, state))
    known = {m.version for m in migrations}
    states += [MigrationState(v, "", "unknown") for v in sorted(applied) if v not in known]
    return states


def migrate(conn: psycopg.Connection, migrations: list[Migration] | None = None) -> list[Migration]:
    """Apply pending migrations and return them; refuses if history and files disagree."""
    migrations = discover() if migrations is None else migrations
    with conn.transaction():
        conn.execute(_BOOTSTRAP)
    states = status(conn, migrations)
    bad = [s for s in states if s.state in ("changed", "unknown")]
    if bad:
        listed = ", ".join(f"{s.version} ({s.state})" for s in bad)
        raise MigrationError(
            f"Database migration history does not match the migration files: {listed}. "
            "Applied files must not be edited, and the code must not be older than the database."
        )
    pending = {s.version for s in states if s.state == "pending"}
    done = []
    for m in migrations:
        if m.version not in pending:
            continue
        with conn.transaction():
            conn.execute(m.sql)
            conn.execute(
                "INSERT INTO ops.schema_migration (version, name, checksum) VALUES (%s, %s, %s)",
                (m.version, m.name, m.checksum),
            )
        done.append(m)
    return done
