"""The feed health check and the database backup. No database server, no pg_dump."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

import cli.main as m
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.health import check_feed_health
from tradingagents.market.models import Instrument
from tradingagents.store import backup as backup_module
from tradingagents.store.backup import BackupError, backup

pytestmark = pytest.mark.unit

CAL = MarketCalendar()
NIFTY_FUT = Instrument("4001", "NSE_FNO", "FUTIDX", "NIFTY", "NIFTY", "NIFTY NOV FUT", 75, None, None, None)
BANK_FUT = Instrument("4002", "NSE_FNO", "FUTIDX", "BANKNIFTY", "BANKNIFTY", "BANKNIFTY NOV FUT", 30, None, None, None)


def ist(day, hour, minute=0, second=0):
    return datetime(2026, 11, day, hour, minute, second, tzinfo=IST)


class Rows:
    def __init__(self, value):
        self.value = value

    def fetchone(self):
        return (self.value,)


class FakeConn:
    """Answers the newest-tick query from a dict of security ID to receive time."""

    def __init__(self, newest):
        self.newest, self.queries = newest, []

    def execute(self, sql, params):
        self.queries.append(params)
        return Rows(self.newest.get(params[2]))


# --- health ---------------------------------------------------------------

def test_outside_a_session_nothing_is_expected():
    health = check_feed_health(FakeConn({}), CAL, [NIFTY_FUT], ist(7, 11))  # a Saturday

    assert (health.ok, health.state) == (True, "closed")


def test_the_first_minute_of_a_session_is_not_a_failure():
    health = check_feed_health(FakeConn({}), CAL, [NIFTY_FUT], ist(9, 9, 15, 30))

    assert (health.ok, health.state) == (True, "closed")


def test_a_recent_tick_is_healthy():
    now = ist(9, 11, 0, 0)

    health = check_feed_health(FakeConn({"4001": now - timedelta(seconds=7)}), CAL, [NIFTY_FUT], now)

    assert (health.ok, health.state, health.detail) == (True, "ok", "newest tick 7 s old")
    assert health.ages == {("NSE_FNO", "4001"): 7.0}


def test_an_old_tick_during_a_session_is_stale():
    now = ist(9, 11, 0)

    health = check_feed_health(FakeConn({"4001": now - timedelta(minutes=5)}), CAL, [NIFTY_FUT], now)

    assert (health.ok, health.state) == (False, "stale")
    assert "newest tick is 300 s old (limit 60 s)" in health.detail


def test_no_tick_at_all_during_a_session_is_no_data():
    health = check_feed_health(FakeConn({}), CAL, [NIFTY_FUT], ist(9, 11, 0))

    assert (health.ok, health.state) == (False, "no_data") and health.ages == {("NSE_FNO", "4001"): None}


def test_one_live_instrument_is_enough_because_a_quiet_contract_is_normal():
    now = ist(9, 11, 0)
    conn = FakeConn({"4001": now - timedelta(seconds=3), "4002": now - timedelta(hours=1)})

    health = check_feed_health(conn, CAL, [NIFTY_FUT, BANK_FUT], now)

    assert health.ok and health.ages[("NSE_FNO", "4002")] == 3600.0


def test_the_query_only_looks_back_a_day_so_old_partitions_stay_unread():
    now = ist(9, 11, 0)
    conn = FakeConn({})

    check_feed_health(conn, CAL, [NIFTY_FUT], now, source="dhan")

    assert conn.queries == [("dhan", "NSE_FNO", "4001", now - timedelta(days=1))]


# --- backup ---------------------------------------------------------------

URL = "postgresql://tradingagents:s3cretpw@db.example:55432/tradingagents"
NOW = datetime(2026, 11, 9, 5, 30, 15, tzinfo=UTC)


class FakeDump:
    """Stands in for pg_dump: writes the file it was told to, or fails."""

    def __init__(self, returncode=0, stderr="", raises=None):
        self.returncode, self.stderr, self.raises, self.calls = returncode, stderr, raises, []

    def __call__(self, command, env, capture_output, text, timeout):
        self.calls.append((command, env))
        if self.raises:
            raise self.raises
        target = Path(command[command.index("--file") + 1])
        target.write_bytes(b"dump")
        return subprocess.CompletedProcess(command, self.returncode, "", self.stderr)


def which_found(name):
    return f"/usr/bin/{name}"


def test_a_backup_is_named_by_time_and_the_password_stays_out_of_the_command(tmp_path):
    dump = FakeDump()

    path = backup(URL, tmp_path, now=NOW, run=dump, which=which_found)

    command, env = dump.calls[0]
    assert path == tmp_path / "tradingagents-20261109-053015.dump" and path.read_bytes() == b"dump"
    assert not list(tmp_path.glob("*.part"))
    assert command[0] == "/usr/bin/pg_dump" and "--no-password" in command
    assert command[command.index("--host") + 1] == "db.example" and command[command.index("--port") + 1] == "55432"
    assert command[command.index("--username") + 1] == "tradingagents"
    assert command[command.index("--dbname") + 1] == "tradingagents"
    assert "s3cretpw" not in " ".join(command) and env["PGPASSWORD"] == "s3cretpw"


def test_only_the_newest_dumps_are_kept(tmp_path):
    for stamp in ("20261101-000000", "20261102-000000", "20261103-000000", "20261104-000000"):
        (tmp_path / f"tradingagents-{stamp}.dump").write_bytes(b"old")
    (tmp_path / "notes.txt").write_text("not a dump")

    backup(URL, tmp_path, keep=3, now=NOW, run=FakeDump(), which=which_found)

    assert sorted(p.name for p in tmp_path.glob("tradingagents-*.dump")) == [
        "tradingagents-20261103-000000.dump", "tradingagents-20261104-000000.dump",
        "tradingagents-20261109-053015.dump"]
    assert (tmp_path / "notes.txt").exists()


def test_the_tick_tables_can_be_left_empty(tmp_path):
    dump = FakeDump()

    backup(URL, tmp_path, exclude_ticks=True, now=NOW, run=dump, which=which_found)

    command = dump.calls[0][0]
    assert "--exclude-table-data=market.tick*" in command and "--exclude-table-data=market.oi_update*" in command


def test_a_failed_dump_leaves_no_file_and_no_password(tmp_path):
    dump = FakeDump(returncode=1, stderr=f"pg_dump: error: connection to {URL} failed: password s3cretpw")

    with pytest.raises(BackupError, match="pg_dump failed") as caught:
        backup(URL, tmp_path, now=NOW, run=dump, which=which_found)

    assert "s3cretpw" not in str(caught.value) and list(tmp_path.iterdir()) == []


def test_a_dump_that_cannot_be_started_is_reported_by_kind_only(tmp_path):
    with pytest.raises(BackupError, match=r"could not be run \(PermissionError\)"):
        backup(URL, tmp_path, now=NOW, run=FakeDump(raises=PermissionError("s3cretpw")), which=which_found)


def test_a_missing_pg_dump_says_what_to_install_or_run(tmp_path):
    with pytest.raises(BackupError, match="not found on PATH") as caught:
        backup(URL, tmp_path, now=NOW, run=FakeDump(), which=lambda name: None)

    assert "docker compose exec" in str(caught.value)


def test_keep_must_be_positive(tmp_path):
    with pytest.raises(ValueError, match="at least 1"):
        backup(URL, tmp_path, keep=0, now=NOW, run=FakeDump(), which=which_found)


def test_the_backup_command_reports_the_file_and_the_reason_for_a_failure(monkeypatch, tmp_path):
    made = tmp_path / "tradingagents-20261109-053015.dump"
    made.write_bytes(b"x" * 1024)
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setattr(backup_module, "backup", lambda url, directory, keep, exclude_ticks: made)

    result = CliRunner().invoke(m.app, ["db-backup", "--dir", str(tmp_path), "--keep", "3"])

    assert result.exit_code == 0, result.output
    assert "Backup written" in " ".join(result.output.split()) and "keeping the newest 3" in " ".join(result.output.split())

    def refuse(url, directory, keep, exclude_ticks):
        raise BackupError("pg_dump was not found on PATH")

    monkeypatch.setattr(backup_module, "backup", refuse)
    failed = CliRunner().invoke(m.app, ["db-backup", "--dir", str(tmp_path)])
    assert failed.exit_code == 1 and "not found on PATH" in " ".join(failed.output.split())


def test_the_backup_command_needs_a_database_url(monkeypatch, tmp_path):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    result = CliRunner().invoke(m.app, ["db-backup", "--dir", str(tmp_path)])

    assert result.exit_code == 1 and "DATABASE_URL" in " ".join(result.output.split())
