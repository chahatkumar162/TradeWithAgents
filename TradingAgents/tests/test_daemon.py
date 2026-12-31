"""Recording windows from the calendar, and the daemon that follows them. No network, no sleeping:
the clock is a variable that sleeping advances."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest
from typer.testing import CliRunner

import cli.main as m
from tradingagents.dataflows.vendors.dhan import DhanNotConfiguredError
from tradingagents.market import daemon as daemon_module
from tradingagents.market import schedule as schedule_module
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.daemon import Daemon, DaemonResult
from tradingagents.market.models import Instrument
from tradingagents.market.recorder import RunSummary
from tradingagents.market.schedule import Window, next_window, upcoming_windows

pytestmark = pytest.mark.unit

CAL = MarketCalendar()


def utc(day, hour, minute=0, month=11, year=2026):
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def ist(day, hour, minute=0, month=11):
    return datetime(2026, month, day, hour, minute, tzinfo=IST)


# --- windows --------------------------------------------------------------

def test_a_window_runs_from_before_the_open_to_after_the_close():
    window = next_window(CAL, ["NSE_FNO"], ist(9, 8, 0))

    assert (window.start, window.opens, window.closes, window.end) == (
        ist(9, 9, 13), ist(9, 9, 15), ist(9, 15, 30), ist(9, 15, 32))
    assert window.segments == ("NSE_FNO",) and not window.contains(ist(9, 9, 12)) and window.contains(ist(9, 9, 13))
    assert window.describe() == "Mon 09 Nov 09:15-15:30 IST (NSE_FNO)"


def test_inside_a_session_the_window_is_the_one_in_progress():
    window = next_window(CAL, ["NSE_FNO"], ist(9, 11, 0))

    assert window.opens == ist(9, 9, 15) and window.contains(ist(9, 11, 0))


def test_after_the_close_the_next_trading_day_is_chosen_and_a_holiday_is_skipped():
    window = next_window(CAL, ["NSE_FNO"], ist(9, 16, 0))  # Diwali Balipratipada is Tuesday the 10th

    assert window.opens == ist(11, 9, 15)


def test_a_weekend_is_skipped():
    window = next_window(CAL, ["NSE_FNO"], ist(6, 16, 0))  # Friday evening

    assert window.opens == ist(9, 9, 15)


def test_an_index_and_its_future_make_one_window_and_an_unannounced_special_session_is_reported():
    windows, notes = upcoming_windows(CAL, ["IDX_I", "NSE_FNO", "NSE_FNO"], ist(6, 16, 0))

    assert windows[0].segments == ("IDX_I", "NSE_FNO") and windows[0].opens == ist(9, 9, 15)
    assert any("2026-11-08" in n and "no announced timings" in n for n in notes)  # Muhurat trading


def test_overlapping_sessions_of_different_exchanges_merge_into_one_window():
    [window, *_], _ = upcoming_windows(CAL, ["NSE_FNO", "MCX_COMM"], ist(9, 8, 0))

    assert window.segments == ("MCX_COMM", "NSE_FNO")
    assert (window.start, window.end) == (ist(9, 8, 58), ist(9, 23, 57))  # MCX's morning open to its evening close


def test_a_session_that_is_over_is_not_a_window():
    windows, _ = upcoming_windows(CAL, ["NSE_FNO"], ist(9, 16, 0))

    assert all(w.end > ist(9, 16, 0) for w in windows) and len(windows) == 6  # 11-13 and 16-18 Nov in the 10-day horizon


def test_the_calendars_last_day_is_reported_instead_of_guessing_2027():
    windows, notes = upcoming_windows(CAL, ["NSE_FNO"], ist(31, 16, 0, month=12))

    assert windows == [] and any("No trading calendar for 2027" in n for n in notes)
    assert next_window(CAL, ["NSE_FNO"], ist(31, 16, 0, month=12)) is None


def test_the_clock_must_know_its_zone():
    with pytest.raises(ValueError, match="timezone-aware"):
        upcoming_windows(CAL, ["NSE_FNO"], datetime(2026, 11, 9, 9, 0))


# --- the daemon -----------------------------------------------------------

FUT = Instrument("4001", "NSE_FNO", "FUTIDX", "NIFTY", "NIFTY", "NIFTY NOV FUT", 75, None, None, None)
FRIDAY_EVENING = utc(6, 11)  # after Friday's session, before the next


class Clock:
    def __init__(self, at=FRIDAY_EVENING):
        self.t = at

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += timedelta(seconds=seconds)


def summary(n, *, error=None, feed_error=None, ticks=5):
    return RunSummary(n, "failed" if error else "finished", FRIDAY_EVENING, FRIDAY_EVENING, Counter(ticks=ticks),
                      Counter(), None, error, feed_error)


class Run:
    """One recorder run: moves the clock, then returns or raises."""

    def __init__(self, until=None, error=None, feed_error=None, raises=None):
        self.until, self.error, self.feed_error, self.raises = until, error, feed_error, raises


class FakeRecorder:
    def __init__(self, clock, script, counter):
        self.clock, self.script, self.counter = clock, script, counter

    def run(self, instruments, mode="ticker"):
        if self.script.raises:
            raise self.script.raises
        if self.script.until:
            self.clock.t = self.script.until
        self.counter[0] += 1
        return summary(self.counter[0], error=self.script.error, feed_error=self.script.feed_error)

    def close(self):
        pass


def build(runs, *, clock=None, **kw):
    clock = clock or Clock()
    scripts, counter, logs, made = list(runs), [0], [], []

    def make_recorder():
        made.append(1)
        return FakeRecorder(clock, scripts.pop(0), counter)

    daemon = Daemon(CAL, make_recorder, now=clock, sleep=clock.sleep, log=logs.append, restart_wait=(5.0, 60.0), **kw)
    return daemon, clock, logs, made


def monday_end():
    return ist(9, 15, 32)


def test_it_sleeps_to_the_open_then_checks_the_token_and_records_one_session():
    tokens, after = [], []
    daemon, clock, logs, made = build([Run(until=monday_end())], ensure_token=tokens.append, after_window=after.append)

    result = daemon.run([FUT], "quote", once=True)

    assert (result.windows, result.stopped, len(result.runs), len(made)) == (1, "once", 1, 1)
    assert tokens == [timedelta(hours=6, minutes=49)]  # the 6 h 19 min window and a 30 min margin
    assert [w.opens for w in after] == [ist(9, 9, 15)]
    assert any("Next session Mon 09 Nov 09:15-15:30 IST" in line for line in logs)
    assert clock.t == monday_end()


def test_inside_a_session_it_records_at_once():
    tokens = []
    daemon, clock, logs, _ = build([Run(until=monday_end())], clock=Clock(ist(9, 11, 0)), ensure_token=tokens.append)

    daemon.run([FUT], once=True)

    assert tokens == [timedelta(hours=4, minutes=32, seconds=0) + timedelta(minutes=30)]
    assert not any("Next session" in line for line in logs)


def test_a_feed_that_cannot_be_fixed_by_retrying_ends_the_daemon():
    daemon, _, _, made = build([Run(until=ist(9, 10, 0), feed_error=DhanNotConfiguredError("token refused"))])

    result = daemon.run([FUT], once=True)

    assert result.stopped == "token refused" and len(made) == 1


def test_an_early_stop_restarts_with_a_growing_wait_and_then_completes_the_session():
    daemon, clock, logs, made = build([Run(until=ist(9, 10, 0), error="the feed ended early"),
                                       Run(until=ist(9, 10, 6), error="again"),
                                       Run(until=monday_end())])

    result = daemon.run([FUT], once=True)

    assert (result.stopped, len(made)) == ("once", 3)
    assert [line for line in logs if "restarting in" in line] == [
        "Recording stopped early (the feed ended early); restarting in 5 s (1/5).",
        "Recording stopped early (again); restarting in 10 s (2/5).",
    ]


def test_storage_down_at_the_start_is_retried_not_fatal():
    daemon, _, logs, made = build([Run(raises=RuntimeError("database is down")), Run(until=monday_end())])

    result = daemon.run([FUT], once=True)

    assert result.stopped == "once" and len(made) == 2
    assert any("RuntimeError: database is down" in line for line in logs)


def test_it_gives_up_on_a_session_after_the_allowed_restarts_but_still_tidies_up():
    after = []
    daemon, _, _, made = build([Run(until=ist(9, 10, n), error="x") for n in range(1, 5)], max_restarts=2,
                               after_window=after.append)

    result = daemon.run([FUT], once=True)

    assert result.stopped == "gave up after 2 restarts: x" and len(made) == 3 and len(after) == 1


def test_a_token_that_cannot_be_kept_valid_stops_it_before_any_recording():
    def refuse(needed):
        raise DhanNotConfiguredError("no valid token")

    daemon, _, _, made = build([], ensure_token=refuse)

    result = daemon.run([FUT], once=True)

    assert result.stopped == "token: no valid token" and made == []


def test_housekeeping_that_fails_does_not_end_the_daemon():
    def broken(window):
        raise OSError("disk full")

    daemon, _, logs, _ = build([Run(until=monday_end())], after_window=broken)

    result = daemon.run([FUT], once=True)

    assert result.stopped == "once" and any("housekeeping failed: OSError: disk full" in line for line in logs)


def test_it_keeps_going_session_after_session_until_stopped_and_skips_the_holiday():
    seen = []
    runs = [Run(until=monday_end()), Run(until=ist(11, 15, 32))]
    holder = {}

    def tidy(window):
        seen.append(window.opens)
        if len(seen) == 2:
            holder["daemon"].stop()

    daemon, _, _, _ = build(runs, after_window=tidy)
    holder["daemon"] = daemon

    result = daemon.run([FUT])

    assert seen == [ist(9, 9, 15), ist(11, 9, 15)] and result.windows == 2 and result.stopped == "stopped"


def test_a_stop_request_while_waiting_for_the_open_ends_it_quietly():
    clock = Clock()
    holder = {}
    calls = [0]

    def sleep(seconds):
        calls[0] += 1
        if calls[0] == 3:
            holder["daemon"].stop()
        clock.sleep(seconds)

    daemon = Daemon(CAL, lambda: pytest.fail("no recorder expected"), now=clock, sleep=sleep)
    holder["daemon"] = daemon

    result = daemon.run([FUT])

    assert (result.windows, result.stopped) == (0, "stopped")


def test_it_says_so_when_the_calendar_runs_out():
    daemon, _, _, made = build([], clock=Clock(utc(31, 11, month=12)))

    result = daemon.run([FUT])

    assert result.stopped == "the calendar has no further sessions" and made == []


# --- the command ----------------------------------------------------------

MASTER = (
    "EXCH_ID,SEGMENT,SECURITY_ID,INSTRUMENT,UNDERLYING_SYMBOL,SYMBOL_NAME,DISPLAY_NAME,"
    "LOT_SIZE,SM_EXPIRY_DATE,STRIKE_PRICE,OPTION_TYPE\n"
    "NSE,I,13,INDEX,NIFTY,NIFTY,Nifty 50,1,,,\n"
)


@pytest.fixture
def master(tmp_path):
    path = tmp_path / "master.csv"
    path.write_text(MASTER, encoding="utf-8")
    return str(path)


def test_plan_lists_the_coming_windows_and_the_notes(monkeypatch, master):
    window = Window(ist(9, 9, 13), ist(9, 15, 32), ist(9, 9, 15), ist(9, 15, 30), ("IDX_I",))
    monkeypatch.setattr(schedule_module, "upcoming_windows", lambda cal, segments, now: ([window], ["a note"]))

    result = CliRunner().invoke(m.app, ["feed-daemon", "NIFTY", "--plan", "--file", master])

    out = " ".join(result.output.split())
    assert result.exit_code == 0, result.output
    assert "Mon 09 Nov 09:13 to 15:32 IST: Mon 09 Nov 09:15-15:30 IST (IDX_I)" in out and "a note" in out


def test_plan_with_no_window_is_an_error(monkeypatch, master):
    monkeypatch.setattr(schedule_module, "upcoming_windows", lambda cal, segments, now: ([], ["no calendar"]))

    result = CliRunner().invoke(m.app, ["feed-daemon", "NIFTY", "--plan", "--file", master])

    assert result.exit_code == 1 and "No recording window" in result.output


def test_the_command_runs_the_daemon_and_reports_how_it_ended(monkeypatch, master):
    seen = {}

    class FakeDaemon:
        def __init__(self, calendar, make_recorder, *, ensure_token, after_window, log):
            seen.update(ensure_token=ensure_token, after_window=after_window)

        def run(self, instruments, mode, once):
            seen.update(instruments=[i.symbol for i in instruments], mode=mode, once=once)
            return DaemonResult(windows=1, runs=[summary(3, ticks=40)], stopped="once")

        def stop(self):
            pass

    monkeypatch.setattr(daemon_module, "Daemon", FakeDaemon)

    result = CliRunner().invoke(m.app, ["feed-daemon", "NIFTY", "--once", "--mode", "full", "--file", master,
                                        "--no-token-refresh"])

    assert result.exit_code == 0, result.output
    assert seen["instruments"] == ["NIFTY"] and seen["mode"] == "full" and seen["once"] is True
    assert seen["ensure_token"] is None and callable(seen["after_window"])
    assert "Stopped: once (1 sessions, 1 runs, 40 ticks)." in " ".join(result.output.split())


def test_the_command_exits_with_the_reason_when_the_daemon_gave_up(monkeypatch, master):
    class FakeDaemon:
        def __init__(self, *args, **kwargs):
            pass

        def run(self, instruments, mode, once):
            return DaemonResult(stopped="token: no valid token")

        def stop(self):
            pass

    monkeypatch.setattr(daemon_module, "Daemon", FakeDaemon)

    result = CliRunner().invoke(m.app, ["feed-daemon", "NIFTY", "--file", master])

    assert result.exit_code == 1 and "token: no valid token" in " ".join(result.output.split())
