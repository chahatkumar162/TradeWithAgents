import sys
from enum import StrEnum
from typing import Annotated

import typer
from rich.markup import escape

from cli.display import console
from cli.models import AnalystType, AssetType
from cli.prompts import filter_analysts_for_asset_type, parse_analysts
from cli.run import run_analysis
from tradingagents.backtest import iter_grid, run_backtest, summarize
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.llm_clients.openai_client import SIGNED_IN_PROVIDERS
from tradingagents.portfolio import load_portfolio

# prompt_toolkit's win32 output module is importable only on Windows (it asserts
# the platform at import time), so gate on the platform rather than catching the
# failure — that way a genuinely broken prompt_toolkit on Windows still surfaces
# instead of silently disabling the handler below. Off Windows this stays an
# empty tuple, which `except` accepts and never matches (#1138).
if sys.platform == "win32":  # pragma: no cover - platform dependent
    from prompt_toolkit.output.win32 import NoConsoleScreenBufferError

    _NO_CONSOLE_ERRORS: tuple[type[BaseException], ...] = (NoConsoleScreenBufferError,)
else:
    _NO_CONSOLE_ERRORS = ()

app = typer.Typer(
    name="TradingAgents",
    help="TradingAgents CLI: Multi-Agents LLM Financial Trading Framework",
    add_completion=True,  # Enable shell completion
)


@app.callback(invoke_without_command=True)
def analyze(
    ctx: typer.Context,
    checkpoint: bool | None = typer.Option(
        None,
        "--checkpoint/--no-checkpoint",
        help="Enable/disable checkpoint-resume (save state after each node so a "
        "crashed run can resume). Omit to honor TRADINGAGENTS_CHECKPOINT_ENABLED.",
    ),
    clear_checkpoints: bool = typer.Option(
        False,
        "--clear-checkpoints",
        help="Delete all saved checkpoints before running (force fresh start).",
    ),
    portfolio: str = typer.Option(
        None,
        "--portfolio",
        help="JSON file with current holdings and cash, so the trader, risk and "
        "portfolio agents size against your actual position.",
    ),
    ticker: str = typer.Option(None, "--ticker", help="Ticker to analyze, e.g. NVDA or 0700.HK; skips the prompt"),
    date: str = typer.Option(None, "--date", help="Analysis date, YYYY-MM-DD; skips the prompt"),
    analysts: str = typer.Option(
        None, "--analysts", help="Comma-separated analysts, e.g. market,news; skips the prompt"
    ),
    save: bool | None = typer.Option(
        None, "--save/--no-save", help="Save the report under results_dir without asking"
    ),
    show: bool | None = typer.Option(
        None, "--show/--no-show", help="Show the full report at the end without asking"
    ),
    html: bool | None = typer.Option(
        None, "--html/--no-html",
        help="Save the report as one HTML page too, complete_report.html, without asking (default: yes)",
    ),
):
    """Run an analysis. This is what a bare `tradingagents` does.

    Flags answer their questions; with provider, models, depth and language also
    set through TRADINGAGENTS_* variables, the run asks nothing.
    """
    if ctx.invoked_subcommand is not None:
        return
    if clear_checkpoints:
        from tradingagents.graph.checkpointer import clear_all_checkpoints
        n = clear_all_checkpoints(DEFAULT_CONFIG["data_cache_dir"])
        console.print(f"[yellow]Cleared {n} checkpoint(s).[/yellow]")
    portfolio_context = None
    if portfolio:
        try:
            portfolio_context = load_portfolio(portfolio)
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1) from None

    try:
        flags = {"ticker": ticker, "date": date, "analysts": analysts, "save": save, "show": show, "html": html}
        run_analysis(checkpoint=checkpoint, portfolio=portfolio_context, flags=flags)
    except _NO_CONSOLE_ERRORS:
        # A terminal with no console buffer cannot host the interactive prompts.
        # Emit one actionable line on stderr instead of a prompt_toolkit
        # traceback; plain text, since rich may not render here either (#1138).
        typer.echo(
            "Error: no Windows console available. The interactive CLI needs a real "
            "console buffer — run it from Windows Terminal, PowerShell, or cmd.exe "
            "rather than a piped or embedded terminal.",
            err=True,
        )
        raise typer.Exit(code=1) from None


@app.command()
def backtest(
    tickers: str = typer.Argument(..., help="Comma-separated tickers, e.g. NVDA,AAPL"),
    start: str = typer.Option(..., "--start", help="First analysis date, YYYY-MM-DD"),
    end: str = typer.Option(..., "--end", help="Last analysis date, YYYY-MM-DD"),
    every: int = typer.Option(7, "--every", help="Days between analysis dates"),
    analysts: str = typer.Option(
        None, "--analysts", help="Comma-separated analysts to run: market, sentiment, news, fundamentals; omit for all the asset type allows"
    ),
    asset_type: str = typer.Option("stock", "--asset-type", help="stock or crypto"),
    portfolio: str = typer.Option(
        None, "--portfolio", help="JSON file with holdings and cash, held constant across the grid"
    ),
    run_id: str = typer.Option(
        None, "--run-id", help="Continue an earlier sweep: its cells are skipped and its log reused"
    ),
):
    """Score past decisions over a grid of tickers and dates."""

    try:
        dates = iter_grid(start, end, every)
        book = load_portfolio(portfolio) if portfolio else None
        kind = AssetType(asset_type.strip().lower())
        # The analysts are named and checked as for an analysis; without a
        # choice, every analyst the asset type allows runs.
        chosen = (parse_analysts(analysts, kind) if analysts
                  else filter_analysts_for_asset_type(list(AnalystType), kind))
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from None

    names = [t.strip() for t in tickers.split(",") if t.strip()]
    if not names:
        console.print("[red]No ticker to analyze; pass them comma-separated, e.g. NVDA,AAPL[/red]")
        raise typer.Exit(code=1)

    def show_progress(done, total, ticker, date):
        console.print(f"[dim][{done}/{total}] {ticker} {date}[/dim]")

    kwargs = {"asset_type": kind.value, "portfolio": book, "run_id": run_id, "progress": show_progress,
              "selected_analysts": [a.value for a in chosen]}

    try:
        result = run_backtest(names, dates, DEFAULT_CONFIG, **kwargs)
    except Exception as exc:  # a missing key or an unknown analyst is a setup error
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from None
    console.print(summarize(result).render())
    console.print(f"\nRan {result.cells_run} cells, skipped {result.skipped}. Log: {result.log_path}")
    console.print(f"Continue or settle this sweep: --run-id {result.run_id}")
    for ticker, date, reason in result.failures:
        console.print(f"[yellow]failed:[/yellow] {ticker} {date}: {reason}")
    for ticker, reason in result.settlement_failures:
        console.print(f"[yellow]unsettled:[/yellow] {ticker}: {reason}")


# The plans `login` and `logout` take: the providers signed in to, not keyed.
Plan = StrEnum("Plan", {name: name for name in SIGNED_IN_PROVIDERS})


@app.command()
def login(plan: Annotated[Plan, typer.Argument(help="The plan to sign in with")]):
    """Sign in with your ChatGPT Plus or Pro plan, for the chatgpt provider."""
    from tradingagents.llm_clients import chatgpt_auth

    try:
        # One unwrapped line, so the sign-in address can be copied whole.
        email = chatgpt_auth.sign_in(
            say=lambda line: console.print(line, soft_wrap=True, markup=False, highlight=False))
    except chatgpt_auth.ChatGPTAuthError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    console.print(f"[green]Signed in to ChatGPT as {escape(email)}.[/green]")


@app.command()
def logout(plan: Annotated[Plan, typer.Argument(help="The plan to sign out of")]):
    """Sign out of your ChatGPT plan: revoke this machine's access and forget it."""
    from tradingagents.llm_clients import chatgpt_auth

    outcome = chatgpt_auth.sign_out()
    if outcome == "revoked":
        console.print("Signed out of ChatGPT.")
    elif outcome == "forgotten":
        console.print("[yellow]Signed out here, but OpenAI could not be reached to revoke the sign-in; "
                      "it stays valid at OpenAI until it expires.[/yellow]")
    else:
        console.print("Not signed in to ChatGPT.")


@app.command("dhan-check")
def dhan_check():
    """Check your Dhan token and Data API access. Read-only; places no orders."""
    from tradingagents.dataflows.errors import VendorError
    from tradingagents.dataflows.vendors import dhan

    try:
        status = dhan.check_connection()
    except VendorError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None

    console.print(f"Dhan client: {escape(status.client_id)}")
    console.print(f"Token valid until: {escape(status.token_valid_until or 'not reported')}")
    console.print(f"Active segments: {escape(', '.join(status.active_segments) or 'none reported')}")
    console.print(f"Data API plan: {escape(status.data_plan or 'not reported')}, "
                  f"valid until {escape(status.data_valid_until or 'not reported')}")
    for warning in status.warnings:
        console.print(f"[yellow]{escape(warning)}[/yellow]")
    if not status.data_api_active:
        console.print("[red]Data API plan is not active; market-data calls will fail until it is subscribed.[/red]")
        raise typer.Exit(code=1)
    console.print(f"[green]Data API active until {escape(status.data_valid_until or 'not reported')}.[/green]")


