"""Back up the project database with ``pg_dump``, and keep only the newest dumps.

The password goes to ``pg_dump`` through the environment, not the command line,
where other processes could read it. A dump is written to a ``.part`` file and
renamed when complete, so a failed run never leaves something that looks like a backup.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict

from tradingagents.store import db

PATTERN = "tradingagents-*.dump"
TIMEOUT_SECONDS = 3600
DOCKER_HINT = ("or, with the Docker database: "
               "docker compose exec -T postgres pg_dump -U tradingagents -Fc tradingagents > backup.dump")


class BackupError(RuntimeError):
    """The backup could not be made; the message never contains the password."""


def backup(url: str, directory: Path, *, keep: int = 7, exclude_ticks: bool = False,
           now: datetime | None = None, run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
           which: Callable[[str], str | None] = shutil.which) -> Path:
    """Dump the database into ``directory``; returns the dump's path. ``exclude_ticks`` skips the tick and
    open-interest rows (their tables are still created), which are by far the largest."""
    if keep < 1:
        raise ValueError("keep must be at least 1")
    exe = which("pg_dump")
    if exe is None:
        raise BackupError(f"pg_dump was not found on PATH. Install the PostgreSQL client tools, {DOCKER_HINT}")
    params = conninfo_to_dict(url)
    directory.mkdir(parents=True, exist_ok=True)
    final = directory / f"tradingagents-{(now or datetime.now(UTC)):%Y%m%d-%H%M%S}.dump"
    part = final.with_name(final.name + ".part")
    command = [exe, "--format=custom", "--no-password", "--file", str(part)]
    for flag, key in (("--host", "host"), ("--port", "port"), ("--username", "user"), ("--dbname", "dbname")):
        if params.get(key):
            command += [flag, str(params[key])]
    if exclude_ticks:
        command += ["--exclude-table-data=market.tick*", "--exclude-table-data=market.oi_update*"]
    env = {**os.environ, **({"PGPASSWORD": params["password"]} if params.get("password") else {})}
    try:
        done = run(command, env=env, capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as exc:
        part.unlink(missing_ok=True)
        raise BackupError(f"pg_dump could not be run ({type(exc).__name__})") from None
    if done.returncode != 0:
        part.unlink(missing_ok=True)
        raise BackupError(f"pg_dump failed: {db.scrub((done.stderr or '').strip()[-500:], url)}")
    part.replace(final)
    for old in sorted(directory.glob(PATTERN))[:-keep]:
        old.unlink(missing_ok=True)
    return final
