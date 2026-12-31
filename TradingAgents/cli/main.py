import contextlib
import sys
from enum import StrEnum
from typing import Annotated

import typer
from rich.markup import escape

from cli.display import console
from cli.models import AnalystType, AssetType
from cli.prompts import filter_analysts_for_asset_type, parse_analysts
from cli.run import run_analysis
from tradingagents.analysis import oi_iv, risk as rk
from tradingagents.analysis.options import (
    CAVEAT,
    REJECTION_CODES,
    RULE_VERSION,
    ShortlistRules,
    shortlist,
)
from tradingagents.backtest import iter_grid, run_backtest, summarize
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.llm_clients.openai_client import SIGNED_IN_PROVIDERS
from tradingagents.portfolio import load_portfolio

# prompt_toolkit's win32 output module is importable only on Windows (it asserts
# the platform at import time), so gate on the platform rather than catching the
# failure â€” that way a genuinely broken prompt_toolkit on Windows still surfaces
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
    focus: str = typer.Option(
        None, "--focus",
        help="Question words that add news topics, e.g. 'rate cut'; this run only, not remembered",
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
        flags = {"ticker": ticker, "date": date, "analysts": analysts, "save": save, "show": show, "html": html,
                 "focus": focus}
        run_analysis(checkpoint=checkpoint, portfolio=portfolio_context, flags=flags)
    except _NO_CONSOLE_ERRORS:
        # A terminal with no console buffer cannot host the interactive prompts.
        # Emit one actionable line on stderr instead of a prompt_toolkit
        # traceback; plain text, since rich may not render here either (#1138).
        typer.echo(
            "Error: no Windows console available. The interactive CLI needs a real "
            "console buffer â€” run it from Windows Terminal, PowerShell, or cmd.exe "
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
        None, "--analysts", help="Comma-separated analysts to run: market, sentiment, news, fundamentals, derivatives, pattern; omit for all the asset type allows"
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
    from tradingagents.store import db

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
            inst = _resolve_instrument(conn, symbol, segment, future).instrument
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
    from tradingagents.store import db, indicators as stored

    try:
        tf = Interval(timeframe)
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    try:
        with _db_connect() as conn:
            inst = _resolve_instrument(conn, symbol, segment, future).instrument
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
    from tradingagents.store import db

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
            inst = _resolve_instrument(conn, symbol, segment, future).instrument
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

    from tradingagents.market import aggregate as agg
    from tradingagents.market.calendar import IST, MarketCalendar
    from tradingagents.market.models import Interval
    from tradingagents.services.levels import levels_view
    from tradingagents.store import db

    try:
        tf = Interval(timeframe)
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    now = datetime.now(UTC)
    try:
        with _db_connect() as conn:
            inst = _resolve_instrument(conn, symbol, segment, future).instrument
            view = levels_view(conn, provider_name, inst, tf, window, calendar=MarketCalendar(), now=now)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if not view.levels or view.last_close is None:
        console.print(f"[yellow]No stored {tf} swing levels (window {window}) from {escape(provider_name)} for "
                      f"{escape(inst.display_name or inst.symbol)}; run `levels-compute` first.[/yellow]")
        raise typer.Exit(code=1)

    last, support, resistance = view.last_close, view.support, view.resistance
    stamp = "%Y-%m-%d" if tf in (Interval.D1, *agg.FROM_DAILY) else "%Y-%m-%d %H:%M"

    def when(moment):
        return moment.astimezone(IST).strftime("%Y-%m-%d %H:%M")

    table = Table(title=f"{inst.display_name or inst.symbol} {tf} swing levels, window {window} ({provider_name})")
    for column in ("Level", "Kind", "Pivot bar (IST)", "Known from (IST)", "Status"):
        table.add_column(column, justify="right" if column == "Level" else "left")
    for lv in view.closest(limit, include_broken=show_all):
        table.add_row(f"{lv.price:.2f}", "swing high" if lv.kind == "high" else "swing low",
                      lv.pivot_start.astimezone(IST).strftime(stamp), when(lv.confirmed_at),
                      "unbroken" if lv.broken_at is None else f"broken {when(lv.broken_at)}")
    console.print(table)
    console.print(f"Last close {last:.2f}. Nearest support: "
                  + (f"{support.price:.2f} (known from {when(support.confirmed_at)})" if support else "none")
                  + ". Nearest resistance: "
                  + (f"{resistance.price:.2f} (known from {when(resistance.confirmed_at)})" if resistance else "none")
                  + ".", highlight=False, soft_wrap=True)
    console.print(f"{len(view.active)} unbroken of {len(view.levels)} stored swings. A level is only usable from its "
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
    from tradingagents.store import db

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
            inst = _resolve_instrument(conn, symbol, segment, future).instrument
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
    from tradingagents.store import db, patterns as stored

    try:
        tf = Interval(timeframe)
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    try:
        with _db_connect() as conn:
            inst = _resolve_instrument(conn, symbol, segment, future).instrument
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


@app.command("patterns-scoreboard")
def patterns_scoreboard(
    symbol: str = typer.Argument(..., help="Index or stock symbol, e.g. NIFTY, TCS"),
    timeframe: str = typer.Option("1d", "--timeframe", help="1m 5m 15m 25m 60m 1d 1w 1mo 1q 1y"),
    provider_name: str = typer.Option("dhan", "--provider", help="Whose stored candles were used: dhan or yfinance"),
    segment: str = typer.Option(None, "--segment", help="Pick one segment, e.g. BSE_EQ"),
    future: bool = typer.Option(False, "--future", help="Use the nearest future on SYMBOL instead"),
    min_samples: int = typer.Option(30, "--min-samples", min=1, help="Scored events needed before a hit rate is shown"),
):
    """How often stored pattern events held at 5, 15, 60 minutes and the next session, with sample sizes."""
    from datetime import UTC, datetime

    import psycopg
    from rich.table import Table

    from tradingagents.analysis.patterns.scoreboard import scoreboard
    from tradingagents.market.calendar import MarketCalendar
    from tradingagents.market.models import Interval
    from tradingagents.store import db

    try:
        tf = Interval(timeframe)
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    try:
        with _db_connect() as conn:
            inst = _resolve_instrument(conn, symbol, segment, future).instrument
            board = scoreboard(conn, provider_name, inst, tf, calendar=MarketCalendar(), now=datetime.now(UTC),
                               min_samples=min_samples)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    name = escape(inst.display_name or inst.symbol)
    if not board.events:
        console.print(f"[yellow]No stored {tf} pattern events from {escape(provider_name)} for {name}; "
                      "run `patterns-compute` first.[/yellow]")
        raise typer.Exit(code=1)

    numeric = ("Events", "Failed", "Scored", "Hit rate", "Mean return")
    table = Table(title=f"{name} {tf} pattern scoreboard ({escape(provider_name)})")
    for column in ("Pattern", "Direction", "Detector", "Horizon", *numeric):
        table.add_column(column, justify="right" if column in numeric else "left")
    for r in board.rows:
        if r.direction == "neutral":
            rate = "no hit defined"
        elif r.hit_rate is None:
            rate = f"not shown (<{min_samples})" if r.scored else "-"
        else:
            rate = f"{r.hit_rate:.0%} ({r.hits}/{r.scored})"
        mean = "-" if r.mean_return_pct is None else f"{r.mean_return_pct:+.2f}%"
        table.add_row(escape(r.pattern), r.direction, escape(f"{r.detector} {r.detector_version}"), r.horizon,
                      str(r.events), str(r.failed), str(r.scored), rate, mean)
    console.print(table)
    console.print(f"{board.events} events stored. 5m, 15m, 60m: the 1-minute close that long after confirmation, "
                  "same session only. Next session: the next daily close. A hit is a move in the pattern's direction. "
                  f"Hit rates need {min_samples} scored events; failed events are included and counted separately.",
                  highlight=False, soft_wrap=True)


def _monitor_panel():
    """The panel's LLMs: the quick-thinking model for the experts and the skeptic, the deep-thinking model for the moderator."""
    from tradingagents.analysis.panel import MODERATOR
    from tradingagents.default_config import DEFAULT_CONFIG
    from tradingagents.llm_clients import create_tier_client
    from tradingagents.llm_clients.base_client import normalize_content

    quick = create_tier_client(DEFAULT_CONFIG, "quick").get_llm()
    deep = create_tier_client(DEFAULT_CONFIG, "deep").get_llm()

    def ask(role: str, prompt: str) -> str:
        llm = deep if role == MODERATOR else quick
        return normalize_content(llm.invoke(prompt)).content

    return ask


@app.command("monitor-run")
def monitor_run(
    symbol: str = typer.Argument(..., help="Index or stock symbol, e.g. NIFTY, TCS"),
    provider_name: str = typer.Option("dhan", "--provider", help="Whose stored candles the events came from: dhan or yfinance"),
    segment: str = typer.Option(None, "--segment", help="Pick one segment, e.g. BSE_EQ"),
    lookback_hours: int = typer.Option(24, "--lookback-hours", min=1, help="Triage events confirmed this many hours back"),
):
    """Triage stored pattern events for one instrument: one expert discussion where the budget and cooldown allow, the rest queued, held or abstained."""
    from datetime import timedelta

    import psycopg
    from rich.table import Table

    from tradingagents.agents import panel_evidence
    from tradingagents.analysis import monitor as mon
    from tradingagents.analysis.monitor_snapshot import run
    from tradingagents.market.calendar import IST
    from tradingagents.store import db

    try:
        ask = _monitor_panel()
    except Exception as exc:  # no model configured, or its client would not start
        console.print(f"[red]The monitor's LLM is not available: {escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            inst = _resolve_instrument(conn, symbol, segment, False).instrument
            now = _utc_now()
            report = run(conn, inst, provider=provider_name, ask=ask,
                         gather=lambda sym, tf: panel_evidence.gather(sym, tf, now), now=now,
                         lookback=timedelta(hours=lookback_hours))
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    name = escape(inst.display_name or inst.symbol)
    if not report.entries:
        console.print(f"No undecided {escape(provider_name)} pattern events for {name} in the last "
                      f"{lookback_hours} hours.")
        return

    table = Table(title=f"{name} monitor decisions ({escape(provider_name)})")
    for column in ("Confirmed (IST)", "Timeframe", "Pattern", "Direction", "Confluence", "Outcome", "Note or reason"):
        table.add_column(column, justify="right" if column == "Confluence" else "left")
    for entry in report.entries:
        e = entry.trigger.event
        table.add_row(e.confirmed_at.astimezone(IST).strftime("%d %b %H:%M"), entry.trigger.timeframe.value,
                      escape(e.pattern), e.direction, str(entry.trigger.confluence), entry.outcome,
                      escape(entry.note or entry.reason))
    console.print(table)
    console.print(f"{mon.CAVEAT} Budget: {mon.DAILY_BUDGET} discussions per India day across all instruments; "
                  f"{mon.COOLDOWN_MINUTES}-minute cooldown per instrument and timeframe. Each discussion is two rounds "
                  "of expert, skeptic and moderator calls. Queued events wait for a later run within the lookback; "
                  "abstained events had too little stored evidence and are not retried.", highlight=False, soft_wrap=True)


def _watch_timeframes(text: str) -> list:
    """The fetchable timeframes named in a comma-separated option, in the order given, without repeats."""
    from tradingagents.services.watchlist import TimeframeError, parse_timeframes

    try:
        return parse_timeframes(text.split(","))
    except TimeframeError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None


@app.command("watchlist-add")
def watchlist_add(
    symbol: str = typer.Argument(..., help="Index or stock symbol, e.g. NIFTY, TCS"),
    timeframes: str = typer.Option("1d,60m,15m", "--timeframes", help="Comma-separated, e.g. 15m,60m,1d"),
    provider_name: str = typer.Option("dhan", "--provider", help="Whose stored candles to scan: dhan or yfinance"),
    segment: str = typer.Option(None, "--segment", help="Pick one segment, e.g. BSE_EQ"),
):
    """Add an instrument's timeframes to the watchlist that the scheduled alert scan watches. Timeframes already on the watchlist are left as they are."""
    import psycopg

    from tradingagents.store import db, watchlist

    wanted = _watch_timeframes(timeframes)
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            found = _resolve_instrument(conn, symbol, segment, False)
            inst = found.instrument
            added = [tf for tf in wanted if watchlist.add(conn, provider_name, inst, tf)]
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    name = escape(inst.display_name or inst.symbol)
    if len(found.matches) > 1:
        console.print(f"Several instruments match {escape(symbol)!r}; using {inst.exchange_segment}. "
                      "Pass --segment to choose another.", highlight=False, soft_wrap=True)
    already = [tf.value for tf in wanted if tf not in added]
    console.print(f"{name} ({escape(provider_name)}, {inst.exchange_segment}): added "
                  f"{', '.join(tf.value for tf in added) or 'none'}; already watched {', '.join(already) or 'none'}.")


@app.command("watchlist-remove")
def watchlist_remove(
    symbol: str = typer.Argument(..., help="Index or stock symbol, e.g. NIFTY, TCS"),
    timeframes: str = typer.Option(None, "--timeframes", help="Comma-separated; all of the instrument's timeframes when omitted"),
    provider_name: str = typer.Option("dhan", "--provider", help="Whose stored candles the watch scans: dhan or yfinance"),
    segment: str = typer.Option(None, "--segment", help="Pick one segment, e.g. BSE_EQ"),
):
    """Stop watching an instrument on some or all of its timeframes."""
    import psycopg

    from tradingagents.store import db, watchlist

    wanted = None if timeframes is None else _watch_timeframes(timeframes)
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            inst = _resolve_instrument(conn, symbol, segment, False).instrument
            removed = watchlist.remove(conn, provider_name, inst, wanted)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    name = escape(inst.display_name or inst.symbol)
    if removed == 0:
        console.print(f"{name} ({escape(provider_name)}, {inst.exchange_segment}) is not on the watchlist for those timeframes.")
    else:
        console.print(f"Removed {removed} watch(es) for {name} ({escape(provider_name)}, {inst.exchange_segment}).")


@app.command("watchlist-show")
def watchlist_show():
    """List the watchlist that the scheduled alert scan watches."""
    import psycopg
    from rich.table import Table

    from tradingagents.market.calendar import IST
    from tradingagents.store import db, watchlist

    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            watches = watchlist.watches(conn)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if not watches:
        console.print("The watchlist is empty. Add instruments with watchlist-add.")
        return
    table = Table(title="Watchlist")
    for column in ("Symbol", "Provider", "Segment", "Timeframe", "Added (IST)"):
        table.add_column(column)
    for w in watches:
        table.add_row(escape(w.symbol), escape(w.source), w.exchange_segment, w.timeframe.value,
                      w.added_at.astimezone(IST).strftime("%d %b %H:%M"))
    console.print(table)


@app.command("alerts-scan")
def alerts_scan(
    grace_minutes: int = typer.Option(15, "--grace-minutes", min=0, help="Minutes after a bar ends before it counts as late"),
    lookback_hours: int = typer.Option(24, "--lookback-hours", min=1, help="Raise events confirmed this many hours back"),
):
    """Scan the watchlist once: refresh pattern events from stored candles, raise new alerts, invalidate or withdraw open ones, and check each watch's freshness. Fetches nothing; run it after the candle fetch. Exits 1 when a watch is stale, has no data, or could not be checked."""
    from datetime import timedelta

    import psycopg
    from rich.table import Table

    from tradingagents.analysis import alert_scan, alerts as rules
    from tradingagents.market.calendar import IST, MarketCalendar
    from tradingagents.store import db

    now = _utc_now()
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            results = alert_scan.scan_all(conn, calendar=MarketCalendar(), now=now,
                                          lookback=timedelta(hours=lookback_hours),
                                          grace=timedelta(minutes=grace_minutes))
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if not results:
        console.print("The watchlist is empty. Add instruments with watchlist-add.")
        return
    table = Table(title=f"Watchlist scan at {now.astimezone(IST):%d %b %H:%M} IST")
    for column in ("Symbol", "Provider", "Timeframe", "Freshness", "Raised", "Invalidated", "Withdrawn", "Detail"):
        table.add_column(column, justify="right" if column in ("Raised", "Invalidated", "Withdrawn") else "left")
    for r in results:
        state, detail = (r.freshness.state, r.freshness.detail) if r.freshness else ("error", r.error)
        colour = "green" if r.ok else "red"
        table.add_row(escape(r.watch.symbol), escape(r.watch.source), r.watch.timeframe.value,
                      f"[{colour}]{state}[/{colour}]", str(len(r.raised)), str(r.invalidated), str(r.withdrawn),
                      escape(detail))
    console.print(table)
    for r in results:
        for e in r.raised:
            console.print(f"Raised: {escape(r.watch.symbol)} {r.watch.timeframe.value} {escape(e.pattern)} "
                          f"{e.direction}, confirmed {e.confirmed_at.astimezone(IST):%d %b %H:%M} IST at "
                          f"{e.price:g}; invalidation {e.invalidation_price:g} ({escape(e.invalidation_rule)}).",
                          highlight=False, soft_wrap=True)
    console.print(f"{rules.CAVEAT} Alerts are stored and shown here only; no alert is sent anywhere.",
                  highlight=False, soft_wrap=True)
    failing = [r for r in results if not r.ok]
    if failing:
        console.print(f"[red]{len(failing)} of {len(results)} watch(es) are not fresh or could not be checked.[/red]")
        raise typer.Exit(code=1)


@app.command("alerts-show")
def alerts_show(
    status: str = typer.Option("open", "--status", help="open, invalidated, withdrawn or all"),
    limit: int = typer.Option(20, "--limit", min=1, help="Newest alerts to show"),
):
    """Show raised watchlist alerts, newest first. Stored data only."""
    import psycopg
    from rich.table import Table

    from tradingagents.analysis import alerts as rules
    from tradingagents.market.calendar import IST
    from tradingagents.store import alerts as alert_store, db

    choices = ("open", "invalidated", "withdrawn", "all")
    if status not in choices:
        console.print(f"[red]--status must be one of {', '.join(choices)}.[/red]")
        raise typer.Exit(code=1)
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            rows = alert_store.listed(conn, None if status == "all" else status, limit)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if not rows:
        console.print(f"No {status} alerts.")
        return
    table = Table(title=f"Watchlist alerts ({status})")
    for column in ("Confirmed (IST)", "Symbol", "Timeframe", "Pattern", "Direction", "Price", "Invalidation",
                   "Status", "Status at (IST)", "Summary"):
        table.add_column(column, justify="right" if column == "Price" else "left")
    for a in rows:
        table.add_row(a.confirmed_at.astimezone(IST).strftime("%d %b %H:%M"), escape(a.symbol), a.timeframe,
                      escape(a.pattern), a.direction, f"{a.price:g}",
                      escape(f"{a.invalidation_price:g} ({a.invalidation_rule})"), a.status,
                      "" if a.status_at is None else a.status_at.astimezone(IST).strftime("%d %b %H:%M"),
                      escape(a.summary))
    console.print(table)
    console.print(f"{rules.CAVEAT}", highlight=False)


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


def _participant_date(text: str):
    from datetime import date

    try:
        return date.fromisoformat(text)
    except ValueError:
        console.print("[red]--date must be YYYY-MM-DD, e.g. 2026-11-19[/red]")
        raise typer.Exit(code=1) from None


def _read_participant_file(path: str, parse):
    from pathlib import Path

    try:
        return parse(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None


def _require_migrated(conn) -> None:
    from tradingagents.store import migrate

    if any(s.state != "applied" for s in migrate.status(conn)):
        console.print("[red]The database is not up to date; run `tradingagents db-migrate` first.[/red]")
        raise typer.Exit(code=1)


@app.command("participants-sync")
def participants_sync(
    lookback: int = typer.Option(10, "--lookback-days", min=1, max=60,
                                 help="Trading days to search backwards when today's OI report is not published yet"),
    history: int = typer.Option(0, "--history-days", min=0, max=120,
                                help="Also backfill the official OI report of this many past calendar days"),
):
    """Fetch and store the latest official NSE participant OI and FII/DII cash reports. Needs network."""
    from datetime import UTC, datetime

    import psycopg

    from tradingagents.dataflows.errors import VendorError
    from tradingagents.market.calendar import MarketCalendar
    from tradingagents.services.participant_sync import backfill_oi, sync_latest
    from tradingagents.store import db

    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            result = sync_latest(conn, MarketCalendar(), datetime.now(UTC), lookback_days=lookback)
            past = backfill_oi(conn, MarketCalendar(), datetime.now(UTC), days=history) if history else {}
    except (VendorError, ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    console.print(f"Participant OI {result.oi_date}: {result.oi_outcome} ({result.oi_source}).",
                  highlight=False)
    console.print(f"FII/DII cash {result.cash_date}: {result.cash_outcome} ({result.cash_source}).",
                  highlight=False)
    if past:
        console.print("OI history: " + ", ".join(f"{d} {o}" for d, o in past.items()), highlight=False)
    if result.skipped_days:
        console.print("OI archive not yet published for: " + ", ".join(str(day) for day in result.skipped_days),
                      highlight=False)


@app.command("participants-oi-load")
def participants_oi_load(
    file: str = typer.Option(..., "--file", help="Open interest by participant CSV, as published for the day"),
    trade_date: str = typer.Option(..., "--date", help="Trading day the report is for, YYYY-MM-DD"),
    source: str = typer.Option("nse", "--source", help="Who published the report, e.g. nse"),
    reference: str = typer.Option("", "--reference", help="The document or file the figures came from"),
):
    """Store one day of open interest by participant from the file you give. Makes no network call."""
    import psycopg

    from tradingagents.market import participants as parts
    from tradingagents.store import db, participants as stored

    day = _participant_date(trade_date)
    report = _read_participant_file(file, lambda text: parts.parse_oi(text, day))
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            outcome = stored.load_oi(conn, report, source=source, reference=reference)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if outcome == "unchanged":
        console.print(f"Open interest for {day} is already stored unchanged.")
        return
    console.print(f"Loaded {len(report.rows)} open interest rows for {day} from {escape(source)}.", highlight=False)


@app.command("participants-cash-load")
def participants_cash_load(
    file: str = typer.Option(..., "--file", help="FII and DII cash activity CSV, as published for the day"),
    trade_date: str = typer.Option(..., "--date", help="Trading day the report is for, YYYY-MM-DD"),
    source: str = typer.Option("nse", "--source", help="Who published the report, e.g. nse"),
    reference: str = typer.Option("", "--reference", help="The document or file the figures came from"),
):
    """Store one day of FII and DII cash activity from the file you give. Makes no network call."""
    import psycopg

    from tradingagents.market import participants as parts
    from tradingagents.store import db, participants as stored

    day = _participant_date(trade_date)
    report = _read_participant_file(file, lambda text: parts.parse_cash(text, day))
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            outcome = stored.load_cash(conn, report, source=source, reference=reference)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if outcome == "unchanged":
        console.print(f"Cash activity for {day} is already stored unchanged.")
        return
    console.print(f"Loaded cash activity for {day} from {escape(source)}.", highlight=False)


@app.command("participants-show")
def participants_show(
    trade_date: str | None = typer.Option(None, "--date", help="Trading day, YYYY-MM-DD (default: newest)"),
):
    """Show net participant positions, their change from the previous day, and cash. Reads the database only."""
    import psycopg

    from tradingagents.services.context import ParticipantsNotFoundError, participants_day
    from tradingagents.store import db

    requested = _participant_date(trade_date) if trade_date else None
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            view = participants_day(conn, requested)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    except ParticipantsNotFoundError as exc:
        console.print(f"[yellow]{escape(str(exc))}[/yellow]")
        raise typer.Exit(code=1) from None
    _show_participants(view)


def _show_participants(view) -> None:
    from tradingagents.analysis.participants import CAVEAT

    console.print(_positions_table(view))
    if view.cash:
        console.print(_cash_table(view))
    else:
        console.print(f"No cash activity stored for {view.trade_date}.")
    console.print(f"Net and change are derived from the published figures. {CAVEAT}", highlight=False, soft_wrap=True)


def _signed(value: int | None) -> str:
    return "-" if value is None else f"{value:+,}"


def _positions_table(view):
    from rich.table import Table

    basis = f"vs {view.previous_date}" if view.previous_date else "no earlier day stored"
    table = Table(title=f"Participant open interest on {view.trade_date} (contracts, {basis})")
    for column in ("Category", "Bucket", "Long", "Short", "Net (long - short)", "Change in net"):
        table.add_column(column, justify="left" if column in ("Category", "Bucket") else "right")
    for line in view.positions:
        table.add_row(line.category, line.bucket.replace("_", " "), f"{line.long_contracts:,}",
                      f"{line.short_contracts:,}", f"{line.net_contracts:+,}", _signed(line.change_net))
    return table


def _cash_table(view):
    from rich.table import Table

    table = Table(title=f"Cash activity on {view.trade_date} (Rs crore)")
    for column in ("Category", "Buy", "Sell", "Net"):
        table.add_column(column, justify="left" if column == "Category" else "right")
    for row in view.cash:
        table.add_row(row.category, f"{row.buy_value_cr:,.2f}", f"{row.sell_value_cr:,.2f}",
                      f"{row.net_value_cr:+,.2f}")
    return table


AS_OF_HELP = "Known by this time, e.g. 2026-11-20T09:00+05:30 (default: now)"


@app.command("macro-load")
def macro_load(
    csv_file: str = typer.Option(..., "--file", help="Official macro figures CSV: series,period,value,released_on"),
    source: str = typer.Option(..., "--source", help="Who published the figures, e.g. RBI or MoSPI"),
    reference: str = typer.Option(..., "--reference", help="The document the figures came from"),
) -> None:
    """Store the Indian macro figures from your CSV. Makes no network call."""
    from pathlib import Path

    import psycopg

    from tradingagents.market.macro import parse_macro
    from tradingagents.store import db
    from tradingagents.store.macro import load_macro

    try:
        releases = parse_macro(Path(csv_file).read_text(encoding="utf-8-sig"), source=source, reference=reference)
    except (OSError, ValueError) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            report = load_macro(conn, releases)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    console.print(
        f"Macro figures from {escape(source)}: {report.added} stored, {report.unchanged} already stored unchanged.",
        highlight=False,
    )


@app.command("macro-show")
def macro_show(
    as_of: str | None = typer.Option(None, "--as-of", help=AS_OF_HELP),
) -> None:
    """Show the Indian macro readings known at a time, with period, release date, age and revisions."""
    import psycopg

    from tradingagents.services.context import macro_view
    from tradingagents.store import db

    moment = _as_of_time(as_of)
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            view = macro_view(conn, moment)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    _show_macro(view)


def _show_macro(view) -> None:
    from rich.table import Table

    from tradingagents.analysis.macro import CAVEAT

    stamp = f"{_ist_stamp(view.as_of)} IST"
    if view.readings:
        table = Table(title=f"Indian macro known by {stamp}")
        for column in ("Series", "Period", "Value", "Released", "Age (days)", "Revisions known", "Source"):
            table.add_column(column, justify="left" if column in ("Series", "Source") else "right")
        for reading in view.readings:
            table.add_row(
                f"{escape(reading.label)} ({escape(reading.unit)})", reading.period.isoformat(),
                f"{reading.value:,.2f}", reading.released_on.isoformat(), str(reading.age_days),
                str(reading.revisions_known), escape(f"{reading.source} {reading.reference}".strip()),
            )
        console.print(table)
    else:
        console.print(f"No macro figure stored that was released before {stamp}.", highlight=False)
    if view.missing:
        console.print(f"Nothing known for: {', '.join(view.missing)}.", highlight=False)
    console.print(CAVEAT, highlight=False, soft_wrap=True)


@app.command("cross-market-fetch")
def cross_market_fetch(
    days: int = typer.Option(10, "--days", min=1, max=366, help="Calendar days to fetch, ending two days ago (India time)"),
) -> None:
    """Fetch the daily closes of the cross-market series from Yahoo Finance and store them. Needs network."""
    from datetime import timedelta

    import psycopg

    from tradingagents.analysis.cross_market import DailyClose
    from tradingagents.dataflows.errors import VendorError
    from tradingagents.dataflows.vendors.yahoo import cross_market as yahoo_cross
    from tradingagents.market.calendar import IST
    from tradingagents.market.cross_market import CROSS_SERIES
    from tradingagents.store import db
    from tradingagents.store.cross_market import load_closes

    # Two days back: the US session closes after midnight IST, so yesterday's bar can still move.
    last = _utc_now().astimezone(IST).date() - timedelta(days=2)
    first = last - timedelta(days=days)
    closes: list[DailyClose] = []
    empty: list[str] = []
    for series in CROSS_SERIES:
        try:
            rows = yahoo_cross.fetch_daily_closes(series.key, first, last)
        except (VendorError, ValueError) as exc:
            console.print(f"[red]{series.key}: {escape(db.scrub(str(exc)))}[/red]")
            raise typer.Exit(code=1) from None
        if not rows:
            empty.append(series.key)
        closes.extend(DailyClose(series.key, day, close, yahoo_cross.SOURCE) for day, close in rows)
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            report = load_closes(conn, closes)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    console.print(
        f"Cross-market closes from Yahoo Finance: {report.added} stored, {report.unchanged} already stored unchanged.",
        highlight=False,
    )
    if empty:
        console.print(f"No close returned for: {', '.join(empty)}.", highlight=False)
    console.print("Coverage of these series stays unverified until the live check confirms it.", highlight=False)


@app.command("cross-market-show")
def cross_market_show(
    as_of: str | None = typer.Option(None, "--as-of", help=AS_OF_HELP),
) -> None:
    """Show the stored cross-market closes known at a time, with status, move and coverage label."""
    import psycopg

    from tradingagents.services.context import cross_market_view
    from tradingagents.store import db

    moment = _as_of_time(as_of)
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            readings = cross_market_view(conn, moment)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    _show_cross_market(readings, moment)


def _show_cross_market(readings, moment) -> None:
    from rich.table import Table

    from tradingagents.analysis.cross_market import CAVEAT

    table = Table(title=f"Cross-market closes known by {_ist_stamp(moment)} IST")
    for column in ("Series", "Market", "Status", "Close date", "Close", "Change", "Lag (days)", "Coverage", "Source"):
        table.add_column(column, justify="left" if column in ("Series", "Market", "Status", "Coverage", "Source") else "right")
    for reading in readings:
        table.add_row(
            f"{escape(reading.label)} ({escape(reading.unit)})", escape(reading.market), reading.status,
            "-" if reading.trade_date is None else reading.trade_date.isoformat(),
            "-" if reading.close is None else f"{reading.close:,.2f}",
            "-" if reading.change_pct is None else f"{reading.change_pct:+.2f}%",
            "-" if reading.lag_days is None else str(reading.lag_days),
            "verified" if reading.coverage_verified else "unverified",
            escape(reading.source or "-"),
        )
    console.print(table)
    console.print(CAVEAT, highlight=False, soft_wrap=True)


@app.command("index-weights-load")
def index_weights_load(
    index: str = typer.Argument(..., help="Index symbol as in the instrument master, e.g. NIFTY"),
    file: str = typer.Option(..., "--file", help="CSV with columns symbol and weight_pct, from the index factsheet"),
    effective_from: str = typer.Option(..., "--effective-from", help="First day these weights apply, YYYY-MM-DD"),
    source: str = typer.Option("nse", "--source", help="Who published the weights, e.g. nse"),
    reference: str = typer.Option("", "--reference", help="The document or file the weights came from"),
):
    """Store one index rebalance from the weights file you give. Makes no network call."""
    from datetime import date
    from pathlib import Path

    import psycopg

    from tradingagents.market import constituents as cons
    from tradingagents.store import constituents as stored_weights, db, instruments, migrate

    symbol = index.strip().upper()
    try:
        day = date.fromisoformat(effective_from)
    except ValueError:
        console.print("[red]--effective-from must be YYYY-MM-DD, e.g. 2026-11-27[/red]")
        raise typer.Exit(code=1) from None
    try:
        members = cons.parse_constituents(Path(file).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None

    try:
        with _db_connect() as conn:
            if any(s.state != "applied" for s in migrate.status(conn)):
                console.print("[red]The database is not up to date; run `tradingagents db-migrate` first.[/red]")
                raise typer.Exit(code=1)
            if not [i for i in instruments.find_underlying(conn, symbol) if i.instrument == "INDEX"]:
                console.print(f"[red]No index named {escape(symbol)} in the Dhan master; "
                              "run `tradingagents db-load-instruments` first.[/red]")
                raise typer.Exit(code=1)
            outcome = stored_weights.load_weights(conn, symbol, day, members, source=source, reference=reference)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if outcome == "unchanged":
        console.print(f"{escape(symbol)} weights effective {day} are already stored unchanged.")
        return
    console.print(f"Loaded {len(members)} {escape(symbol)} constituents effective {day} from {escape(source)}. "
                  "The previous rebalance, if any, ends that day.", highlight=False, soft_wrap=True)


@app.command("index-breadth")
def index_breadth(
    index: str = typer.Argument(..., help="Index symbol, e.g. NIFTY"),
    timeframe: str = typer.Option("1d", "--timeframe", help="1m 5m 15m 25m 60m 1d 1w 1mo 1q 1y"),
    source: str = typer.Option("dhan", "--source", help="Whose stored candles to use: dhan or yfinance"),
    limit: int = typer.Option(10, "--limit", min=1, help="Show the newest N bars"),
    top: int = typer.Option(3, "--top", min=0, help="Largest contributions to name per bar"),
    min_coverage: float = typer.Option(95.0, "--min-coverage", min=0.0, max=100.0,
                                       help="Mark a bar partial below this share of index weight with a return"),
):
    """Estimated heavyweight contribution to each index move, the residual, and advance and decline breadth."""
    import psycopg

    from tradingagents.analysis.heavyweights_snapshot import BreadthRules, breadth_snapshot
    from tradingagents.market.calendar import MarketCalendar
    from tradingagents.market.models import Interval
    from tradingagents.store import db

    try:
        tf = Interval(timeframe)
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    rules = BreadthRules(limit=limit, top=top, min_coverage_pct=min_coverage)
    try:
        with _db_connect() as conn:
            view = breadth_snapshot(conn, index, tf, calendar=MarketCalendar(), now=_utc_now(), source=source,
                                    rules=rules)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if view.skipped or not view.readings:
        console.print(f"[yellow]{escape(view.skipped or 'No bar has an index move with weights in force.')}[/yellow]")
        raise typer.Exit(code=1)
    _show_breadth(view, source)


def _show_breadth(view, source: str) -> None:
    from rich.table import Table

    from tradingagents.analysis import heavyweights as hw
    from tradingagents.market.calendar import IST

    table = Table(title=f"{view.index.upper()} {view.timeframe}: heavyweights from {source}")
    headers = ("Bar (IST)", "Index %", "Estimate %", "Residual %", "Coverage %", "Adv", "Dec", "Unch",
               "Adv/Dec", "Adv wt %", "Dec wt %", "Largest contributions")
    for n, header in enumerate(headers):
        table.add_column(header, justify="left" if n in (0, len(headers) - 1) else "right")
    for r in reversed(view.readings):
        ratio = r.advance_decline_ratio
        coverage = f"{r.coverage_pct:.1f}" + (" partial" if r.partial else "")
        largest = ", ".join(f"{c.symbol} {c.contribution_pct:+.2f}" for c in r.top) or "-"
        table.add_row(r.start.astimezone(IST).strftime("%Y-%m-%d %H:%M"), f"{r.index_return_pct:+.2f}",
                      f"{r.estimate_pct:+.2f}", f"{r.residual_pct:+.2f}", coverage, str(r.advances), str(r.declines),
                      str(r.unchanged), "-" if ratio is None else f"{ratio:.2f}", f"{r.advancing_weight_pct:.1f}",
                      f"{r.declining_weight_pct:.1f}", escape(largest))
    console.print(table)
    if view.period is not None:
        p = view.period
        origin = f", {escape(p.reference)}" if p.reference else ""
        console.print(f"Weights in force on the newest bar: {len(p.constituents)} constituents from {p.effective_from} "
                      f"({escape(p.source)}{origin}).", highlight=False, soft_wrap=True)
    if view.unmapped:
        console.print(f"No NSE equity in the master for: {escape(', '.join(view.unmapped))}. Their moves are missing, "
                      "not filled in.", highlight=False, soft_wrap=True)
    if view.no_weights:
        console.print(f"{view.no_weights} bars skipped: no stored weights cover them.")
    console.print(f"Columns up to 'Adv wt %' are observations from candles. Estimate and residual are estimates. "
                  f"{hw.CAVEAT}", highlight=False, soft_wrap=True)


@app.command("feed-watch")
def feed_watch(
    symbols: Annotated[list[str], typer.Argument(help="Index or stock names as in the Dhan master, e.g. NIFTY TCS")],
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
    symbols: Annotated[list[str], typer.Argument(help="Index or stock names as in the Dhan master, e.g. NIFTY TCS")],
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
            recent = ticks.recent_runs(conn, runs)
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
        table.add_row(str(r.id), r.status, f"{r.started_at.astimezone(IST):%Y-%m-%d %H:%M}",
                      *(str(v) for v in (r.ticks, r.oi_updates, r.notices, r.dropped, r.db_errors)),
                      "n/a" if r.max_age_seconds is None else f"{r.max_age_seconds:.1f}s")
    console.print(table if recent else "No recorder runs yet.")


@app.command("feed-replay")
def feed_replay(
    symbols: Annotated[list[str], typer.Argument(help="Index or stock names, e.g. NIFTY TCS")],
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


@app.command("fno-capture")
def fno_capture(
    symbols: str = typer.Option(None, "--symbols", help="Comma-separated underlyings, e.g. NIFTY,BANKNIFTY,RELIANCE"),
    all_underlyings: bool = typer.Option(False, "--all-underlyings", help="Capture every active F&O underlying in the Dhan master"),
    expiry_count: int = typer.Option(2, "--expiry-count", min=0, max=12,
                                    help="Upcoming option expiries to capture per underlying; 0 disables chains"),
    future_count: int = typer.Option(1, "--future-count", min=0, max=3,
                                     help="Nearest futures to capture per underlying; 0 disables futures"),
    every: int = typer.Option(60, "--every", min=3,
                              help="Target seconds between cycles; one Dhan chain request takes at least 3 seconds"),
    cycles: int = typer.Option(1, "--cycles", min=0,
                               help="Capture cycles; 0 runs until Ctrl+C"),
    market_hours: bool = typer.Option(True, "--market-hours/--outside-market-hours",
                                      help="Skip network requests while the NSE session is closed"),
):
    """Capture every strike of selected/all underlyings across several expiries, plus futures OHLCV/OI.

    Dhan's Data API is used only when this command is run. Exact participant ownership or buyer/seller identity is not
    available; the stored option data carries OI, previous OI, volume, previous volume, bid/ask depth and Greeks.
    """
    import time
    from datetime import UTC, datetime

    import psycopg

    from tradingagents.dataflows.errors import VendorError
    from tradingagents.dataflows.vendors.dhan_market import DhanProvider
    from tradingagents.market.calendar import MarketCalendar
    from tradingagents.market.fno_capture import CapturePlan, capture_cycle, resolve_underlyings
    from tradingagents.store import db

    if not symbols and not all_underlyings:
        console.print("[red]Pass --symbols NIFTY,BANKNIFTY or --all-underlyings.[/red]")
        raise typer.Exit(code=1)
    names = tuple(s.strip() for s in (symbols or "").split(",") if s.strip())
    plan = CapturePlan(names, expiry_count, future_count, all_underlyings)
    calendar = MarketCalendar()
    provider = DhanProvider(DEFAULT_CONFIG["data_cache_dir"])
    completed = 0
    try:
        while cycles == 0 or completed < cycles:
            now = datetime.now(UTC)
            if market_hours and not calendar.is_open("NSE_FNO", now):
                console.print("NSE closed; no Dhan request sent. Waiting for a later cycle.", highlight=False)
                if cycles:
                    break
                time.sleep(every)
                continue
            began = time.monotonic()
            with _db_connect() as conn:
                _require_migrated(conn)
                found = resolve_underlyings(conn, plan, _india_today(None))
                minimum_chain_seconds = len(found) * (1 + expiry_count) * 3
                console.print(f"Capturing {len(found)} underlyings. Minimum chain-request time at Dhan's throttle: "
                              f"{minimum_chain_seconds} seconds ({minimum_chain_seconds / 60:.1f} minutes).",
                              highlight=False)
                result = capture_cycle(conn, provider, found, today=_india_today(None), now=now,
                                       calendar=calendar, expiry_count=expiry_count, future_count=future_count)
            completed += 1
            console.print(
                f"Cycle {completed}: {len(found)} underlyings, {len(result.chains)} chains, "
                f"{len(result.futures)} futures, {len(result.failures)} failures.", highlight=False)
            for captured in result.chains:
                state = "stored" if captured.stored_id else "already stored"
                console.print(f"  {escape(captured.symbol)} {captured.expiry}: {captured.quotes} strikes/legs, {state}.")
            for captured in result.futures:
                console.print(f"  {escape(captured.contract)} {captured.expiry}: {captured.fetched} 1m bars, "
                              f"{captured.inserted} new, {captured.updated} updated, {captured.rejected} rejected.")
            for failed in result.failures:
                console.print(f"  [yellow]{escape(failed.symbol)} {failed.expiry or ''} {escape(failed.kind)}: "
                              f"{escape(failed.reason)}[/yellow]")
            elapsed = time.monotonic() - began
            if cycles == 0 or completed < cycles:
                time.sleep(max(0.0, every - elapsed))
    except KeyboardInterrupt:
        console.print("Stopped.")
    except (VendorError, OSError, ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None


@app.command("chain-show")
def chain_show(
    symbol: str = typer.Argument(..., help="Underlying index or stock name, e.g. NIFTY"),
    expiry: str = typer.Option(None, "--expiry", help="Option expiry, YYYY-MM-DD (default: the nearest stored)"),
    strikes: int = typer.Option(5, "--strikes", min=0, help="Strikes to show on each side of the spot"),
):
    """Show the latest stored option chain around the spot, with spreads and quality flags. Reads the database only."""
    from datetime import UTC, date, datetime

    import psycopg
    from rich.table import Table

    from tradingagents.market import chain_quality as cq
    from tradingagents.market.calendar import IST
    from tradingagents.services import chains
    from tradingagents.store import db

    today = _india_today(None)
    try:
        wanted = date.fromisoformat(expiry) if expiry else None
    except ValueError:
        console.print("[red]--expiry must be YYYY-MM-DD, e.g. 2026-11-26[/red]")
        raise typer.Exit(code=1) from None

    try:
        with _db_connect() as conn:
            found = _chain_or_exit(symbol, lambda: chains.latest_chain(conn, symbol, expiry=wanted, today=today,
                                                                       at=datetime.now(UTC)))
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    underlying, snap = found.underlying, found.snapshot

    name = underlying.display_name or underlying.symbol
    captured = snap.captured_at.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S")
    console.print(f"{escape(name)} expiry {snap.expiry}: captured {captured} IST, spot {snap.spot}, "
                  f"{len(snap.quotes)} quotes stored.", highlight=False)

    def number(value, digits=2):
        return "-" if value is None else f"{value:,.{digits}f}"

    by_key = {(q.strike, q.option_type): q for q in snap.quotes}
    table = Table(title="Option chain around the spot")
    table.add_column("Strike", justify="right")
    for side in ("CE", "PE"):
        for column in ("bid", "ask", "spread %", "OI", "IV", "delta"):
            table.add_column(f"{side} {column}", justify="right")
    table.add_column("Flags", justify="left")
    for strike in cq.strike_window([q.strike for q in snap.quotes], snap.spot, strikes):
        cells = [number(strike, 0)]
        flags = []
        for side in ("CE", "PE"):
            q = by_key.get((strike, side))
            if q is None:
                cells += ["-"] * 6
                continue
            cells += [number(q.bid), number(q.ask), number(cq.spread_pct(q)), number(q.oi, 0), number(q.iv),
                      number(q.delta, 3)]
            side_flags = cq.quote_flags(q)
            if side_flags:
                flags.append(f"{side} {', '.join(side_flags)}")
        cells.append("; ".join(flags) or "-")
        table.add_row(*cells)
    console.print(table)
    console.print(chains.CHAIN_NOTE, highlight=False)


def _show_shortlist(result, name: str, limit: int) -> None:
    from collections import Counter

    from rich.table import Table

    from tradingagents.market import chain_quality as cq
    from tradingagents.market.calendar import IST

    def number(value, digits=2):
        return "-" if value is None else f"{value:,.{digits}f}"

    rules = result.rules
    captured = result.captured_at.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S")
    console.print(f"{escape(name)} expiry {result.expiry}: captured {captured} IST, spot {result.spot}, "
                  f"{result.days_to_expiry} calendar days to expiry at capture. "
                  f"{len(result.eligible)} of {len(result.checked)} contracts eligible.", highlight=False)
    console.print(f"Rules {RULE_VERSION}: {rules.min_days_to_expiry} to {rules.max_days_to_expiry} days to expiry, "
                  f"OI at least {rules.min_oi:,}, volume at least {rules.min_volume:,}, spread at most "
                  f"{rules.max_spread_pct:.2f}%, absolute delta {rules.min_abs_delta:.2f} to "
                  f"{rules.max_abs_delta:.2f}.", highlight=False)

    counts = Counter(r.code for c in result.rejected for r in c.rejections)
    summary = ", ".join(f"{code} {counts[code]}" for code in REJECTION_CODES if counts[code]) or "none"
    console.print(f"Rejections by rule: {summary}.", highlight=False)

    shown_eligible = result.eligible[:limit]
    eligible = Table(title=f"Eligible contracts (showing {len(shown_eligible)} of {len(result.eligible)})")
    for column, justify in (("Type", "left"), ("Strike", "right"), ("Bid", "right"), ("Ask", "right"),
                            ("Spread %", "right"), ("OI", "right"), ("Volume", "right"), ("Delta", "right"),
                            ("Flags", "left")):
        eligible.add_column(column, justify=justify)
    for c in shown_eligible:
        q = c.quote
        eligible.add_row(q.option_type, number(q.strike, 0), number(q.bid), number(q.ask), number(c.spread_pct),
                         number(q.oi, 0), number(q.volume, 0), number(q.delta, 3),
                         ", ".join(cq.quote_flags(q)) or "-")
    if shown_eligible:
        console.print(eligible)
    else:
        console.print("No contract passed every rule.")

    shown_rejected = result.rejected[:limit]
    rejected = Table(title=f"Rejected contracts, nearest to spot first (showing {len(shown_rejected)} of "
                           f"{len(result.rejected)})")
    rejected.add_column("Type", justify="left")
    rejected.add_column("Strike", justify="right")
    rejected.add_column("Reasons", justify="left")
    for c in shown_rejected:
        reasons = "; ".join(f"{r.code}: {r.detail}" for r in c.rejections)
        rejected.add_row(c.quote.option_type, number(c.quote.strike, 0), escape(reasons))
    if shown_rejected:
        console.print(rejected)
    console.print(CAVEAT, highlight=False)


_SHORTLIST_DEFAULTS = ShortlistRules()


@app.command("options-shortlist")
def options_shortlist(
    symbol: str = typer.Argument(..., help="Underlying index or stock name, e.g. NIFTY"),
    expiry: str = typer.Option(None, "--expiry", help="Option expiry, YYYY-MM-DD (default: the nearest stored)"),
    min_days: int = typer.Option(_SHORTLIST_DEFAULTS.min_days_to_expiry, "--min-days", min=0,
                                 help="Fewest calendar days to expiry at capture"),
    max_days: int = typer.Option(_SHORTLIST_DEFAULTS.max_days_to_expiry, "--max-days", min=0,
                                 help="Most calendar days to expiry at capture"),
    min_oi: int = typer.Option(_SHORTLIST_DEFAULTS.min_oi, "--min-oi", min=0,
                               help="Least open interest, in contracts"),
    min_volume: int = typer.Option(_SHORTLIST_DEFAULTS.min_volume, "--min-volume", min=0,
                                   help="Least volume traded on the day, in contracts"),
    max_spread: float = typer.Option(_SHORTLIST_DEFAULTS.max_spread_pct, "--max-spread", min=0,
                                     help="Widest bid-ask spread, as a percent of the mid"),
    min_delta: float = typer.Option(_SHORTLIST_DEFAULTS.min_abs_delta, "--min-delta", min=0, max=1,
                                    help="Smallest absolute delta"),
    max_delta: float = typer.Option(_SHORTLIST_DEFAULTS.max_abs_delta, "--max-delta", min=0, max=1,
                                    help="Largest absolute delta"),
    limit: int = typer.Option(20, "--limit", min=1, help="Rows shown in each table"),
):
    """Shortlist stored contracts on expiry, liquidity, spread and delta, with reasons. Reads the database only."""
    from datetime import UTC, date, datetime

    import psycopg

    from tradingagents.services import chains
    from tradingagents.store import db

    try:
        rules = ShortlistRules(min_days_to_expiry=min_days, max_days_to_expiry=max_days, min_oi=min_oi,
                               min_volume=min_volume, max_spread_pct=max_spread, min_abs_delta=min_delta,
                               max_abs_delta=max_delta)
    except ValueError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None

    today = _india_today(None)
    try:
        wanted = date.fromisoformat(expiry) if expiry else None
    except ValueError:
        console.print("[red]--expiry must be YYYY-MM-DD, e.g. 2026-11-26[/red]")
        raise typer.Exit(code=1) from None

    try:
        with _db_connect() as conn:
            found = _chain_or_exit(symbol, lambda: chains.latest_chain(conn, symbol, expiry=wanted, today=today,
                                                                       at=datetime.now(UTC)))
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None

    underlying = found.underlying
    _show_shortlist(shortlist(found.snapshot, rules), underlying.display_name or underlying.symbol, limit)


@app.command("options-oi")
def options_oi(
    symbol: str = typer.Argument(..., help="Underlying index or stock name, e.g. NIFTY"),
    expiry: str = typer.Option(None, "--expiry", help="Option expiry, YYYY-MM-DD (default: the nearest stored)"),
    min_price: float = typer.Option(oi_iv.DEFAULT_MIN_PRICE_PCT, "--min-price", min=0,
                                    help="Smallest premium move, in percent, that can carry a build-up label"),
    min_oi: float = typer.Option(oi_iv.DEFAULT_MIN_OI_PCT, "--min-oi", min=0,
                                 help="Smallest OI move, in percent, that can carry a build-up label"),
    history_days: int = typer.Option(60, "--history-days", min=1,
                                     help="Days of stored ATM IV to compare the current IV against"),
    limit: int = typer.Option(10, "--limit", min=1, help="Contracts shown in the build-up table"),
):
    """Strike concentration of OI, build-up since the previous capture, and ATM IV context. Reads the database only."""
    from datetime import date

    import psycopg

    from tradingagents.services import chains
    from tradingagents.services.options import oi_view
    from tradingagents.store import db

    today = _india_today(None)
    try:
        wanted = date.fromisoformat(expiry) if expiry else None
    except ValueError:
        console.print("[red]--expiry must be YYYY-MM-DD, e.g. 2026-11-26[/red]")
        raise typer.Exit(code=1) from None

    now = _utc_now()
    try:
        with _db_connect() as conn:
            inputs = _chain_or_exit(symbol, lambda: chains.oi_inputs(conn, symbol, expiry=wanted, today=today, at=now,
                                                                     history_days=history_days))
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None

    underlying = inputs.chain.underlying
    _show_oi_iv(inputs, oi_view(inputs, min_price_pct=min_price, min_oi_pct=min_oi),
                underlying.display_name or underlying.symbol, limit)


def _oi_number(value, digits: int = 0) -> str:
    return "-" if value is None else f"{value:,.{digits}f}"


def _oi_signed(value) -> str:
    return "-" if value is None else f"{value:+.2f}%"


def _show_oi_iv(inputs, view, name, limit) -> None:
    from tradingagents.market.calendar import IST

    snap = inputs.chain.snapshot
    captured = snap.captured_at.astimezone(IST).strftime("%Y-%m-%d %H:%M")
    console.print(f"{escape(name)} expiry {snap.expiry}, captured {captured} IST, spot "
                  f"{_oi_number(snap.spot, 2)}, {view.days_to_expiry} calendar days to expiry.", highlight=False)
    _show_oi_sides(view.concentration, inputs.lot_size)
    _show_build_up(view.build_up, limit)
    _show_iv_context(view.atm_iv, view.iv_context)
    console.print(oi_iv.CAVEAT, highlight=False, soft_wrap=True)
    console.print(oi_iv.IV_CAVEAT, highlight=False, soft_wrap=True)


def _show_oi_sides(conc, lot_size) -> None:
    from rich.table import Table

    sides = Table(title="Open interest by side: observed OI; estimated notional = OI x lot size x spot")
    for column in ("Side", "Contracts", "OI", "Missing OI", "Top strike", "Top strike OI", "Share of side",
                   "Est. notional"):
        sides.add_column(column, justify="left" if column == "Side" else "right")
    for label, side in (("Calls (CE)", conc.calls), ("Puts (PE)", conc.puts)):
        share = "-" if side.top_share_pct is None else f"{side.top_share_pct:.2f}%"
        sides.add_row(label, _oi_number(side.contracts), _oi_number(side.total_oi), _oi_number(side.missing_oi),
                      _oi_number(side.top_strike), _oi_number(side.top_strike_oi), share,
                      _oi_number(side.estimated_notional))
    console.print(sides)
    ratio = "-" if conc.put_call_ratio is None else f"{conc.put_call_ratio:.2f}"
    console.print(f"Put-call OI ratio (put OI over call OI, stored values): {ratio}", highlight=False)
    if lot_size is None:
        console.print("No single option lot size is stored for this expiry, so estimated notional is left empty.",
                      highlight=False)


def _show_build_up(move, limit) -> None:
    from collections import Counter

    from rich.table import Table

    from tradingagents.analysis import futures
    from tradingagents.market.calendar import IST
    from tradingagents.services.options import largest_oi_changes

    if move is None:
        console.print("No earlier stored capture of this expiry, so no build-up is shown.", highlight=False)
        return
    counts = Counter(m.label for m in move.moves)
    labels = (futures.LONG_BUILDUP, futures.SHORT_BUILDUP, futures.SHORT_COVERING, futures.LONG_UNWINDING,
              futures.UNCLEAR, futures.NO_OI, oi_iv.NO_PRICE)
    summary = ", ".join(f"{label} {counts[label]}" for label in labels if counts[label]) or "none"
    since = move.before_at.astimezone(IST).strftime("%Y-%m-%d %H:%M")
    console.print(f"Build-up since {since} IST ({move.minutes:.0f} minutes earlier): {len(move.moves)} contracts "
                  f"compared, {move.unmatched} in one capture only. Labels: {summary}.", highlight=False,
                  soft_wrap=True)
    ranked = largest_oi_changes(move)
    table = Table(title=f"Largest OI changes, up to {limit} contracts (labels are heuristics)")
    for column in ("Side", "Strike", "Premium before", "Premium now", "Premium %", "OI before", "OI now",
                   "OI change", "OI %", "Label"):
        table.add_column(column, justify="left" if column in ("Side", "Label") else "right")
    for m in ranked[:limit]:
        change = "-" if m.oi_change is None else f"{m.oi_change:+,}"
        table.add_row(m.option_type, _oi_number(m.strike), _oi_number(m.ltp_before, 2),
                      _oi_number(m.ltp_after, 2), _oi_signed(m.price_change_pct), _oi_number(m.oi_before),
                      _oi_number(m.oi_after), change, _oi_signed(m.oi_change_pct), m.label)
    console.print(table)


def _show_iv_context(current, ctx) -> None:
    if current is None:
        console.print("No positive ATM IV in this capture, so IV context is not shown.", highlight=False)
        return
    line = (f"ATM IV {current.iv:.2f} at strike {_oi_number(current.strike)} "
            f"({current.sides} side(s) in the mean), {ctx.days_to_expiry} days to expiry: ")
    if ctx.status == oi_iv.OK:
        line += (f"percentile {ctx.percentile:.0f} of {ctx.samples} earlier captures at a comparable tenor "
                 f"on {ctx.sample_days} days.")
    else:
        line += f"no percentile, {ctx.reason}."
    console.print(line, highlight=False, soft_wrap=True)


def _show_option_chart(view, limit: int) -> None:
    from collections import Counter

    from rich.table import Table

    from tradingagents.analysis import option_chart as oc
    from tradingagents.market.calendar import IST

    def stamp(event) -> str:
        return event.confirmed_at.astimezone(IST).strftime("%Y-%m-%d %H:%M")

    contract = view.contract
    name = escape(contract.display_name or contract.symbol)
    console.print(f"{name} ({contract.exchange_segment} {contract.security_id}), expires {contract.expiry}: "
                  f"{view.premium_bars} premium bars up to expiry, {view.underlying_bars} underlying bars.",
                  highlight=False, soft_wrap=True)
    if not view.checks:
        console.print("No premium pattern event on these bars.", highlight=False, soft_wrap=True)
        return

    counts = Counter(check.label for check in view.checks)
    labels = (oc.AGREES, oc.CONFLICTS, oc.NO_UNDERLYING, oc.NEUTRAL)
    summary = ", ".join(f"{label} {counts[label]}" for label in labels)
    console.print(f"{len(view.checks)} premium events: {summary}.", highlight=False, soft_wrap=True)

    table = Table(title=f"{name} {view.timeframe}")
    for column in ("Confirmed (IST)", "Premium pattern", "Premium direction", "Days to expiry", "Label",
                   "Underlying pattern", "Underlying confirmed (IST)"):
        table.add_column(column, justify="right" if column == "Days to expiry" else "left")
    for check in reversed(view.checks[-limit:]):
        under = check.underlying
        table.add_row(stamp(check.premium), escape(check.premium.pattern), check.premium.direction,
                      str(check.days_to_expiry), check.label,
                      escape(under.pattern) if under else "-", stamp(under) if under else "-")
    console.print(table)
    console.print(oc.CAVEAT, highlight=False, soft_wrap=True)


@app.command("options-chart")
def options_chart(
    symbol: str = typer.Argument(..., help="Underlying index or stock name, e.g. NIFTY"),
    expiry: str = typer.Option(..., "--expiry", help="Contract expiry, YYYY-MM-DD, e.g. 2026-11-26"),
    strike: float = typer.Option(..., "--strike", help="Strike price, e.g. 24500"),
    option_type: str = typer.Option(..., "--option-type", help="CE or PE"),
    timeframe: str = typer.Option("1d", "--timeframe", help="1m 5m 15m 25m 60m or 1d"),
    option_source: str = typer.Option("dhan", "--option-source", help="Whose stored premium candles to use"),
    spot_source: str = typer.Option("dhan", "--spot-source", help="Whose stored spot candles to use: dhan or yfinance"),
    limit: int = typer.Option(20, "--limit", min=1, help="Show the newest N premium events"),
):
    """Pattern events on one option's premium, each labelled against the underlying's events. Reads the database only."""
    from datetime import date

    import psycopg

    from tradingagents.analysis import option_chart as oc
    from tradingagents.analysis.option_chart_snapshot import option_chart_snapshot
    from tradingagents.market.calendar import MarketCalendar
    from tradingagents.market.models import Interval
    from tradingagents.store import db

    try:
        day = date.fromisoformat(expiry)
    except ValueError:
        console.print("[red]--expiry must be YYYY-MM-DD, e.g. 2026-11-26[/red]")
        raise typer.Exit(code=1) from None
    try:
        kind = oc.check_option_type(option_type)
    except ValueError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    try:
        tf = Interval(timeframe)
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    if tf not in oc.BAR_LENGTH:
        console.print(f"[red]Option charts take these timeframes: {', '.join(i.value for i in oc.BAR_LENGTH)}[/red]")
        raise typer.Exit(code=1)

    try:
        with _db_connect() as conn:
            view = option_chart_snapshot(conn, symbol, day, strike, kind, tf, calendar=MarketCalendar(),
                                         now=_utc_now(), option_source=option_source,
                                         spot_source=spot_source)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if view.skipped:
        console.print(f"[yellow]{escape(view.skipped)}[/yellow]")
        raise typer.Exit(code=1)
    _show_option_chart(view, limit)


@app.command("options-risk")
def options_risk(
    symbol: str = typer.Argument(..., help="Underlying index or stock name, e.g. NIFTY"),
    expiry: str = typer.Option(..., "--expiry", help="Contract expiry, YYYY-MM-DD, e.g. 2026-11-26"),
    strike: float = typer.Option(..., "--strike", help="Strike price, e.g. 24500"),
    option_type: str = typer.Option(..., "--option-type", help="CE or PE"),
    side: str = typer.Option(..., "--side", help="long (bought) or short (sold)"),
    premium: float = typer.Option(..., "--premium", help="Premium per unit, as paid (long) or received (short)"),
    spot: float = typer.Option(..., "--spot", help="Underlying price the premium was seen at"),
    lots: int = typer.Option(1, "--lots", min=1, help="Number of lots"),
    on: str = typer.Option(None, "--date", help="Valuation day, YYYY-MM-DD (default: today in India)"),
    rate: float = typer.Option(rk.DEFAULT_RATE * 100, "--rate", min=0,
                               help="Assumed annual rate in percent, continuously compounded"),
    spot_moves: str = typer.Option("-5,-2,0,2,5", "--spot-moves", help="Spot moves in percent, comma-separated"),
    iv_shifts: str = typer.Option("-5,0,5", "--iv-shifts", help="Volatility shifts in points, comma-separated"),
    days: str = typer.Option(None, "--days",
                             help="Days passed from the valuation day, comma-separated (default: 0 and days to expiry)"),
):
    """Premium risk and model scenarios for one option position, quantity from the instrument master. Reads the database only."""
    import psycopg

    from tradingagents.services.options import ContractNotFoundError, position_risk, scenario_days
    from tradingagents.store import db

    if side not in (rk.LONG, rk.SHORT):
        console.print("[red]--side must be long or short[/red]")
        raise typer.Exit(code=1)
    expiry_day, strike_price, kind = _option_contract_args(expiry, strike, option_type)
    valuation = _india_today(on)
    move_list = _numbers(spot_moves, "--spot-moves", "-5,-2,0,2,5")
    shift_list = _numbers(iv_shifts, "--iv-shifts", "-5,0,5")
    passed = _numbers(days, "--days", "0,10", whole=True) if days else None
    try:
        dte, passed = scenario_days(expiry_day, valuation, passed)
    except ValueError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None

    try:
        with _db_connect() as conn:
            found = position_risk(conn, symbol, expiry=expiry_day, strike=strike_price, kind=kind, side=side,
                                  premium=premium, spot=spot, lots=lots, days_to_expiry=dte, days_passed=passed,
                                  rate_pct=rate, spot_moves=move_list, iv_shifts=shift_list)
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    except (ContractNotFoundError, ValueError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    _show_risk(found.risk, found.contract.display_name or found.contract.symbol, expiry_day, valuation)


def _numbers(text: str, flag: str, example: str, *, whole: bool = False) -> list:
    """The comma-separated numbers in a flag value. Exits when one is malformed."""
    try:
        return [int(part) if whole else float(part) for part in text.split(",")]
    except ValueError:
        console.print(f"[red]{flag} must be comma-separated numbers, e.g. {example}[/red]")
        raise typer.Exit(code=1) from None


def _rupees(value: float | None) -> str:
    return "unlimited" if value is None else f"Rs {value:,.0f}"


def _show_risk(risk, name: str, expiry, valuation) -> None:
    """Observed figures, then model-derived ones, then the scenario grid and the caveat."""
    from rich.table import Table

    pos = risk.position
    exposure = risk.premium_risk
    console.print(f"{escape(name)} {pos.strike:,.0f} {pos.kind}, {pos.side}: {pos.lots} lot(s) of {pos.lot_size} = "
                  f"{pos.quantity} units; expires {expiry}, {risk.days_to_expiry} calendar days from {valuation}.",
                  highlight=False, soft_wrap=True)
    console.print(f"Observed: premium {pos.premium:,.2f} per unit, premium value {_rupees(exposure.premium_value)}, "
                  f"max loss {_rupees(exposure.max_loss)}, max gain {_rupees(exposure.max_gain)}, "
                  f"breakeven at expiry {exposure.breakeven:,.2f}.", highlight=False, soft_wrap=True)
    console.print(f"Model-derived: implied volatility {risk.base_vol * 100:.2f}% from the premium at spot "
                  f"{risk.spot:,.2f}, model value {risk.base_value:,.2f} per unit. "
                  f"Assumed: rate {risk.rate * 100:.2f}% a year.", highlight=False, soft_wrap=True)
    book = risk.position_greeks
    if risk.greeks is not None and book is not None:
        g = risk.greeks
        console.print(f"Model Greeks per unit: delta {g.delta:+.3f}, gamma {g.gamma:.5f}, theta {g.theta_per_day:+.2f}/day, "
                      f"vega {g.vega_per_point:+.2f}/vol pt, prob. ITM {g.prob_itm * 100:.1f}%. Position: delta "
                      f"{book.delta:+,.1f} units, theta Rs {book.theta_per_day:+,.0f}/day, vega Rs "
                      f"{book.vega_per_point:+,.0f}/vol pt.", highlight=False, soft_wrap=True)
    table = Table(show_header=True, header_style="bold")
    for column in ("Days passed", "Days left", "Spot move %", "Spot", "IV shift (pts)", "IV %",
                   "Value per unit", "P&L (Rs)"):
        table.add_column(column, justify="right")
    for s in risk.scenarios:
        table.add_row(str(s.days_passed), str(s.days_left), f"{s.spot_move:+.2f}", f"{s.spot:,.2f}",
                      f"{s.iv_shift:+.2f}", f"{s.vol * 100:.2f}", f"{s.value:,.2f}", f"{s.pnl:+,.0f}")
    console.print(table)
    console.print(rk.CAVEAT, highlight=False, soft_wrap=True)


@app.command("feed-daemon")
def feed_daemon(
    symbols: Annotated[list[str], typer.Argument(help="Index or stock names as in the Dhan master, e.g. NIFTY TCS")],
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
    from tradingagents.dataflows.vendors import dhan_auth, dhan_instruments as di
    from tradingagents.dataflows.vendors.dhan_feed import DhanFeed
    from tradingagents.market.calendar import IST, CalendarNotAvailableError, MarketCalendar
    from tradingagents.market.daemon import Daemon
    from tradingagents.market.recorder import Recorder
    from tradingagents.market.schedule import upcoming_windows
    from tradingagents.store import backup as backups, db, ticks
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
    with contextlib.suppress(ValueError):  # not the main thread: Ctrl+C is not ours to catch
        previous = signal.signal(signal.SIGINT, lambda *_: daemon.stop())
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
    symbols: Annotated[list[str], typer.Argument(help="Index or stock names, e.g. NIFTY")],
    max_silence: int = typer.Option(60, "--max-silence", min=5, help="Unhealthy if the newest tick is older (seconds)"),
    future: bool = typer.Option(False, "--future", help="Check the nearest future on each SYMBOL instead"),
):
    """Check that the recorder is keeping up. Exits 1 when a session is open and ticks have stopped."""
    from datetime import UTC, datetime, timedelta

    import psycopg

    from tradingagents.market.calendar import CalendarNotAvailableError, MarketCalendar
    from tradingagents.market.health import check_feed_health
    from tradingagents.store import db

    today = _india_today(None)
    try:
        with _db_connect() as conn:
            chosen = [_resolve_instrument(conn, symbol, None, future, on=today).instrument for symbol in symbols]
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

    from tradingagents.store import backup as backups, db

    target = Path(directory) if directory else Path(DEFAULT_CONFIG["data_cache_dir"]).parent / "backups"
    try:
        path = backups.backup(db.database_url(), target, keep=keep, exclude_ticks=exclude_ticks)
    except (backups.BackupError, db.DatabaseNotConfiguredError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    console.print(f"Backup written: {escape(str(path))} ({path.stat().st_size / 1_048_576:.1f} MB); "
                  f"keeping the newest {keep}.", highlight=False, soft_wrap=True)


@app.command("news-collect")
def news_collect(
    region: str = typer.Option(..., "--region", help="india or global: the group this feed belongs to"),
    source: str = typer.Option(..., "--source", help="Publisher or feed label, as you name it"),
    file: str | None = typer.Option(None, "--file", help="A saved RSS or Atom file"),
    url: str | None = typer.Option(None, "--url", help="A feed address to fetch now (needs network)"),
):
    """Store the headlines of one news feed you name: original link, publication and retrieval times, and tags.

    Give exactly one of --file or --url. The article body is not stored.
    """
    import psycopg

    from tradingagents.context import news
    from tradingagents.store import db, news as stored

    if (file is None) == (url is None):
        console.print("[red]Give exactly one of --file or --url.[/red]")
        raise typer.Exit(code=1)
    label = _news_label(source, region)
    content = _news_content(file, url)
    try:
        report = news.parse_feed(content, source=label, region=region, retrieved_at=_utc_now())
    except ValueError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            outcome = stored.store_items(conn, report.items)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    _print_news_summary(report, outcome, label, region)


def _news_label(source: str, region: str) -> str:
    from tradingagents.context import news

    try:
        return news.check_feed_label(source, region)
    except ValueError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None


def _news_content(file: str | None, url: str | None) -> bytes:
    from pathlib import Path

    from tradingagents.dataflows.errors import VendorError
    from tradingagents.dataflows.vendors import news_feed

    try:
        return Path(file).read_bytes() if file is not None else news_feed.fetch_feed(url)
    except (OSError, ValueError, VendorError) as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None


def _print_news_summary(report, outcome, label: str, region: str) -> None:
    from collections import Counter

    console.print(
        f"{escape(label)} ({region}): {len(report.items)} usable, {outcome.added} new, "
        f"{outcome.existing} already stored.", highlight=False,
    )
    if not report.skipped:
        return
    console.print(f"Skipped {len(report.skipped)}:", highlight=False)
    for reason, count in Counter(s.reason for s in report.skipped).most_common():
        console.print(f"  {count} x {escape(reason)}", highlight=False)
    for skipped in report.skipped[:10]:
        console.print(f"  - {escape(skipped.title)}: {escape(skipped.reason)}", highlight=False)


@app.command("news-show")
def news_show(
    region: str | None = typer.Option(None, "--region", help="india or global (default: both)"),
    as_of: str | None = typer.Option(
        None, "--as-of", help=AS_OF_HELP),
    limit: int = typer.Option(20, "--limit", help="Newest items to show"),
):
    """Show the newest stored headlines known at a time: published and retrieved by then. Reads the database only."""
    import psycopg

    from tradingagents.context import news
    from tradingagents.store import db, news as stored

    if region is not None and region not in news.REGIONS:
        console.print(f"[red]--region must be one of: {', '.join(news.REGIONS)}[/red]")
        raise typer.Exit(code=1)
    if limit < 1:
        console.print("[red]--limit must be at least 1.[/red]")
        raise typer.Exit(code=1)
    moment = _as_of_time(as_of)
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            items = stored.recent_items(conn, as_of=moment, region=region, limit=limit)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    _show_news(items, moment)


def _as_of_time(text: str | None):
    from datetime import datetime

    if text is None:
        return _utc_now()
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        moment = None
    if moment is None or moment.tzinfo is None:
        console.print("[red]--as-of must include a UTC offset, e.g. 2026-11-20T09:00+05:30[/red]")
        raise typer.Exit(code=1) from None
    return moment


def _show_news(items, moment) -> None:
    from datetime import timedelta, timezone

    from rich.table import Table

    from tradingagents.context.news import CAVEAT

    ist = timezone(timedelta(hours=5, minutes=30), "IST")
    stamp = f"{moment.astimezone(ist):%Y-%m-%d %H:%M} IST"
    if not items:
        console.print(f"No news stored that was published and retrieved by {stamp}.", highlight=False)
    else:
        table = Table(title=f"News known by {stamp}")
        for column in ("Published (IST)", "Region", "Source", "Headline", "Events", "Sectors", "Entities", "Link"):
            table.add_column(column, justify="left")
        for item in items:
            table.add_row(
                f"{item.published_ts.astimezone(ist):%Y-%m-%d %H:%M}", item.region, escape(item.source),
                escape(item.title), ", ".join(item.events), ", ".join(item.sectors),
                ", ".join(item.entities), escape(item.url),
            )
        console.print(table)
    console.print(CAVEAT, highlight=False, soft_wrap=True)


@app.command("news-scope")
def news_scope(
    symbol: str = typer.Argument(..., help="Symbol, e.g. NIFTY, RELIANCE, CRUDEOIL or USDINR"),
    instrument: str = typer.Option(..., "--instrument", help="index, stock, commodity, currency or vix"),
    sector: str | None = typer.Option(None, "--sector", help="Sector to add to the scope, e.g. banking"),
    focus: str | None = typer.Option(None, "--focus", help="Question words that add topics, e.g. 'rate cut'"),
    as_of: str | None = typer.Option(
        None, "--as-of", help=AS_OF_HELP),
    horizon_days: int = typer.Option(3, "--horizon-days", help="Days back from --as-of to publish time, 1 to 30"),
    limit: int = typer.Option(5, "--limit", min=1, help="Headlines to show per region"),
):
    """Scope news and per-entity sentiment for one instrument, as known at a time. India and global are kept apart.

    Reads the database only. Index constituents come from the weights stored for the IST day of --as-of.
    """
    import psycopg

    from tradingagents.context import scope as sc
    from tradingagents.services.news import NEWS_POOL, scope_news
    from tradingagents.store import db

    if instrument not in sc.INSTRUMENT_TYPES:
        console.print(f"[red]--instrument must be one of: {', '.join(sc.INSTRUMENT_TYPES)}[/red]")
        raise typer.Exit(code=1)
    if sector is not None and sector not in sc.SECTORS:
        console.print(f"[red]--sector must be one of: {', '.join(sc.SECTORS)}[/red]")
        raise typer.Exit(code=1)
    if not sc.MIN_HORIZON_DAYS <= horizon_days <= sc.MAX_HORIZON_DAYS:
        console.print(f"[red]--horizon-days must be {sc.MIN_HORIZON_DAYS} to {sc.MAX_HORIZON_DAYS}.[/red]")
        raise typer.Exit(code=1)
    moment = _as_of_time(as_of)
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            view = scope_news(conn, symbol, instrument, sector=sector, focus=focus, as_of=moment,
                              horizon_days=horizon_days)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    if view.no_weights_on is not None:
        console.print(f"[yellow]No {escape(symbol.upper())} weights stored for {view.no_weights_on}; index constituent "
                      "topics are left out. Load them with index-weights-load.[/yellow]")
    if view.pool_full:
        console.print(f"[yellow]Only the newest {NEWS_POOL} headlines in the horizon were read; "
                      "older ones are left out.[/yellow]")
    _show_scope(symbol, instrument, view.scope, view.result, view.report, limit, focus)


def _show_scope(symbol: str, instrument: str, scope, result, report, limit: int, focus: str | None) -> None:
    from tradingagents.context.news import CAVEAT as NEWS_CAVEAT
    from tradingagents.context.sentiment import CAVEAT as SENTIMENT_CAVEAT

    console.print(
        f"{escape(symbol.upper())} ({instrument}), known by {_ist_stamp(result.as_of)} IST; headlines published "
        f"{_ist_stamp(result.since)} to {_ist_stamp(result.as_of)} IST ({result.horizon_days}-day horizon).",
        highlight=False, soft_wrap=True,
    )
    _show_scope_topics(scope, focus)
    _show_scope_headlines(result, limit)
    _show_sentiment(report)
    console.print(NEWS_CAVEAT, highlight=False, soft_wrap=True)
    console.print(SENTIMENT_CAVEAT, highlight=False, soft_wrap=True)


def _ist_stamp(moment) -> str:
    from tradingagents.market.calendar import IST

    return f"{moment.astimezone(IST):%Y-%m-%d %H:%M}"


def _show_scope_topics(scope, focus: str | None) -> None:
    from rich.table import Table

    table = Table(title="Scope")
    for column in ("Region", "Kind", "Topic", "Why"):
        table.add_column(column, justify="left")
    for topic in scope.topics:
        table.add_row(topic.region, topic.kind, escape(topic.name), escape(topic.reason))
    console.print(table)
    if focus is None:
        return
    if scope.focus_matched:
        console.print(f"Focus words matched: {escape(', '.join(scope.focus_matched))}.", highlight=False)
    else:
        console.print("No focus word matched a topic, so the scope is the same as without --focus.", highlight=False)
    unmatched = [word for word in scope.focus_words if word not in scope.focus_matched]
    if unmatched:
        console.print(f"Focus words with no topic: {escape(', '.join(unmatched))}.", highlight=False)


def _show_scope_headlines(result, limit: int) -> None:
    from rich.table import Table

    from tradingagents.context.news import REGIONS
    from tradingagents.market.calendar import IST

    for region in REGIONS:
        entries = result.in_region(region)
        if not entries:
            console.print(f"No {region} headline in scope within the horizon.", highlight=False)
            continue
        table = Table(title=f"Headlines: {region} ({len(entries)} in scope, newest {min(limit, len(entries))} shown)")
        for column in ("Published (IST)", "Score", "Headline", "Source", "Matched", "Link"):
            table.add_column(column, justify="left")
        for entry in entries[:limit]:
            item = entry.item
            table.add_row(
                f"{item.published_ts.astimezone(IST):%Y-%m-%d %H:%M}", str(entry.score), escape(item.title),
                escape(item.source), escape(", ".join(entry.matched)), escape(item.url),
            )
        console.print(table)
    if result.dropped_duplicates:
        console.print(f"{result.dropped_duplicates} repeated headline(s) left out.", highlight=False)


def _show_sentiment(report) -> None:
    from rich.table import Table

    from tradingagents.context.news import REGIONS

    if not report.entities:
        console.print("No entity-tagged headline in scope within the horizon.", highlight=False)
    else:
        table = Table(title="Sentiment per entity (headline words, not a forecast)")
        for column in ("Region", "Entity", "Headlines", "Positive", "Negative", "Neutral", "Net", "Conflicting",
                       "Source links"):
            table.add_column(column, justify="left")
        for row in report.entities:
            table.add_row(
                row.region, escape(row.entity), str(row.headlines), str(row.positive), str(row.negative),
                str(row.neutral), f"{row.net:+d}", "yes" if row.conflicting else "no",
                escape("\n".join(row.source_links)),
            )
        console.print(table)
    untagged = ", ".join(f"{region} {report.unattributed.get(region, 0)}" for region in REGIONS)
    console.print(f"Headlines with no entity tag: {untagged}.", highlight=False)


def _india_today(on: str | None):
    from datetime import date, datetime

    import pytz

    try:
        return date.fromisoformat(on) if on else datetime.now(pytz.timezone("Asia/Kolkata")).date()
    except ValueError:
        console.print("[red]--date must be YYYY-MM-DD, e.g. 2026-10-26[/red]")
        raise typer.Exit(code=1) from None


def _utc_now():
    """The current time in UTC. A seam: tests replace it to pin the clock."""
    from datetime import UTC, datetime

    return datetime.now(UTC)


def _option_contract_args(expiry: str | None, strike: float | None, option_type: str | None):
    """The option named by --expiry, --strike and --option-type: (date, strike, CE or PE), or None when none is
    given. Exits when only some are given or a value is malformed."""
    from datetime import date

    from tradingagents.analysis.option_chart import check_option_type

    given = [expiry is not None, strike is not None, option_type is not None]
    if not any(given):
        return None
    if not all(given):
        console.print("[red]--expiry, --strike and --option-type go together[/red]")
        raise typer.Exit(code=1)
    try:
        day = date.fromisoformat(expiry)
    except ValueError:
        console.print("[red]--expiry must be YYYY-MM-DD, e.g. 2026-11-26[/red]")
        raise typer.Exit(code=1) from None
    try:
        kind = check_option_type(option_type)
    except ValueError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    return day, strike, kind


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


def _resolve_instrument(conn, symbol: str, segment: str | None, future: bool, on=None):
    """The instrument SYMBOL, --segment and --future name (`services.instruments.resolve`), or a clean exit."""
    from tradingagents.services import instruments as lookup

    try:
        return lookup.resolve(conn, symbol, segment=segment, future=future, on=on or _india_today(None))
    except lookup.InstrumentNotFoundError:
        console.print(f"[red]No current instrument for {escape(symbol)!r}.[/red]")
        raise typer.Exit(code=1) from None


def _chain_or_exit(symbol: str, read):
    """``read()``, a `services.chains` lookup, or a clean exit when the symbol or its stored chain is missing."""
    from tradingagents.services.chains import ChainNotFoundError
    from tradingagents.services.instruments import InstrumentNotFoundError

    try:
        return read()
    except InstrumentNotFoundError:
        console.print(f"[red]No current instrument for {escape(symbol)!r}; "
                      "run `tradingagents db-load-instruments` or check the symbol.[/red]")
        raise typer.Exit(code=1) from None
    except ChainNotFoundError as exc:
        console.print(f"[yellow]{escape(str(exc))}[/yellow]")
        raise typer.Exit(code=1) from None


SOCIAL_SOURCES = ("all", "stocktwits", "reddit")
SOCIAL_TEXT_CHARS = 160  # post text shown per row; the stored text is kept whole


@app.command("social-collect")
def social_collect(
    symbol: str = typer.Argument(..., help="Symbol to record posts for, e.g. AAPL or BTC-USD"),
    source: str = typer.Option("all", "--source", help="all, stocktwits or reddit"),
):
    """Record the posts the StockTwits and Reddit feeds serve now for one symbol, as first seen at this time.

    Needs network. A source that cannot be fetched is reported as unavailable, not as having no posts. The other
    source is still stored, and the command exits 1 if any selected source was unavailable.
    """
    import psycopg

    from tradingagents.context import social
    from tradingagents.dataflows.vendors import reddit, stocktwits
    from tradingagents.store import db, social as stored

    if source not in SOCIAL_SOURCES:
        console.print(f"[red]--source must be one of: {', '.join(SOCIAL_SOURCES)}[/red]")
        raise typer.Exit(code=1)
    ticker = symbol.strip().upper()
    if not ticker:
        console.print("[red]Give a symbol, e.g. AAPL.[/red]")
        raise typer.Exit(code=1)
    now = _utc_now()
    posts = []
    fetched: dict[str, int] = {}
    unavailable: list[str] = []
    if source in ("all", "stocktwits"):
        messages = stocktwits.fetch_stocktwits_raw(ticker)
        if messages is None:
            unavailable.append("stocktwits")
        else:
            found = social.parse_stocktwits(messages, ticker, now)
            fetched["stocktwits"] = len(found)
            posts.extend(found)
    if source in ("all", "reddit"):
        listings = reddit.fetch_reddit_raw(ticker)
        if listings is None:
            unavailable.append("reddit")
        else:
            found = social.parse_reddit(listings, ticker, now)
            fetched["reddit"] = len(found)
            posts.extend(found)
    outcome = None
    if posts:
        try:
            with _db_connect() as conn:
                _require_migrated(conn)
                outcome = stored.store_posts(conn, posts)
        except (ValueError, psycopg.Error) as exc:
            console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
            raise typer.Exit(code=1) from None
    _print_social_summary(ticker, fetched, unavailable, outcome)
    if unavailable:
        raise typer.Exit(code=1)


def _print_social_summary(ticker: str, fetched: dict[str, int], unavailable: list[str], outcome) -> None:
    for name, count in fetched.items():
        console.print(f"{name}: {count} posts", highlight=False)
    for name in unavailable:
        console.print(f"[red]{name}: unavailable. The fetch failed, so this is not a record of no posts.[/red]",
                      highlight=False)
    if outcome is not None:
        console.print(f"{escape(ticker)}: {outcome.added} new, {outcome.existing} already stored.", highlight=False)
    elif not unavailable:
        console.print(f"{escape(ticker)}: no posts in the feeds right now; nothing stored.", highlight=False)


@app.command("social-show")
def social_show(
    symbol: str = typer.Argument(..., help="Symbol, e.g. AAPL"),
    as_of: str | None = typer.Option(None, "--as-of", help=AS_OF_HELP),
    horizon_days: int = typer.Option(3, "--horizon-days", help="Days back from --as-of to publish time, 1 to 30"),
    limit: int = typer.Option(20, "--limit", help="Newest posts to show"),
):
    """Show the newest stored social posts for a symbol known at a time: published and first recorded by then.

    Reads the database only.
    """
    import psycopg

    from tradingagents.context import scope as sc
    from tradingagents.store import db, social as stored

    ticker = symbol.strip().upper()
    if not ticker:
        console.print("[red]Give a symbol, e.g. AAPL.[/red]")
        raise typer.Exit(code=1)
    if not sc.MIN_HORIZON_DAYS <= horizon_days <= sc.MAX_HORIZON_DAYS:
        console.print(f"[red]--horizon-days must be {sc.MIN_HORIZON_DAYS} to {sc.MAX_HORIZON_DAYS}.[/red]")
        raise typer.Exit(code=1)
    if limit < 1:
        console.print("[red]--limit must be at least 1.[/red]")
        raise typer.Exit(code=1)
    moment = _as_of_time(as_of)
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            posts = stored.recent_posts(conn, symbol=ticker, as_of=moment, horizon_days=horizon_days, limit=limit)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    _show_social(ticker, posts, moment, horizon_days)


def _show_social(ticker: str, posts, moment, horizon_days: int) -> None:
    from datetime import timedelta, timezone

    from rich.table import Table

    from tradingagents.context.social import CAVEAT

    ist = timezone(timedelta(hours=5, minutes=30), "IST")
    stamp = f"{moment.astimezone(ist):%Y-%m-%d %H:%M} IST"
    if not posts:
        console.print(
            f"No {escape(ticker)} posts stored that were published in the {horizon_days} days to {stamp} and "
            "first recorded by then.", highlight=False, soft_wrap=True,
        )
    else:
        table = Table(title=f"{escape(ticker)} social posts known by {stamp}")
        for column in ("Published (IST)", "Source", "Venue", "Label", "Text", "Post id"):
            table.add_column(column, justify="left")
        for post in posts:
            text = " ".join(post.text.split())
            if len(text) > SOCIAL_TEXT_CHARS:
                text = text[:SOCIAL_TEXT_CHARS - 3] + "..."
            table.add_row(
                f"{post.published_at.astimezone(ist):%Y-%m-%d %H:%M}", post.source, escape(post.venue),
                escape(post.label or ""), escape(text), escape(post.post_id),
            )
        console.print(table)
    console.print(CAVEAT, highlight=False, soft_wrap=True)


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


@app.command("pipeline-prune")
def pipeline_prune(
    calculation_days: int = typer.Option(30, "--calculation-days", min=1, max=3650),
    provider_days: int = typer.Option(180, "--provider-days", min=1, max=3650),
):
    """Drop old calculated snapshots/runs and unreferenced provider attempts. Raw market data is untouched."""
    import psycopg

    from tradingagents.store import db, pipeline

    try:
        with _db_connect() as conn:
            result = pipeline.prune(conn, calculation_days=calculation_days, provider_days=provider_days)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    console.print("Removed " + ", ".join(f"{count} {name.replace('_', ' ')}" for name, count in result.items()) + ".")


@app.command("ingest")
def ingest(
    fno_provider: str = typer.Option("dhan", "--fno-provider", envvar="TRADINGAGENTS_FNO_PROVIDER",
                                     help="Primary F&O provider: dhan or upstox"),
    participants: bool = typer.Option(True, "--participants/--no-participants",
                                      envvar="TRADINGAGENTS_PARTICIPANTS_AUTOSYNC",
                                      help="Sync the official NSE participant reports after 19:00 IST"),
):
    """Run the provider schedulers (Yahoo, FRED, NSE participants, F&O capture) until Ctrl+C.

    Start the API with TRADINGAGENTS_SCHEDULERS=false to keep polling in this process only. Several copies are safe:
    each job runs in one process at a time.
    """
    import logging
    import signal
    import threading

    from tradingagents.market.calendar import MarketCalendar
    from tradingagents.services.ingest import start_ingest, stop_ingest
    from tradingagents.store import db

    provider = fno_provider.strip().lower()
    if provider not in ("dhan", "upstox"):
        console.print(f"[red]--fno-provider must be dhan or upstox, not {escape(provider)!r}.[/red]")
        raise typer.Exit(code=1)
    try:
        url = db.database_url()
    except db.DatabaseNotConfiguredError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    stopping = threading.Event()
    previous = None
    with contextlib.suppress(ValueError):  # not the main thread: Ctrl+C is not ours to catch
        previous = signal.signal(signal.SIGINT, lambda *_: stopping.set())
    jobs = start_ingest(url, calendar=MarketCalendar(), fno_provider=provider, participants_autosync=participants)
    console.print(f"Ingest running: {', '.join(job.thread.name for job in jobs)}. Ctrl+C stops.", highlight=False)
    try:
        while not stopping.wait(1.0):
            pass
    finally:
        stop_ingest(jobs)
        if previous is not None:
            signal.signal(signal.SIGINT, previous)
    console.print("Ingest stopped.")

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
    expiry: str = typer.Option(None, "--expiry", help="Option on SYMBOL: expiry, YYYY-MM-DD (with --strike and --option-type)"),
    strike: float = typer.Option(None, "--strike", help="Option on SYMBOL: strike (with --expiry and --option-type)"),
    option_type: str = typer.Option(None, "--option-type", help="Option on SYMBOL: CE or PE (with --expiry and --strike)"),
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
    contract = _option_contract_args(expiry, strike, option_type)
    if contract and future:
        console.print("[red]--future cannot be combined with --expiry, --strike and --option-type[/red]")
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
            if contract:
                found = instruments.option_contract(conn, symbol, *contract)
                matches = [found] if found else []
            elif future:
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
    from datetime import UTC, datetime

    import psycopg
    from rich.table import Table

    from tradingagents.market import aggregate as agg
    from tradingagents.market.calendar import IST, MarketCalendar
    from tradingagents.market.models import Interval
    from tradingagents.services.candles import candle_view
    from tradingagents.store import db

    try:
        target = Interval(interval)
        base_tf = Interval(base) if base else None
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval)}[/red]")
        raise typer.Exit(code=1) from None
    first, last = _india_today(start), _india_today(end)

    try:
        with _db_connect() as conn:
            inst = _resolve_instrument(conn, symbol, segment, future, on=last).instrument
            view = candle_view(conn, provider_name, inst, target, first, last, base=base_tf, partial=partial,
                               calendar=MarketCalendar(), now=datetime.now(UTC))
    except psycopg.Error as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    except ValueError as exc:  # the base cannot build the target
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    if not view.rows:
        console.print(f"[yellow]No stored {view.base} candles from {escape(provider_name)} for "
                      f"{escape(inst.display_name or inst.symbol)} in that range; run `candles-backfill` first.[/yellow]")
        raise typer.Exit(code=1)
    bars = view.bars

    table = Table(title=f"{inst.display_name or inst.symbol} {target} from {view.base} ({provider_name})")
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
    short = view.short
    console.print(f"{len(bars)} bars" + (f"; {short} built from fewer base bars than expected" if short else ""))


@app.command("setup-report")
def setup_report(
    symbol: str = typer.Argument(..., help="Index, stock or commodity symbol, e.g. NIFTY or RELIANCE"),
    timeframe: str = typer.Option("1d", "--timeframe", help="Bar size, e.g. 1m, 15m or 1d"),
    provider: str = typer.Option("dhan", "--provider", help="Candle source: dhan or yfinance"),
    segment: str | None = typer.Option(None, "--segment", help="Exchange segment when a symbol is listed in several"),
    as_of: str | None = typer.Option(None, "--as-of", help=AS_OF_HELP),
    out: str | None = typer.Option(None, "--out", help="Folder for the saved report (default: the results folder)"),
):
    """Write a setup report for one instrument as known at a time: stored technical, futures, options and context facts.

    Reads the database only. A section with no stored facts abstains and names the command that would supply them.
    Prints the report and saves it as a Markdown and a JSON file.
    """
    from pathlib import Path

    import psycopg

    from tradingagents.analysis import setup_report as sr, setup_report_snapshot as snap
    from tradingagents.dataflows.symbols import safe_ticker_component
    from tradingagents.market.calendar import IST
    from tradingagents.market.models import Interval
    from tradingagents.store import db

    try:
        tf = Interval(timeframe)
    except ValueError:
        console.print(f"[red]Timeframes are {', '.join(i.value for i in Interval if i is not Interval.MAX)}[/red]")
        raise typer.Exit(code=1) from None
    if tf is Interval.MAX:
        console.print("[red]max is a single bar, so a setup report has no series to read.[/red]")
        raise typer.Exit(code=1)
    moment = _as_of_time(as_of)
    try:
        with _db_connect() as conn:
            _require_migrated(conn)
            report = snap.gather(conn, symbol, tf, provider=provider, as_of=moment, segment=segment)
    except (ValueError, psycopg.Error) as exc:
        console.print(f"[red]{escape(db.scrub(str(exc)))}[/red]")
        raise typer.Exit(code=1) from None
    text = sr.render(report)
    folder = Path(out) if out else Path(DEFAULT_CONFIG["results_dir"]) / "setup_reports"
    stem = f"{safe_ticker_component(symbol)}_{tf.value}_{moment.astimezone(IST):%Y%m%d-%H%M}"
    md_path, json_path = folder / f"{stem}.md", folder / f"{stem}.json"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        md_path.write_text(text, encoding="utf-8")
        json_path.write_text(sr.to_json(report), encoding="utf-8")
    except OSError as exc:
        console.print(f"[red]Could not save the report: {escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    console.print(text, markup=False, highlight=False, soft_wrap=True)
    console.print(f"Saved {md_path} and {json_path}.", markup=False, highlight=False, soft_wrap=True)


if __name__ == "__main__":
    app()