@app.command("dhan-token")
def dhan_token_status():
    """Show which Dhan token is in use and when it expires. Never prints the token or any secret."""
    import os
    from datetime import UTC, datetime

    from tradingagents.dataflows.vendors import dhan_token
    from tradingagents.market.calendar import IST

    found = dhan_token.current()
    if found is None:
        console.print("[red]No usable Dhan token: none is set, or it has expired. "
                      "Paste a new one into .env or run `tradingagents dhan-token-refresh`.[/red]")
        raise typer.Exit(code=1)
    where = "DHAN_ACCESS_TOKEN (.env or environment)" if found.source == "env" else str(dhan_token.token_path())
    if found.expires_at is None:
        left = "expiry not readable, so it is never renewed automatically"
    else:
        hours = (found.expires_at - datetime.now(UTC)).total_seconds() / 3600
        left = f"expires {found.expires_at.astimezone(IST):%Y-%m-%d %H:%M} IST, {hours:.1f} h left"
    console.print(f"Token in use: {escape(where)}; {left}.")
    generate = bool(os.getenv("DHAN_PIN") and os.getenv("DHAN_TOTP_SECRET"))
    console.print("A new token can be generated unattended (DHAN_PIN and DHAN_TOTP_SECRET are set)." if generate
                  else "Unattended generation is off (DHAN_PIN and DHAN_TOTP_SECRET are not set); renewing still works.")


@app.command("dhan-token-refresh")
def dhan_token_refresh(
    min_hours: float = typer.Option(12.0, "--min-hours", min=0.5,
                                    help="Renew or generate when less than this many hours are left"),
):
    """Renew the Dhan token while it is active, or generate one with TOTP if that is set up."""
    from datetime import timedelta

    from tradingagents.dataflows.errors import VendorError
    from tradingagents.dataflows.vendors import dhan_auth
    from tradingagents.market.calendar import IST

    try:
        status = dhan_auth.ensure_token(timedelta(hours=min_hours))
    except (VendorError, OSError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    until = "an unreadable expiry" if status.expires_at is None else f"{status.expires_at.astimezone(IST):%Y-%m-%d %H:%M} IST"
    console.print(f"Token {status.action}; in use from {status.source}, valid until {until}.")


@app.command("dhan-resolve")
def dhan_resolve(
    underlying: str = typer.Argument(..., help="Underlying symbol, e.g. NIFTY, SENSEX or TCS"),
    file: str = typer.Option(None, "--file", help="Use this instrument CSV instead of downloading today's"),
    on: str = typer.Option(None, "--date", help="Treat this YYYY-MM-DD as today (default: today in India)"),
):
    """Look up Dhan security IDs, nearest future, expiries and lot size. Needs no token."""
    from datetime import date, datetime

    import pytz

    from tradingagents.dataflows.errors import VendorError
    from tradingagents.dataflows.vendors import dhan_instruments as di

    try:
        today = date.fromisoformat(on) if on else datetime.now(pytz.timezone("Asia/Kolkata")).date()
    except ValueError:
        console.print("[red]--date must be YYYY-MM-DD, e.g. 2026-10-26[/red]")
        raise typer.Exit(code=1) from None

    try:
        master = di.load_master(file) if file else di.get_master(DEFAULT_CONFIG["data_cache_dir"], today)
    except (VendorError, OSError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None

    def show(text):
        console.print(escape(text), soft_wrap=True, highlight=False)

    found = False
    try:
        index = master.find_index(underlying)
        show(f"Index: {index.display_name or index.symbol} -> {index.exchange_segment}, security ID {index.security_id}")
        found = True
    except di.InstrumentResolutionError:
        pass
    try:
        future = master.future(underlying, today)
        show(f"Nearest future: {future.display_name or future.symbol} -> {future.exchange_segment}, "
             f"security ID {future.security_id}, expiry {future.expiry}, lot size {future.lot_size}")
        show("Future expiries: " + ", ".join(str(d) for d in master.expiries(underlying, "future", today)))
        found = True
    except di.InstrumentResolutionError as exc:
        show(f"Future: {exc}")
    option_expiries = master.expiries(underlying, "option", today)
    if option_expiries:
        show("Option expiries: " + ", ".join(str(d) for d in option_expiries))
    show(f"Instruments loaded: {len(master)} ({master.skipped} rows skipped as unmapped or unparseable)")
    if not found:
        raise typer.Exit(code=1)


def _feed_instrument(master, name: str, today, future: bool):
    from tradingagents.dataflows.vendors import dhan_instruments as di

    if future:
        return master.future(name, today)
    try:
        return master.find_index(name)
    except di.InstrumentResolutionError:
        return master.find_equity(name)


def _feed_line(event, names: dict) -> str:
    from tradingagents.market.calendar import IST
    from tradingagents.market.models import FeedNotice, OpenInterest, Tick

    if isinstance(event, FeedNotice):
        where = f" {names.get((event.exchange_segment, event.security_id), '')}".rstrip()
        return f"{event.at.astimezone(IST):%H:%M:%S} NOTICE {event.kind}{where}: {event.detail}"
    name = names.get((event.exchange_segment, event.security_id), "?")
    if isinstance(event, Tick):
        extra = "".join(f"  {label} {value}" for label, value in
                        (("vol", event.volume), ("oi", event.oi), ("bid", event.bid), ("ask", event.ask))
                        if value is not None)
        return (f"{event.received_time.astimezone(IST):%H:%M:%S.%f}"[:-3]
                + f" {name} {event.ltp}  traded {event.exchange_time.astimezone(IST):%H:%M:%S}"
                  f" (age {event.age_seconds:.1f}s){extra}")
    if isinstance(event, OpenInterest):
        return f"{event.received_time.astimezone(IST):%H:%M:%S} {name} open interest {event.oi}"
    return f"{event.received_time.astimezone(IST):%H:%M:%S} {name} previous close {event.price}, OI {event.oi}"


@app.command("indicators-compute")
def indicators_compute(
    symbol: str = typer.Argument(..., help="Index or stock symbol, e.g. NIFTY, TCS"),
    timeframes: str = typer.Option("1m,5m,15m,25m,60m,1d,1w,1mo,1q,1y", "--timeframes",
                                   help="Comma-separated timeframes to compute"),
    provider_name: str = typer.Option("dhan", "--provider", help="Whose stored candles to use: dhan or yfinance"),
    segment: str = typer.Option(None, "--segment", help="Pick one segment, e.g. BSE_EQ"),
    future: bool = typer.Option(False, "--future", help="Use the nearest future on SYMBOL instead"),
):
    """Compute EMA 20/50/200, RSI 14, ATR 14 and (traded, intraday) VWAP from stored candles and store them."""
    from datetime import UTC, datetime

    import psycopg

    from tradingagents.analysis.snapshot import snapshot
    from tradingagents.market.calendar import MarketCalendar
    from tradingagents.market.models import Interval
    from tradingagents.store import db, instruments

    try:
        wanted = [Interval(t.strip()) for t in timeframes.split(",") if t.strip()]
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    if not wanted:
        console.print("[red]--timeframes is empty[/red]")
        raise typer.Exit(code=1)
    now = datetime.now(UTC)
    done = 0
    try:
        with _db_connect() as conn:
            found = ([instruments.nearest_future(conn, symbol, _india_today(None))] if future
                     else instruments.find_underlying(conn, symbol, segment))
            if not found or found[0] is None:
                console.print(f"[red]No current instrument for {escape(symbol)!r}.[/red]")
                raise typer.Exit(code=1)
            inst = found[0]
            console.print(f"Instrument: {escape(inst.display_name or inst.symbol)} ({inst.exchange_segment} {inst.security_id})")
            for tf in wanted:
                try:
                    result = snapshot(conn, provider_name, inst, tf, calendar=MarketCalendar(), now=now)
                except ValueError as exc:  # e.g. no calendar for the year of an intraday candle
                    console.print(f"  {tf}: [yellow]skipped: {escape(str(exc))}[/yellow]")
                    continue
                if result.skipped:
                    console.print(f"  {tf}: [yellow]skipped: {escape(result.skipped)}[/yellow]")
                    continue
                done += 1
                console.print(f"  {tf} (from {result.base}): {result.bars} bars; {result.inserted} new, "
                              f"{result.updated} updated, {result.unchanged} unchanged")
                if result.vwap_note:
                    console.print(f"    no VWAP: {escape(result.vwap_note)}")
    except psycopg.errors.UndefinedTable:
        console.print("[red]The indicator table is missing; run `tradingagents db-migrate`.[/red]")
        raise typer.Exit(code=1) from None
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if not done:
        console.print("[red]Nothing was computed; run `candles-backfill` first.[/red]")
        raise typer.Exit(code=1)


@app.command("indicators-show")
def indicators_show(
    symbol: str = typer.Argument(..., help="Index or stock symbol, e.g. NIFTY, TCS"),
    timeframe: str = typer.Option("1d", "--timeframe", help="1m 5m 15m 25m 60m 1d 1w 1mo 1q 1y"),
    provider_name: str = typer.Option("dhan", "--provider", help="Whose stored candles were used: dhan or yfinance"),
    segment: str = typer.Option(None, "--segment", help="Pick one segment, e.g. BSE_EQ"),
    future: bool = typer.Option(False, "--future", help="Use the nearest future on SYMBOL instead"),
    limit: int = typer.Option(10, "--limit", min=1, help="Show the last N bars"),
):
    """Show the stored technical snapshot of the latest bars (run `indicators-compute` first)."""
    import psycopg
    from rich.table import Table

    from tradingagents.analysis.technical import NAMES
    from tradingagents.market import aggregate as agg
    from tradingagents.market.calendar import IST
    from tradingagents.market.models import Interval
    from tradingagents.store import db, instruments
    from tradingagents.store import indicators as stored

    try:
        tf = Interval(timeframe)
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    try:
        with _db_connect() as conn:
            found = ([instruments.nearest_future(conn, symbol, _india_today(None))] if future
                     else instruments.find_underlying(conn, symbol, segment))
            if not found or found[0] is None:
                console.print(f"[red]No current instrument for {escape(symbol)!r}.[/red]")
                raise typer.Exit(code=1)
            inst = found[0]
            rows = stored.read_table(conn, provider_name, inst.exchange_segment, inst.security_id, tf, limit)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if not rows:
        console.print(f"[yellow]No stored {tf} indicators from {escape(provider_name)} for "
                      f"{escape(inst.display_name or inst.symbol)}; run `indicators-compute` first.[/yellow]")
        raise typer.Exit(code=1)
    table = Table(title=f"{inst.display_name or inst.symbol} {tf} indicators ({provider_name})")
    table.add_column("Start (IST)")
    for name in NAMES:
        table.add_column(name, justify="right")
    stamp = "%Y-%m-%d" if tf in (Interval.D1, *agg.FROM_DAILY) else "%Y-%m-%d %H:%M"
    for start, values in rows:
        table.add_row(start.astimezone(IST).strftime(stamp),
                      *(f"{values[n][0]:.2f}" if n in values else "-" for n in NAMES))
    console.print(table)
    console.print("'-' means not defined yet (too few bars) or not applicable. Values rest on all stored history.")


@app.command("levels-compute")
def levels_compute(
    symbol: str = typer.Argument(..., help="Index or stock symbol, e.g. NIFTY, TCS"),
    timeframes: str = typer.Option("1d,1w,1mo,5m,15m,60m", "--timeframes", help="Comma-separated timeframes"),
    windows: str = typer.Option("3,8", "--windows", help="Bars each side a pivot must beat, comma-separated"),
    provider_name: str = typer.Option("dhan", "--provider", help="Whose stored candles to use: dhan or yfinance"),
    segment: str = typer.Option(None, "--segment", help="Pick one segment, e.g. BSE_EQ"),
    future: bool = typer.Option(False, "--future", help="Use the nearest future on SYMBOL instead"),
):
    """Find confirmed swing highs and lows (support and resistance candidates) in stored candles and store them."""
    from datetime import UTC, datetime

    import psycopg

    from tradingagents.analysis.level_snapshot import level_snapshot
    from tradingagents.market.calendar import MarketCalendar
    from tradingagents.market.models import Interval
    from tradingagents.store import db, instruments

    try:
        wanted = [Interval(t.strip()) for t in timeframes.split(",") if t.strip()]
        sizes = tuple(int(w) for w in windows.split(",") if w.strip())
        if not wanted or not sizes or min(sizes) < 1:
            raise ValueError
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}; windows are whole numbers "
                      "of at least 1.[/red]")
        raise typer.Exit(code=1) from None
    now = datetime.now(UTC)
    done = 0
    try:
        with _db_connect() as conn:
            found = ([instruments.nearest_future(conn, symbol, _india_today(None))] if future
                     else instruments.find_underlying(conn, symbol, segment))
            if not found or found[0] is None:
                console.print(f"[red]No current instrument for {escape(symbol)!r}.[/red]")
                raise typer.Exit(code=1)
            inst = found[0]
            console.print(f"Instrument: {escape(inst.display_name or inst.symbol)} ({inst.exchange_segment} {inst.security_id})")
            for tf in wanted:
                try:
                    result = level_snapshot(conn, provider_name, inst, tf, calendar=MarketCalendar(), now=now,
                                            windows=sizes)
                except ValueError as exc:  # e.g. no calendar for the year of an intraday candle
                    console.print(f"  {tf}: [yellow]skipped: {escape(str(exc))}[/yellow]")
                    continue
                if result.skipped:
                    console.print(f"  {tf}: [yellow]skipped: {escape(result.skipped)}[/yellow]")
                    continue
                done += 1
                console.print(f"  {tf} (from {result.base}): {result.bars} bars")
                for w in result.windows:
                    console.print(f"    window {w.window}: {w.levels} swings, {w.active} unbroken; {w.inserted} new, "
                                  f"{w.updated} updated, {w.unchanged} unchanged, {w.removed} removed")
    except psycopg.errors.UndefinedTable:
        console.print("[red]The levels table is missing; run `tradingagents db-migrate`.[/red]")
        raise typer.Exit(code=1) from None
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if not done:
        console.print("[red]Nothing was computed; run `candles-backfill` first.[/red]")
        raise typer.Exit(code=1)


