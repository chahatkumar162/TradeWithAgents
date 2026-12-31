"""Run the recorder on the market calendar: start before the open, stop after the close, repeat.

Between sessions it sleeps. Before each one it makes sure the Dhan token will last
the session. A feed that stops for a reason retrying cannot fix (token refused,
Data API not subscribed, too many feeds, bad request) ends the daemon with that
reason; storage trouble and early stops are retried with backoff, then given up on
for that session. Once a session is done, ``after_window`` runs (prune, backup).
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

from tradingagents.dataflows.errors import VendorError
from tradingagents.market.calendar import IST, MarketCalendar
from tradingagents.market.models import Instrument
from tradingagents.market.recorder import RunSummary
from tradingagents.market.schedule import LEAD, TAIL, Window, next_window

CHUNK_SECONDS = 30.0  # the longest single sleep, so a stop request is noticed


class RecorderLike(Protocol):
    def run(self, instruments: list[Instrument], mode: str = "ticker") -> RunSummary: ...

    def close(self) -> None: ...


@dataclass
class DaemonResult:
    windows: int = 0
    runs: list[RunSummary] = field(default_factory=list)
    stopped: str = ""  # why the daemon ended


class Daemon:
    def __init__(self, calendar: MarketCalendar, make_recorder: Callable[[], RecorderLike], *,
                 ensure_token: Callable[[timedelta], object] | None = None,
                 after_window: Callable[[Window], object] | None = None,
                 log: Callable[[str], None] = lambda text: None,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC),
                 sleep: Callable[[float], object] | None = None,
                 lead: timedelta = LEAD, tail: timedelta = TAIL, max_restarts: int = 5,
                 restart_wait: tuple[float, float] = (5.0, 60.0), token_margin: timedelta = timedelta(minutes=30)):
        self.calendar, self.make_recorder = calendar, make_recorder
        self.ensure_token, self.after_window, self.log = ensure_token, after_window, log
        self._now, self.lead, self.tail = now, lead, tail
        self.max_restarts, self.restart_wait, self.token_margin = max_restarts, restart_wait, token_margin
        self._stop = threading.Event()
        self._sleep = sleep or self._stop.wait
        self._recorder: RecorderLike | None = None

    def stop(self) -> None:
        self._stop.set()
        recorder = self._recorder
        if recorder is not None:
            recorder.close()

    def run(self, instruments: Iterable[Instrument], mode: str = "quote", *, once: bool = False) -> DaemonResult:
        """Record every session until stopped; with ``once``, only the next (or current) one."""
        instruments = list(instruments)
        segments = {i.exchange_segment for i in instruments}
        result = DaemonResult()
        while not self._stop.is_set():
            window = next_window(self.calendar, segments, self._now(), lead=self.lead, tail=self.tail)
            if window is None:
                result.stopped = "the calendar has no further sessions"
                break
            if not self._wait_for(window):
                break
            problem = self._record(window, instruments, mode, result)
            result.windows += 1
            self._finish_window(window)
            if problem or once:
                result.stopped = problem or "once"
                break
        result.stopped = result.stopped or "stopped"
        return result

    def _wait_for(self, window: Window) -> bool:
        announced = False
        while not self._stop.is_set():
            remaining = (window.start - self._now()).total_seconds()
            if remaining <= 0:
                return True
            if not announced:
                self.log(f"Next session {window.describe()}; recording starts {window.start.astimezone(IST):%H:%M} IST.")
                announced = True
            self._sleep(min(remaining, CHUNK_SECONDS))
        return False

    def _record(self, window: Window, instruments: list[Instrument], mode: str, result: DaemonResult) -> str:
        """Record one window; returns why it could not be completed, or an empty string."""
        if self.ensure_token is not None:
            needed = window.end - max(self._now(), window.start) + self.token_margin
            try:
                self.ensure_token(needed)
            except VendorError as exc:
                self.log(f"Token check failed: {exc}")
                return f"token: {exc}"
        restarts = 0
        while not self._stop.is_set() and self._now() < window.end:
            problem = self._run_once(window, instruments, mode, result)
            if self._stop.is_set() or self._now() >= window.end:
                break
            if problem.startswith("fatal: "):
                return problem[len("fatal: "):]
            restarts += 1
            if restarts > self.max_restarts:
                return f"gave up after {self.max_restarts} restarts: {problem}"
            wait = min(self.restart_wait[0] * 2 ** (restarts - 1), self.restart_wait[1])
            self.log(f"Recording stopped early ({problem}); restarting in {wait:.0f} s ({restarts}/{self.max_restarts}).")
            self._sleep(wait)
        return ""

    def _run_once(self, window: Window, instruments: list[Instrument], mode: str, result: DaemonResult) -> str:
        """One recorder run, until it stops. Returns why it stopped; ``fatal: `` marks a reason not worth retrying."""
        recorder = self._recorder = self.make_recorder()
        timer = threading.Timer(max((window.end - self._now()).total_seconds(), 0.0), recorder.close)
        timer.daemon = True
        timer.start()
        try:
            summary = recorder.run(instruments, mode)
        except Exception as exc:  # noqa: BLE001 - e.g. storage down at the start: retried, not fatal
            return f"{type(exc).__name__}: {exc}"
        finally:
            timer.cancel()
            self._recorder = None
        result.runs.append(summary)
        self.log(f"Run {summary.run_id} {summary.status}: {summary.totals['ticks']} ticks, "
                 f"{summary.totals['dropped']} dropped.")
        if isinstance(summary.feed_error, (VendorError, ValueError)):
            return f"fatal: {summary.feed_error}"
        return summary.error or "the feed ended early"

    def _finish_window(self, window: Window) -> None:
        if self.after_window is None:
            return
        try:
            self.after_window(window)
        except Exception as exc:  # noqa: BLE001 - housekeeping must not end the daemon
            self.log(f"After-session housekeeping failed: {type(exc).__name__}: {exc}")
