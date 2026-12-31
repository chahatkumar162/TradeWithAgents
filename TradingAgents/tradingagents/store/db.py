"""Postgres connection for the project database.

The connection string comes from ``DATABASE_URL`` (a ``postgresql://`` URL or a
libpq key=value string). It may carry a password, so it is never printed: show
it through ``redact`` and pass any error text through ``scrub``.
"""

from __future__ import annotations

import os

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

ENV_VAR = "DATABASE_URL"
CONNECT_TIMEOUT = 10


class DatabaseNotConfiguredError(RuntimeError):
    """``DATABASE_URL`` is not set."""


def database_url() -> str:
    url = (os.getenv(ENV_VAR) or "").strip()
    if not url:
        raise DatabaseNotConfiguredError(
            f"{ENV_VAR} is not set. For local development start Postgres with "
            "`docker compose up -d postgres` and set DATABASE_URL in your .env (see .env.example)."
        )
    return url


def _password(url: str) -> str:
    try:
        return conninfo_to_dict(url).get("password") or ""
    except psycopg.Error:
        return ""


def redact(url: str) -> str:
    """The connection string with its password masked, safe to display."""
    try:
        params = conninfo_to_dict(url)
    except psycopg.Error:
        return "<unparseable connection string>"
    if params.get("password"):
        params["password"] = "***"
    return make_conninfo(**params)


def scrub(text: str, url: str | None = None) -> str:
    """``text`` with the connection string and its password removed."""
    url = (os.getenv(ENV_VAR) or "").strip() if url is None else url
    for secret in (url, _password(url)):
        if secret:
            text = text.replace(secret, "***")
    return text


def connect(url: str | None = None) -> psycopg.Connection:
    """An autocommit connection; group writes with ``conn.transaction()``."""
    return psycopg.connect(url or database_url(), connect_timeout=CONNECT_TIMEOUT, autocommit=True)