@app.command("levels-show")
def levels_show(
    symbol: str = typer.Argument(..., help="Index or stock symbol, e.g. NIFTY, TCS"),
    timeframe: str = typer.Option("1d", "--timeframe", help="1m 5m 15m 25m 60m 1d 1w 1mo 1q 1y"),
    window: int = typer.Option(3, "--window", min=1, help="Which swing window to show"),
    provider_name: str = typer.Option("dhan", "--provider", help="Whose stored candles were used: dhan or yfinance"),
    segment: str = typer.Option(None, "--segment", help="Pick one segment, e.g. BSE_EQ"),
    future: bool = typer.Option(False, "--future", help="Use the nearest future on SYMBOL instead"),
    limit: int = typer.Option(12, "--limit", min=1, help="Show the levels closest to the last close"),
    show_all: bool = typer.Option(False, "--all", help="Include broken levels"),
):
    """Show the stored swing levels around the last close, with when each became known."""
    from datetime import UTC, datetime

    import psycopg
    from rich.table import Table

    from tradingagents.analysis.levels import active_as_of, nearest
    from tradingagents.market import aggregate as agg
    from tradingagents.market.calendar import IST, MarketCalendar
    from tradingagents.market.models import Interval
    from tradingagents.market.series import load_bars
    from tradingagents.store import db, instruments
    from tradingagents.store import levels as stored

    try:
        tf = Interval(timeframe)
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    now = datetime.now(UTC)
    try:
        with _db_connect() as conn:
            found = ([instruments.nearest_future(conn, symbol, _india_today(None))] if future
                     else instruments.find_underlying(conn, symbol, segment))
            if not found or found[0] is None:
                console.print(f"[red]No current instrument for {escape(symbol)!r}.[/red]")
                raise typer.Exit(code=1)
            inst = found[0]
            levels = stored.read_levels(conn, provider_name, inst.exchange_segment, inst.security_id, tf, window)
            bars, _ = load_bars(conn, provider_name, inst, tf, calendar=MarketCalendar(), now=now)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if not levels or not bars:
        console.print(f"[yellow]No stored {tf} swing levels (window {window}) from {escape(provider_name)} for "
                      f"{escape(inst.display_name or inst.symbol)}; run `levels-compute` first.[/yellow]")
        raise typer.Exit(code=1)

    last = bars[-1].candle.close
    active = active_as_of(levels, now)
    support, resistance = nearest(active, last)
    stamp = "%Y-%m-%d" if tf in (Interval.D1, *agg.FROM_DAILY) else "%Y-%m-%d %H:%M"

    def when(moment):
        return moment.astimezone(IST).strftime("%Y-%m-%d %H:%M")

    chosen = sorted(levels if show_all else active, key=lambda lv: abs(lv.price - last))[:limit]
    table = Table(title=f"{inst.display_name or inst.symbol} {tf} swing levels, window {window} ({provider_name})")
    for column in ("Level", "Kind", "Pivot bar (IST)", "Known from (IST)", "Status"):
        table.add_column(column, justify="right" if column == "Level" else "left")
    for lv in sorted(chosen, key=lambda lv: -lv.price):
        table.add_row(f"{lv.price:.2f}", "swing high" if lv.kind == "high" else "swing low",
                      lv.pivot_start.astimezone(IST).strftime(stamp), when(lv.confirmed_at),
                      "unbroken" if lv.broken_at is None else f"broken {when(lv.broken_at)}")
    console.print(table)
    console.print(f"Last close {last:.2f}. Nearest support: "
                  + (f"{support.price:.2f} (known from {when(support.confirmed_at)})" if support else "none")
                  + ". Nearest resistance: "
                  + (f"{resistance.price:.2f} (known from {when(resistance.confirmed_at)})" if resistance else "none")
                  + ".", highlight=False, soft_wrap=True)
    console.print(f"{len(active)} unbroken of {len(levels)} stored swings. A level is only usable from its "
                  "'Known from' time: it needs the bars after the pivot to have closed.", highlight=False)


