from datetime import UTC, datetime, timedelta

from tradingagents.services import fred_scheduler, yahoo_scheduler


class Connection:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_yahoo_scheduler_is_due_after_0800_and_only_once(monkeypatch):
    moment = datetime(2026, 12, 4, 3, 0, tzinfo=UTC)  # 08:30 IST
    monkeypatch.setattr(yahoo_scheduler.db, "connect", lambda *_: Connection())
    monkeypatch.setattr(yahoo_scheduler, "tracked_cross_market_sync", lambda *a, **k: object())
    monkeypatch.setattr(yahoo_scheduler, "tracked_watchlist_daily_sync", lambda *a, **k: object())
    monkeypatch.setattr(yahoo_scheduler.dashboard, "overview", lambda *a, **k: type(
        "Overview", (), {"rows": [], "as_of": moment})())
    monkeypatch.setattr(yahoo_scheduler, "save_response", lambda *a, **k: 1)
    scheduler = yahoo_scheduler.Scheduler("unused", now=lambda: moment)
    assert scheduler._due(moment)
    scheduler._run_once()
    assert not scheduler._due(moment)


def test_yahoo_scheduler_retries_but_does_not_block_other_job(monkeypatch):
    moment = datetime(2026, 12, 4, 3, 0, tzinfo=UTC)
    calls = []
    monkeypatch.setattr(yahoo_scheduler.db, "connect", lambda *_: Connection())
    monkeypatch.setattr(yahoo_scheduler, "tracked_cross_market_sync",
                        lambda *a, **k: calls.append("cross"))
    def fail_watch(*args, **kwargs):
        calls.append("watch")
        raise ValueError("unsupported")
    monkeypatch.setattr(yahoo_scheduler, "tracked_watchlist_daily_sync", fail_watch)
    scheduler = yahoo_scheduler.Scheduler("unused", now=lambda: moment)
    scheduler._run_once()
    assert calls == ["cross", "watch"]
    assert scheduler.next_try == moment + timedelta(minutes=30)


def test_fred_scheduler_does_nothing_without_a_key(monkeypatch):
    moment = datetime(2026, 12, 4, 3, 10, tzinfo=UTC)
    monkeypatch.setattr(fred_scheduler.fred, "get_api_key", lambda: (_ for _ in ()).throw(
        fred_scheduler.fred.FredNotConfiguredError("no key")))
    scheduler = fred_scheduler.Scheduler("unused", now=lambda: moment)
    assert not scheduler._due(moment)


def test_fred_scheduler_tracks_configured_series_once(monkeypatch):
    moment = datetime(2026, 12, 4, 3, 10, tzinfo=UTC)
    calls = []
    monkeypatch.setattr(fred_scheduler.fred, "get_api_key", lambda: "configured")
    monkeypatch.setattr(fred_scheduler.db, "connect", lambda *_: Connection())
    monkeypatch.setattr(fred_scheduler, "tracked_fred_sync", lambda *a, **k: calls.append(k["series"]))
    scheduler = fred_scheduler.Scheduler("unused", now=lambda: moment)
    scheduler._run_once()
    assert calls == [fred_scheduler.configured_series()]
    assert not scheduler._due(moment)