@app.command("patterns-registry")
def patterns_registry():
    """List the pattern detectors, their versions and exact parameters. Needs no database."""
    from tradingagents.analysis.patterns.registry import DETECTORS

    for (name, version), spec in sorted(DETECTORS.items()):
        console.print(f"{escape(name)} {escape(version)} (parameters {spec.params_hash}): {escape(spec.description)}",
                      highlight=False, soft_wrap=True)
        for key, value in spec.params.items():
            console.print(f"    {escape(key)} = {value}", highlight=False)


@app.command("patterns-compute")
def patterns_compute(
    symbol: str = typer.Argument(..., help="Index or stock symbol, e.g. NIFTY, TCS"),
    timeframes: str = typer.Option("1d,1w,5m,15m,60m", "--timeframes", help="Comma-separated timeframes"),
    provider_name: str = typer.Option("dhan", "--provider", help="Whose stored candles to use: dhan or yfinance"),
    segment: str = typer.Option(None, "--segment", help="Pick one segment, e.g. BSE_EQ"),
    future: bool = typer.Option(False, "--future", help="Use the nearest future on SYMBOL instead"),
):
    """Run the breakout/retest detector over stored candles and store the events it finds."""
    from datetime import UTC, datetime

    import psycopg

    from tradingagents.analysis.pattern_snapshot import pattern_snapshot
    from tradingagents.market.calendar import MarketCalendar
    from tradingagents.market.models import Interval
    from tradingagents.store import db, instruments

    try:
        wanted = [Interval(t.strip()) for t in timeframes.split(",") if t.strip()]
        if not wanted:
            raise ValueError
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    now = datetime.now(UTC)
    done = 0
    try:
        with _db_connect() as conn:
            found = ([instruments.nearest_future(conn, symbol, _india_today(None))] if future
                     else instruments.find_underlying(conn, symbol, segment))
            if not found or found[0] is None:
                console.print(f"[red]No current instrument for {escape(symbol)!r}.[/red]")
                raise typer.Exit(code=1)
            inst = found[0]
            console.print(f"Instrument: {escape(inst.display_name or inst.symbol)} ({inst.exchange_segment} {inst.security_id})")
            for tf in wanted:
                try:
                    result = pattern_snapshot(conn, provider_name, inst, tf, calendar=MarketCalendar(), now=now)
                except ValueError as exc:  # e.g. no calendar for the year of an intraday candle
                    console.print(f"  {tf}: [yellow]skipped: {escape(str(exc))}[/yellow]")
                    continue
                if result.skipped:
                    console.print(f"  {tf}: [yellow]skipped: {escape(result.skipped)}[/yellow]")
                    continue
                done += 1
                console.print(f"  {tf} (from {result.base}): {result.bars} bars, {result.events} events "
                              f"({result.active} not failed); {result.inserted} new, {result.updated} updated, "
                              f"{result.unchanged} unchanged, {result.removed} removed", highlight=False, soft_wrap=True)
                console.print("      " + ", ".join(f"{n} {e}/{h}" for n, (e, h) in result.by_detector.items())
                              + "  (events/not failed)", highlight=False, soft_wrap=True)
    except psycopg.errors.UndefinedTable:
        console.print("[red]The pattern tables are missing; run `tradingagents db-migrate`.[/red]")
        raise typer.Exit(code=1) from None
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if not done:
        console.print("[red]Nothing was computed; run `candles-backfill` first.[/red]")
        raise typer.Exit(code=1)


@app.command("patterns-show")
def patterns_show(
    symbol: str = typer.Argument(..., help="Index or stock symbol, e.g. NIFTY, TCS"),
    timeframe: str = typer.Option("1d", "--timeframe", help="1m 5m 15m 25m 60m 1d 1w 1mo 1q 1y"),
    provider_name: str = typer.Option("dhan", "--provider", help="Whose stored candles were used: dhan or yfinance"),
    segment: str = typer.Option(None, "--segment", help="Pick one segment, e.g. BSE_EQ"),
    future: bool = typer.Option(False, "--future", help="Use the nearest future on SYMBOL instead"),
    limit: int = typer.Option(10, "--limit", min=1, help="Show the newest N events"),
    active: bool = typer.Option(False, "--active", help="Only events that have not failed"),
    pattern: str = typer.Option(None, "--pattern", help="Only this pattern, e.g. double_top or hammer"),
    detector: str = typer.Option(None, "--detector", help="Only this detector, e.g. candlesticks (`patterns-registry`)"),
):
    """Show stored pattern events, newest first, with when each became known and what would fail it."""
    import psycopg
    from rich.table import Table

    from tradingagents.market.calendar import IST
    from tradingagents.market.models import Interval
    from tradingagents.store import db, instruments
    from tradingagents.store import patterns as stored

    try:
        tf = Interval(timeframe)
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    try:
        with _db_connect() as conn:
            found = ([instruments.nearest_future(conn, symbol, _india_today(None))] if future
                     else instruments.find_underlying(conn, symbol, segment))
            if not found or found[0] is None:
                console.print(f"[red]No current instrument for {escape(symbol)!r}.[/red]")
                raise typer.Exit(code=1)
            inst = found[0]
            events = stored.read_events(conn, provider_name, inst.exchange_segment, inst.security_id, tf,
                                        active_only=active, pattern=pattern, detector=detector)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if not events:
        console.print(f"[yellow]No stored {tf} pattern events from {escape(provider_name)} for "
                      f"{escape(inst.display_name or inst.symbol)}; run `patterns-compute` first.[/yellow]")
        raise typer.Exit(code=1)

    def when(moment):
        return moment.astimezone(IST).strftime("%Y-%m-%d %H:%M")

    table = Table(title=f"{inst.display_name or inst.symbol} {tf} pattern events ({provider_name})")
    for column in ("Pattern", "Direction", "Level", "Known from (IST)", "Fails on", "Status", "Detail"):
        table.add_column(column, justify="right" if column == "Level" else "left")
    for e in reversed(events[-limit:]):
        ev = e.evidence
        detail = ev.get("summary") or (f"{ev['breakout_bar']['margin_atr']:.2f} ATR beyond" if e.pattern == "breakout"
                                       else f"within {max(ev['retest_bar']['reach_atr'], 0):.2f} ATR")
        fails = "-" if e.direction == "neutral" else (
            "close below " if e.direction == "bullish" else "close above ") + f"{e.invalidation_price:.2f}"
        table.add_row(e.pattern, e.direction, f"{e.price:.2f}", when(e.confirmed_at), fails,
                      "holding" if e.invalidated_at is None else f"failed {when(e.invalidated_at)}", detail)
    console.print(table)
    console.print(f"{len(events)} events stored. An event is only usable from its 'Known from' time; "
                  "failures are tracked for a limited window after the breakout (`patterns-registry`).",
                  highlight=False, soft_wrap=True)


@app.command("futures-compare")
def futures_compare(
    symbol: str = typer.Argument(..., help="Index or stock symbol, e.g. NIFTY, TCS"),
    timeframe: str = typer.Option("1d", "--timeframe", help="1m 5m 15m 25m 60m 1d 1w 1mo 1q 1y"),
    spot_source: str = typer.Option("dhan", "--spot-source", help="Whose stored spot candles to use: dhan or yfinance"),
    future_source: str = typer.Option("dhan", "--future-source", help="Whose stored futures candles to use"),
    segment: str = typer.Option(None, "--segment", help="Pick one segment, e.g. BSE_EQ"),
    limit: int = typer.Option(10, "--limit", min=1, help="Show the newest N bars"),
    lookback: int = typer.Option(1, "--lookback", min=1, help="Compare price and OI with the bar this many places back"),
    roll_days: int = typer.Option(3, "--roll-days", min=0, help="Days to expiry within which near-only OI is called roll-distorted"),
):
    """Spot against the nearest future: basis, days to expiry, price and open-interest change, and a labelled heuristic."""
    from datetime import UTC, datetime

    import psycopg
    from rich.table import Table

    from tradingagents.analysis import futures as fx
    from tradingagents.analysis.futures_snapshot import futures_snapshot
    from tradingagents.market.calendar import IST, MarketCalendar
    from tradingagents.market.models import Interval
    from tradingagents.store import db

    try:
        tf = Interval(timeframe)
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    try:
        with _db_connect() as conn:
            view = futures_snapshot(conn, symbol, tf, calendar=MarketCalendar(), now=datetime.now(UTC),
                                    spot_source=spot_source, future_source=future_source, segment=segment,
                                    lookback=lookback, roll_days=roll_days)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if view.skipped or not view.basis:
        console.print(f"[yellow]{escape(view.skipped or 'No bar has both a spot and a futures candle.')}[/yellow]")
        raise typer.Exit(code=1)

    near = view.near
    last = view.basis[-1]
    console.print(f"Near future: {escape(near.display_name or near.symbol)} ({near.exchange_segment} {near.security_id}), "
                  f"expires {near.expiry}: {last.days_to_expiry} calendar days"
                  + (f", {view.trading_days_to_expiry} trading days" if view.trading_days_to_expiry is not None else "")
                  + f" after the last bar. Next: {view.following.expiry if view.following else 'not listed'}.",
                  highlight=False, soft_wrap=True)

    moves = {m.start: m for m in view.moves}
    table = Table(title=f"{view.spot.display_name or view.spot.symbol} {tf}: spot {spot_source}, future {future_source}")
    for column in ("Bar (IST)", "Spot", "Future", "Basis", "Basis %", "Annualised %", "Days", "z",
                   "Price chg %", "OI chg %", "Next OI %", "Heuristic label"):
        table.add_column(column, justify="left" if column in ("Bar (IST)", "Heuristic label") else "right")

    def number(value, digits=2, sign=False):
        return "-" if value is None else f"{value:{'+' if sign else ''}.{digits}f}"

    for p in reversed(view.basis[-limit:]):
        m = moves.get(p.start)
        table.add_row(p.start.astimezone(IST).strftime("%Y-%m-%d %H:%M"), number(p.spot), number(p.future),
                      number(p.basis, sign=True), number(p.basis_pct, 3, True), number(p.annualised_pct, 2, True),
                      str(p.days_to_expiry), number(p.zscore), number(m and m.price_change_pct, 2, True),
                      number(m and m.oi_change_pct, 2, True), number(m and m.roll_share, 1), m.label if m else "-")
    console.print(table)
    console.print(f"Columns up to 'Next OI %' are observations from candles. 'Heuristic label' is a convention. {fx.CAVEAT}",
                  highlight=False, soft_wrap=True)


@app.command("feed-watch")
def feed_watch(
    symbols: list[str] = typer.Argument(..., help="Index or stock names as in the Dhan master, e.g. NIFTY TCS"),
    mode: str = typer.Option("ticker", "--mode", help="ticker, quote or full"),
    seconds: int = typer.Option(60, "--seconds", min=1, help="Stop after this many seconds"),
    max_age: float = typer.Option(5.0, "--max-age", help="Flag a tick received this many seconds after its trade"),
    future: bool = typer.Option(False, "--future", help="Watch the nearest future on each SYMBOL instead"),
    file: str = typer.Option(None, "--file", help="Use this instrument CSV instead of downloading today's"),
):
    """Watch the live Dhan feed for a short while. Read-only; needs the Data API and a valid token."""
    import threading

    from tradingagents.dataflows.errors import VendorError
    from tradingagents.dataflows.vendors import dhan_instruments as di
    from tradingagents.dataflows.vendors.dhan_feed import DhanFeed

    today = _india_today(None)
    try:
        master = di.load_master(file) if file else di.get_master(DEFAULT_CONFIG["data_cache_dir"], today)
        chosen = [_feed_instrument(master, s, today, future) for s in symbols]
        feed = DhanFeed(mode, max_tick_age=max_age)
    except (VendorError, OSError, ValueError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None

    names = {i.key: i.display_name or i.symbol for i in chosen}
    console.print(f"Watching {', '.join(escape(n) for n in names.values())} for {seconds} s ({mode}). Ctrl+C stops.")
    timer = threading.Timer(seconds, feed.close)
    timer.daemon = True
    timer.start()
    failed = None
    try:
        for event in feed.stream(chosen):
            console.print(escape(_feed_line(event, names)), highlight=False, soft_wrap=True)
    except KeyboardInterrupt:
        pass
    except (VendorError, ValueError) as exc:
        failed = exc
    finally:
        feed.close()
        timer.cancel()
    console.print("Summary: " + (", ".join(f"{k} {v}" for k, v in sorted(feed.stats.items())) or "no frames"))
    if failed is not None:
        console.print(f"[red]{escape(str(failed))}[/red]")
        raise typer.Exit(code=1)


@app.command("feed-record")
def feed_record(
    symbols: list[str] = typer.Argument(..., help="Index or stock names as in the Dhan master, e.g. NIFTY TCS"),
    mode: str = typer.Option("quote", "--mode", help="ticker, quote or full"),
    seconds: int = typer.Option(300, "--seconds", min=1, help="Stop after this many seconds"),
    max_age: float = typer.Option(5.0, "--max-age", help="Flag a tick received this many seconds after its trade"),
    future: bool = typer.Option(False, "--future", help="Record the nearest future on each SYMBOL instead"),
    file: str = typer.Option(None, "--file", help="Use this instrument CSV instead of downloading today's"),
):
    """Record the live Dhan feed into Postgres (ticks, OI, gaps, health). Read-only; needs the Data API."""
    import threading

    from tradingagents.dataflows.errors import VendorError
    from tradingagents.dataflows.vendors import dhan_instruments as di
    from tradingagents.dataflows.vendors.dhan_feed import DhanFeed
    from tradingagents.market.recorder import Recorder
    from tradingagents.store.recorder_sink import PostgresSink, StorageError

    today = _india_today(None)
    try:
        master = di.load_master(file) if file else di.get_master(DEFAULT_CONFIG["data_cache_dir"], today)
        chosen = [_feed_instrument(master, s, today, future) for s in symbols]
        recorder = Recorder(DhanFeed(mode, max_tick_age=max_age), PostgresSink())
    except (VendorError, OSError, ValueError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None

    names = {i.key: i.display_name or i.symbol for i in chosen}
    console.print(f"Recording {', '.join(escape(n) for n in names.values())} for {seconds} s ({mode}). Ctrl+C stops.")
    timer = threading.Timer(seconds, recorder.close)
    timer.daemon = True
    timer.start()
    try:
        summary = recorder.run(chosen, mode)
    except (VendorError, StorageError, ValueError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    finally:
        timer.cancel()
        recorder.sink.close()

    t = summary.totals
    age = "n/a" if summary.max_age_seconds is None else f"{summary.max_age_seconds:.1f}s"
    console.print(
        f"Run {summary.run_id} {summary.status}: {t['ticks']} ticks ({summary.ticks_per_second:.1f}/s), "
        f"{t['oi_updates']} OI updates, {t['notices']} notices, {t['dropped']} dropped, {t['flushes']} writes, "
        f"{t['db_errors']} storage errors in {summary.seconds:.0f}s; slowest tick age {age}.",
        soft_wrap=True, highlight=False)
    for key, count in summary.per_instrument.most_common():
        console.print(f"  {escape(names.get(key, '?'))}: {count} ticks", highlight=False)
    if summary.error:
        console.print(f"[red]{escape(summary.error)}[/red]")
        raise typer.Exit(code=1)


@app.command("feed-status")
def feed_status(runs: int = typer.Option(5, "--runs", min=1, help="How many recent recorder runs to show")):
    """Show the recorded tick partitions (rows, size) and the latest recorder runs."""
    import psycopg
    from rich.table import Table

    from tradingagents.store import db, ticks

    try:
        with _db_connect() as conn:
            stats = ticks.partition_stats(conn)
            recent = conn.execute(
                "SELECT id, status, started_at, ticks, oi_updates, notices, dropped, db_errors, max_age_seconds"
                " FROM ops.recorder_run ORDER BY id DESC LIMIT %s", (runs,)).fetchall()
    except psycopg.errors.UndefinedTable:
        console.print("[red]The feed tables are missing; run `tradingagents db-migrate`.[/red]")
        raise typer.Exit(code=1) from None
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None

    table = Table(title="Daily partitions")
    for column in ("Partition", "Day", "Rows", "MB"):
        table.add_column(column, justify="right" if column in ("Rows", "MB") else "left")
    for name, day, rows, size in stats:
        table.add_row(name, str(day), f"{rows:,}", f"{size / 1_048_576:.1f}")
    console.print(table if stats else "No recorded partitions yet.")

    from tradingagents.market.calendar import IST
    table = Table(title="Recorder runs")
    for column in ("Run", "Status", "Started (IST)", "Ticks", "OI", "Notices", "Dropped", "DB errors", "Slowest age"):
        table.add_column(column)
    for r in recent:
        table.add_row(str(r[0]), r[1], f"{r[2].astimezone(IST):%Y-%m-%d %H:%M}", *(str(v) for v in r[3:8]),
                      "n/a" if r[8] is None else f"{float(r[8]):.1f}s")
    console.print(table if recent else "No recorder runs yet.")


@app.command("feed-replay")
def feed_replay(
    symbols: list[str] = typer.Argument(..., help="Index or stock names, e.g. NIFTY TCS"),
    start: str = typer.Option(..., "--from", help="First day, YYYY-MM-DD (India time)"),
    end: str = typer.Option(None, "--to", help="Last day, YYYY-MM-DD, inclusive (default: the first day)"),
    speed: float = typer.Option(0.0, "--speed", min=0.0, help="0 as fast as possible, 1 real time, 2 double"),
    limit: int = typer.Option(50, "--limit", min=0, help="Print at most this many records (0: all)"),
    future: bool = typer.Option(False, "--future", help="Replay the nearest future on each SYMBOL instead"),
):
    """Replay recorded ticks, OI, previous closes and gap notices in the order they were received."""
    from collections import Counter
    from datetime import datetime, time, timedelta

    import psycopg

    from tradingagents.market.calendar import IST
    from tradingagents.market.replay import ReplayFeed
    from tradingagents.store import db, instruments

    first = _india_today(start)
    last = _india_today(end) if end else first
    begin, finish = datetime.combine(first, time(), IST), datetime.combine(last + timedelta(days=1), time(), IST)
    if begin >= finish:
        console.print("[red]--from must be on or before --to[/red]")
        raise typer.Exit(code=1)
    counts: Counter = Counter()
    try:
        with _db_connect() as conn:
            chosen = []
            for symbol in symbols:
                found = ([instruments.nearest_future(conn, symbol, last)] if future
                         else instruments.find_underlying(conn, symbol))
                if not found or found[0] is None:
                    console.print(f"[red]No current instrument for {escape(symbol)!r}.[/red]")
                    raise typer.Exit(code=1)
                chosen.append(found[0])
            names = {i.key: i.display_name or i.symbol for i in chosen}
            shown = 0
            for event in ReplayFeed(conn, begin, finish, speed=speed).stream(chosen):
                counts[type(event).__name__] += 1
                if limit == 0 or shown < limit:
                    console.print(escape(_feed_line(event, names)), highlight=False, soft_wrap=True)
                    shown += 1
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    console.print("Replayed: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "nothing recorded in that range"))


@app.command("feed-prune")
def feed_prune(keep_days: int = typer.Option(30, "--keep-days", min=1, envvar="TICK_RETENTION_DAYS",
                                             help="Keep this many India days of ticks, today included")):
    """Drop recorded tick partitions older than the retention window."""
    import psycopg

    from tradingagents.store import db, ticks

    try:
        with _db_connect() as conn:
            dropped = ticks.prune(conn, keep_days, _india_today(None))
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    console.print(f"Dropped {len(dropped)} partitions older than {keep_days} days"
                  + (": " + ", ".join(dropped) if dropped else "."))


@app.command("chain-record")
def chain_record(
    symbol: str = typer.Argument(..., help="Underlying index or stock name, e.g. NIFTY"),
    expiry: str = typer.Option(None, "--expiry", help="Option expiry, YYYY-MM-DD (default: the nearest)"),
    every: int = typer.Option(60, "--every", min=3, help="Seconds between snapshots when --count is above 1"),
    count: int = typer.Option(1, "--count", min=1, help="How many snapshots to take"),
    file: str = typer.Option(None, "--file", help="Use this instrument CSV instead of downloading today's"),
):
    """Fetch the option chain from Dhan and store it in Postgres. Needs the Data API and DHAN_CLIENT_ID."""
    import time
    from datetime import date

    import psycopg

    from tradingagents.dataflows.errors import VendorError
    from tradingagents.dataflows.vendors import dhan_instruments as di
    from tradingagents.dataflows.vendors.dhan_market import DhanProvider
    from tradingagents.market.chains import record_chain
    from tradingagents.store import db

    today = _india_today(None)
    try:
        wanted = date.fromisoformat(expiry) if expiry else None
        master = di.load_master(file) if file else di.get_master(DEFAULT_CONFIG["data_cache_dir"], today)
        underlying = _feed_instrument(master, symbol, today, False)
        provider = DhanProvider(DEFAULT_CONFIG["data_cache_dir"])
        with _db_connect() as conn:
            for n in range(count):
                snapshot, stored_id = record_chain(conn, provider, underlying, today, wanted)
                wanted = snapshot.expiry  # later snapshots stay on the same expiry
                state = f"stored as snapshot {stored_id}" if stored_id else "already stored"
                console.print(f"{escape(underlying.display_name or underlying.symbol)} expiry {snapshot.expiry}: "
                              f"{len(snapshot.quotes)} quotes, spot {snapshot.spot}, {state}.", highlight=False)
                if n + 1 < count:
                    time.sleep(every)
    except (VendorError, OSError, ValueError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None


@app.command("feed-daemon")
def feed_daemon(
    symbols: list[str] = typer.Argument(..., help="Index or stock names as in the Dhan master, e.g. NIFTY TCS"),
    mode: str = typer.Option("quote", "--mode", help="ticker, quote or full"),
    once: bool = typer.Option(False, "--once", help="Record only the next (or current) session, then stop"),
    plan: bool = typer.Option(False, "--plan", help="Show the coming recording windows and exit"),
    future: bool = typer.Option(False, "--future", help="Record the nearest future on each SYMBOL instead"),
    keep_days: int = typer.Option(30, "--keep-days", min=1, envvar="TICK_RETENTION_DAYS",
                                  help="After each session, drop tick partitions older than this many days"),
    backup_dir: str = typer.Option(None, "--backup-dir", help="After each session, back up the database here"),
    keep_backups: int = typer.Option(7, "--keep-backups", min=1, help="How many backups to keep"),
    token_refresh: bool = typer.Option(True, "--token-refresh/--no-token-refresh",
                                       help="Renew or generate the Dhan token before each session if it runs short"),
    file: str = typer.Option(None, "--file", help="Use this instrument CSV instead of downloading today's"),
):
    """Record the live feed every trading session, unattended: sleep, check the token, record, tidy up."""
    import signal
    from datetime import UTC, datetime
    from pathlib import Path

    from tradingagents.dataflows.errors import VendorError
    from tradingagents.dataflows.vendors import dhan_auth
    from tradingagents.dataflows.vendors import dhan_instruments as di
    from tradingagents.dataflows.vendors.dhan_feed import DhanFeed
    from tradingagents.market.calendar import IST, CalendarNotAvailableError, MarketCalendar
    from tradingagents.market.daemon import Daemon
    from tradingagents.market.recorder import Recorder
    from tradingagents.market.schedule import upcoming_windows
    from tradingagents.store import backup as backups
    from tradingagents.store import db, ticks
    from tradingagents.store.recorder_sink import PostgresSink

    today = _india_today(None)
    try:
        master = di.load_master(file) if file else di.get_master(DEFAULT_CONFIG["data_cache_dir"], today)
        chosen = [_feed_instrument(master, s, today, future) for s in symbols]
        calendar = MarketCalendar()
        DhanFeed(mode)  # refuse a bad mode before sleeping until the open
    except (VendorError, OSError, ValueError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None

    segments = {i.exchange_segment for i in chosen}
    if plan:
        try:
            windows, notes = upcoming_windows(calendar, segments, datetime.now(UTC))
        except (CalendarNotAvailableError, ValueError) as exc:
            console.print(f"[red]{escape(str(exc))}[/red]")
            raise typer.Exit(code=1) from None
        for window in windows:
            console.print(f"{window.start.astimezone(IST):%a %d %b %H:%M} to {window.end.astimezone(IST):%H:%M} IST: "
                          f"{escape(window.describe())}", highlight=False)
        for note in notes:
            console.print(f"[yellow]{escape(note)}[/yellow]")
        if not windows:
            console.print("[red]No recording window in the next days.[/red]")
            raise typer.Exit(code=1)
        return

    sinks: list = []

    def make_recorder():
        sinks.append(PostgresSink())
        return Recorder(DhanFeed(mode), sinks[-1])

    def housekeeping(window):
        while sinks:
            sinks.pop().close()
        with _db_connect() as conn:
            dropped = ticks.prune(conn, keep_days, _india_today(None))
        if dropped:
            log(f"Dropped {len(dropped)} old tick partitions.")
        if backup_dir:
            path = backups.backup(db.database_url(), Path(backup_dir), keep=keep_backups)
            log(f"Backup written: {path.name}")

    def log(text: str) -> None:
        console.print(f"{datetime.now(IST):%H:%M:%S} {escape(text)}", highlight=False, soft_wrap=True)

    daemon = Daemon(calendar, make_recorder, ensure_token=dhan_auth.ensure_token if token_refresh else None,
                    after_window=housekeeping, log=log)
    previous = None
    try:
        previous = signal.signal(signal.SIGINT, lambda *_: daemon.stop())
    except ValueError:
        pass  # not the main thread: Ctrl+C is not ours to catch
    log(f"Daemon started for {', '.join(escape(i.display_name or i.symbol) for i in chosen)} ({mode}). Ctrl+C stops.")
    try:
        result = daemon.run(chosen, mode, once=once)
    finally:
        if previous is not None:
            signal.signal(signal.SIGINT, previous)
        for sink in sinks:
            sink.close()
    ticks_total = sum(r.totals["ticks"] for r in result.runs)
    console.print(f"Stopped: {escape(result.stopped)} ({result.windows} sessions, {len(result.runs)} runs, "
                  f"{ticks_total} ticks).", highlight=False, soft_wrap=True)
    if result.stopped not in ("once", "stopped"):
        raise typer.Exit(code=1)


@app.command("feed-health")
def feed_health(
    symbols: list[str] = typer.Argument(..., help="Index or stock names, e.g. NIFTY"),
    max_silence: int = typer.Option(60, "--max-silence", min=5, help="Unhealthy if the newest tick is older (seconds)"),
    future: bool = typer.Option(False, "--future", help="Check the nearest future on each SYMBOL instead"),
):
    """Check that the recorder is keeping up. Exits 1 when a session is open and ticks have stopped."""
    from datetime import UTC, datetime, timedelta

    import psycopg

    from tradingagents.market.calendar import CalendarNotAvailableError, MarketCalendar
    from tradingagents.market.health import check_feed_health
    from tradingagents.store import db, instruments

    today = _india_today(None)
    try:
        with _db_connect() as conn:
            chosen = []
            for symbol in symbols:
                found = ([instruments.nearest_future(conn, symbol, today)] if future
                         else instruments.find_underlying(conn, symbol))
                if not found or found[0] is None:
                    console.print(f"[red]No current instrument for {escape(symbol)!r}.[/red]")
                    raise typer.Exit(code=1)
                chosen.append(found[0])
            health = check_feed_health(conn, MarketCalendar(), chosen, datetime.now(UTC),
                                       max_silence=timedelta(seconds=max_silence))
    except (psycopg.Error, CalendarNotAvailableError) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    names = {i.key: i.display_name or i.symbol for i in chosen}
    colour = "green" if health.ok else "red"
    console.print(f"[{colour}]{health.state}: {escape(health.detail)}[/{colour}]", highlight=False, soft_wrap=True)
    for key, age in health.ages.items():
        console.print(f"  {escape(names[key])}: " + ("no tick today" if age is None else f"newest tick {age:.0f} s ago"),
                      highlight=False)
    if not health.ok:
        raise typer.Exit(code=1)


@app.command("db-backup")
def db_backup(
    directory: str = typer.Option(None, "--dir", help="Where to put the dump (default: beside the cache directory)"),
    keep: int = typer.Option(7, "--keep", min=1, help="How many of the newest dumps to keep"),
    exclude_ticks: bool = typer.Option(False, "--exclude-ticks", help="Skip tick and OI rows (by far the largest)"),
):
    """Back up the project database with pg_dump (the PostgreSQL client tools must be installed)."""
    from pathlib import Path

    from tradingagents.store import backup as backups
    from tradingagents.store import db

    target = Path(directory) if directory else Path(DEFAULT_CONFIG["data_cache_dir"]).parent / "backups"
    try:
        path = backups.backup(db.database_url(), target, keep=keep, exclude_ticks=exclude_ticks)
    except (backups.BackupError, db.DatabaseNotConfiguredError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    console.print(f"Backup written: {escape(str(path))} ({path.stat().st_size / 1_048_576:.1f} MB); "
                  f"keeping the newest {keep}.", highlight=False, soft_wrap=True)


def _india_today(on: str | None):
    from datetime import date, datetime

    import pytz

    try:
        return date.fromisoformat(on) if on else datetime.now(pytz.timezone("Asia/Kolkata")).date()
    except ValueError:
        console.print("[red]--date must be YYYY-MM-DD, e.g. 2026-10-26[/red]")
        raise typer.Exit(code=1) from None


def _db_connect():
    """A connection to DATABASE_URL, or a clean exit with the reason."""
    import psycopg

    from tradingagents.store import db

    try:
        return db.connect()
    except db.DatabaseNotConfiguredError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
    except psycopg.Error as exc:
        console.print(f"[red]Could not connect to Postgres: {escape(db.scrub(str(exc)))}[/red]")
    raise typer.Exit(code=1)


@app.command("db-migrate")
def db_migrate():
    """Create or upgrade the project database schemas in DATABASE_URL."""
    import psycopg

    from tradingagents.store import db, migrate

    try:
        with _db_connect() as conn:
            done = migrate.migrate(conn)
    except (migrate.MigrationError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    for m in done:
        console.print(f"Applied {m.version} {escape(m.name)}")
    console.print("[green]Database is up to date.[/green]")


@app.command("db-status")
def db_status():
    """Show the database, its migrations and the stored instrument masters."""
    import psycopg

    from tradingagents.store import db, instruments, migrate

    try:
        with _db_connect() as conn:
            console.print(f"Database: {escape(db.redact(db.database_url()))}")
            states = migrate.status(conn)
            ready = all(s.state == "applied" for s in states)
            counts = instruments.current_counts(conn) if ready else []
            candle_counts = conn.execute(
                "SELECT source, timeframe, count(*), count(DISTINCT (exchange_segment, security_id)),"
                " max(start_ts) FROM market.candle GROUP BY source, timeframe ORDER BY source, timeframe"
            ).fetchall() if ready else []
    except (migrate.MigrationError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    for s in states:
        colour = "green" if s.state == "applied" else "yellow" if s.state == "pending" else "red"
        console.print(f"Migration {s.version} {escape(s.name)}: [{colour}]{s.state}[/{colour}]")
    for source, rows, as_of in counts:
        console.print(f"Instruments from {escape(source)}: {rows} current, last loaded for {as_of}")
    for source, timeframe, rows, series, last in candle_counts:
        console.print(f"Candles from {escape(source)} {timeframe}: {rows} across {series} instruments, latest {last}")
    if not ready:
        console.print("[yellow]Run `tradingagents db-migrate` to bring the database up to date.[/yellow]")
        raise typer.Exit(code=1)


@app.command("db-load-instruments")
def db_load_instruments(
    file: str = typer.Option(None, "--file", help="Load this instrument CSV instead of downloading today's"),
    on: str = typer.Option(None, "--date", help="The day this master is for, YYYY-MM-DD (default: today in India)"),
):
    """Store the day's Dhan instrument master in ref.instrument. Needs no Dhan token."""
    import psycopg

    from tradingagents.dataflows.errors import VendorError
    from tradingagents.dataflows.vendors import dhan_instruments as di
    from tradingagents.store import db, instruments, migrate

    as_of = _india_today(on)
    try:
        master = di.load_master(file) if file else di.get_master(DEFAULT_CONFIG["data_cache_dir"], as_of)
    except (VendorError, OSError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None

    try:
        with _db_connect() as conn:
            if any(s.state != "applied" for s in migrate.status(conn)):
                console.print("[red]The database is not up to date; run `tradingagents db-migrate` first.[/red]")
                raise typer.Exit(code=1)
            summary = instruments.load_instruments(conn, master.instruments, as_of)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    console.print(
        f"Loaded {summary.rows} {escape(summary.source)} instruments for {summary.as_of}: "
        f"{summary.added} added, {summary.changed} changed, {summary.removed} removed, "
        f"{summary.unchanged} unchanged."
    )


@app.command("market-calendar")
def market_calendar(
    on: str = typer.Option(None, "--date", help="Day to show, YYYY-MM-DD (default: today in India)"),
    segment: str = typer.Option(None, "--segment", help="One Dhan segment, e.g. NSE_FNO or MCX_COMM"),
):
    """Show each segment's trading session for a day, in IST."""
    from tradingagents.market import calendar as cal

    day = _india_today(on)
    segments = [segment] if segment else list(cal.SEGMENT_GROUP)
    try:
        calendar = cal.MarketCalendar()
        rows = [(seg, calendar.sessions(seg, day)) for seg in segments]
    except (cal.CalendarNotAvailableError, ValueError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None

    def hhmm(moment):
        return moment.astimezone(cal.IST).strftime("%H:%M")

    console.print(f"Trading sessions for {day} ({day:%A}), IST:")
    for seg, sessions in rows:
        if not sessions:
            console.print(f"  {seg}: closed")
        for s in sessions:
            hours = f"{hhmm(s.opens)}-{hhmm(s.closes)}" if s.opens else "timings not yet announced"
            extra = f" ({escape(s.note)})" if s.note else ""
            console.print(f"  {seg}: {hours} {s.kind.replace('_', ' ')}{extra}")


@app.command("candles-backfill")
def candles_backfill(
    symbol: str = typer.Argument(..., help="Index or stock symbol as in the Dhan master, e.g. NIFTY, TCS"),
    interval: str = typer.Option("1d", "--interval", help="1m, 5m, 15m, 25m, 60m or 1d"),
    start: str = typer.Option(..., "--from", help="First day, YYYY-MM-DD (India time)"),
    end: str = typer.Option(None, "--to", help="Last day, YYYY-MM-DD, inclusive (default: today)"),
    provider_name: str = typer.Option("dhan", "--provider", help="dhan (needs the Data API) or yfinance"),
    segment: str = typer.Option(None, "--segment", help="Pick one segment, e.g. BSE_EQ"),
    future: bool = typer.Option(False, "--future", help="Use the nearest future on SYMBOL instead"),
    full: bool = typer.Option(False, "--full", help="Refetch the whole range instead of resuming"),
):
    """Fetch, validate and store candles in market.candle. Needs `db-load-instruments` first."""
    from datetime import datetime, time, timedelta

    import psycopg

    from tradingagents.dataflows.errors import VendorError
    from tradingagents.market import backfill as bf
    from tradingagents.market.calendar import IST, MarketCalendar
    from tradingagents.market.models import Interval
    from tradingagents.store import db, instruments, migrate

    try:
        timeframe = Interval(interval)
    except ValueError:
        console.print(f"[red]--interval must be one of {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    first, last = _india_today(start), _india_today(end)
    begin = datetime.combine(first, time(), IST)
    finish = datetime.combine(last + timedelta(days=1), time(), IST)
    if begin >= finish:
        console.print("[red]--from must be on or before --to[/red]")
        raise typer.Exit(code=1)

    if provider_name == "dhan":
        from tradingagents.dataflows.vendors.dhan_market import DhanProvider
        provider = DhanProvider(DEFAULT_CONFIG["data_cache_dir"])
    elif provider_name == "yfinance":
        from tradingagents.dataflows.vendors.yahoo.provider import YahooProvider
        provider = YahooProvider()
    else:
        console.print("[red]--provider must be dhan or yfinance[/red]")
        raise typer.Exit(code=1)

    try:
        with _db_connect() as conn:
            if any(s.state != "applied" for s in migrate.status(conn)):
                console.print("[red]The database is not up to date; run `tradingagents db-migrate` first.[/red]")
                raise typer.Exit(code=1)
            if future:
                found = instruments.nearest_future(conn, symbol, last)
                matches = [found] if found else []
            else:
                matches = instruments.find_underlying(conn, symbol, segment)
            if not matches:
                console.print(f"[red]No current instrument for {escape(symbol)!r}; "
                              "run `tradingagents db-load-instruments` or check the symbol.[/red]")
                raise typer.Exit(code=1)
            inst = matches[0]
            console.print(f"Instrument: {escape(inst.display_name or inst.symbol)} "
                          f"({inst.exchange_segment} {inst.security_id})"
                          + (f", expiry {inst.expiry}" if inst.expiry else ""))
            summary = bf.backfill(conn, provider, inst, timeframe, begin, finish, calendar=MarketCalendar(), full=full)
    except (VendorError, ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None

    if summary.resumed:
        console.print(f"Resumed after the latest stored candle, from {summary.start.astimezone(IST):%Y-%m-%d %H:%M} IST.")
    console.print(
        f"{summary.fetched} candles fetched in {summary.chunks} chunk(s): {summary.inserted} new, "
        f"{summary.updated} updated, {summary.unchanged} unchanged, {summary.rejected} rejected; "
        f"{summary.missing} expected bars missing."
    )
    other = {k: v for k, v in summary.issue_counts.items() if k not in ("missing", "unchecked")}
    if other:
        console.print("Rejected by reason: " + ", ".join(f"{k} {v}" for k, v in sorted(other.items())))
    if summary.unchecked_years:
        console.print(f"[yellow]No trading calendar for {', '.join(map(str, sorted(summary.unchecked_years)))}; "
                      "those days were checked for weekends only.[/yellow]")


@app.command("candles-show")
def candles_show(
    symbol: str = typer.Argument(..., help="Index or stock symbol, e.g. NIFTY, TCS"),
    interval: str = typer.Option("1d", "--interval", help="1m 5m 15m 25m 60m 1d 1w 1mo 1q 1y or max"),
    start: str = typer.Option(..., "--from", help="First day, YYYY-MM-DD (India time)"),
    end: str = typer.Option(None, "--to", help="Last day, YYYY-MM-DD, inclusive (default: today)"),
    provider_name: str = typer.Option("dhan", "--provider", help="Whose stored candles to read: dhan or yfinance"),
    segment: str = typer.Option(None, "--segment", help="Pick one segment, e.g. BSE_EQ"),
    future: bool = typer.Option(False, "--future", help="Use the nearest future on SYMBOL instead"),
    base: str = typer.Option(None, "--base", help="Stored timeframe to build from (default 1m intraday, 1d otherwise)"),
    partial: bool = typer.Option(False, "--partial", help="Include the bar still forming"),
    limit: int = typer.Option(20, "--limit", help="Show the last N bars"),
):
    """Show stored candles in any timeframe, building longer ones from stored base candles."""
    from datetime import UTC, datetime, time, timedelta

    import psycopg
    from rich.table import Table

    from tradingagents.market import aggregate as agg
    from tradingagents.market.calendar import IST, MarketCalendar
    from tradingagents.market.models import FETCHABLE, Interval
    from tradingagents.store import candles as stored
    from tradingagents.store import db, instruments

    try:
        target = Interval(interval)
        base_tf = Interval(base) if base else (target if target in FETCHABLE else
                                               Interval.D1 if target in agg.FROM_DAILY else Interval.M1)
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    first, last = _india_today(start), _india_today(end)
    begin = datetime.combine(first, time(), IST)
    finish = datetime.combine(last + timedelta(days=1), time(), IST)

    try:
        with _db_connect() as conn:
            if future:
                found = instruments.nearest_future(conn, symbol, last)
                matches = [found] if found else []
            else:
                matches = instruments.find_underlying(conn, symbol, segment)
            if not matches:
                console.print(f"[red]No current instrument for {escape(symbol)!r}.[/red]")
                raise typer.Exit(code=1)
            inst = matches[0]
            rows = stored.read_candles(conn, provider_name, inst.exchange_segment, inst.security_id,
                                       base_tf, begin, finish)
            if not rows and not base and target in agg.INTRADAY and target != Interval.M1:
                base_tf = Interval.M1  # the target is not stored itself; build it from 1-minute bars
                rows = stored.read_candles(conn, provider_name, inst.exchange_segment, inst.security_id,
                                           base_tf, begin, finish)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if not rows:
        console.print(f"[yellow]No stored {base_tf} candles from {escape(provider_name)} for "
                      f"{escape(inst.display_name or inst.symbol)} in that range; run `candles-backfill` first.[/yellow]")
        raise typer.Exit(code=1)

    if target == base_tf:
        bars = [agg.AggregatedBar(c, 1, 1, True) for c in rows]
    else:
        try:
            bars = agg.aggregate(rows, target, base=base_tf, calendar=MarketCalendar(),
                                 as_of=datetime.now(UTC), include_partial=partial)
        except ValueError as exc:
            console.print(f"[red]{escape(str(exc))}[/red]")
            raise typer.Exit(code=1) from None

    table = Table(title=f"{inst.display_name or inst.symbol} {target} from {base_tf} ({provider_name})")
    for column in ("Start (IST)", "Open", "High", "Low", "Close", "Volume", "OI", "Bars"):
        table.add_column(column, justify="left" if column.startswith("Start") else "right")
    stamp = "%Y-%m-%d" if target in (Interval.D1, *agg.FROM_DAILY) else "%Y-%m-%d %H:%M"
    for b in bars[-limit:]:
        c = b.candle
        have = f"{b.inputs}/{b.expected}" if b.expected else str(b.inputs)
        table.add_row(c.start.astimezone(IST).strftime(stamp), f"{c.open:.2f}", f"{c.high:.2f}", f"{c.low:.2f}",
                      f"{c.close:.2f}", str(c.volume), "" if c.oi is None else str(c.oi),
                      have + ("" if b.complete else " forming"))
    console.print(table)
    short = sum(1 for b in bars if b.expected and b.inputs < b.expected)
    console.print(f"{len(bars)} bars" + (f"; {short} built from fewer base bars than expected" if short else ""))


if __name__ == "__main__":
    app()
