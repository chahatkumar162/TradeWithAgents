"""Store the day's instrument master in ``ref.instrument``.

Each row is one validity period of one contract, keyed by source, exchange
segment and security ID. A load adds new contracts, closes the period of ones
that changed or disappeared, and leaves the rest untouched, so reloading the
same file changes nothing and earlier lot sizes stay queryable.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

import psycopg

from tradingagents.market.models import Instrument

Key = tuple[str, str]

_SELECT_CURRENT = """
SELECT id, exchange_segment, security_id, valid_from,
       instrument, symbol, underlying_symbol, display_name, lot_size, expiry, strike, option_type
  FROM ref.instrument
 WHERE source = %s AND valid_to IS NULL
"""

_UPDATE = """
UPDATE ref.instrument
   SET instrument = %s, symbol = %s, underlying_symbol = %s, display_name = %s,
       lot_size = %s, expiry = %s, strike = %s, option_type = %s
 WHERE id = %s
"""

_COPY = """
COPY ref.instrument (source, exchange_segment, security_id, instrument, symbol, underlying_symbol,
                     display_name, lot_size, expiry, strike, option_type, valid_from)
FROM STDIN
"""


def _values(inst: Instrument) -> tuple:
    return (inst.instrument, inst.symbol, inst.underlying_symbol, inst.display_name,
            inst.lot_size, inst.expiry, inst.strike, inst.option_type)


def _normalise(values: tuple) -> tuple:
    # The database returns strike as Decimal; compare it as the parser's float.
    *head, strike, option_type = values
    return (*head, None if strike is None else float(strike), option_type)


@dataclass(frozen=True)
class CurrentRow:
    id: int
    valid_from: date
    attributes: tuple


@dataclass
class LoadPlan:
    added: list[Instrument] = field(default_factory=list)
    changed: list[tuple[CurrentRow, Instrument]] = field(default_factory=list)
    removed: list[CurrentRow] = field(default_factory=list)
    unchanged: int = 0


@dataclass(frozen=True)
class LoadSummary:
    source: str
    as_of: date
    rows: int
    added: int
    changed: int
    removed: int
    unchanged: int


def plan_load(current: dict[Key, CurrentRow], incoming: Iterable[Instrument]) -> LoadPlan:
    """Compare the stored open rows with the incoming master."""
    plan = LoadPlan()
    seen: set[Key] = set()
    for inst in incoming:
        key = (inst.exchange_segment, inst.security_id)
        if key in seen:
            raise ValueError(f"Instrument {key[0]} {key[1]} appears twice in the master.")
        seen.add(key)
        row = current.get(key)
        if row is None:
            plan.added.append(inst)
        elif row.attributes == _normalise(_values(inst)):
            plan.unchanged += 1
        else:
            plan.changed.append((row, inst))
    plan.removed = [row for key, row in current.items() if key not in seen]
    return plan


def load_instruments(conn: psycopg.Connection, instruments: list[Instrument], as_of: date,
                     source: str = "dhan") -> LoadSummary:
    """Load one day's master in a single transaction; refuses a day older than the last load."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"ref.instrument:{source}",))
        last = conn.execute(
            "SELECT max(as_of) FROM ops.instrument_load WHERE source = %s", (source,)
        ).fetchone()[0]
        if last is not None and as_of < last:
            raise ValueError(f"The {source} master for {last} is already loaded; refusing older {as_of}.")

        current = {
            (r[1], r[2]): CurrentRow(r[0], r[3], _normalise(tuple(r[4:])))
            for r in conn.execute(_SELECT_CURRENT, (source,))
        }
        plan = plan_load(current, instruments)

        # A row opened today is corrected in place; an older one is closed and replaced.
        rewrite = [(row.id, inst) for row, inst in plan.changed if row.valid_from == as_of]
        replace = [(row, inst) for row, inst in plan.changed if row.valid_from != as_of]
        close = [row.id for row in plan.removed] + [row.id for row, _ in replace]
        insert = plan.added + [inst for _, inst in replace]

        if close:
            conn.execute("UPDATE ref.instrument SET valid_to = %s WHERE id = ANY(%s)", (as_of, close))
        if rewrite:
            with conn.cursor() as cur:
                cur.executemany(_UPDATE, [(*_values(inst), row_id) for row_id, inst in rewrite])
        if insert:
            with conn.cursor() as cur, cur.copy(_COPY) as copy:
                for inst in insert:
                    copy.write_row((source, inst.exchange_segment, inst.security_id, *_values(inst), as_of))

        summary = LoadSummary(source, as_of, len(instruments), len(plan.added), len(plan.changed),
                              len(plan.removed), plan.unchanged)
        conn.execute(
            "INSERT INTO ops.instrument_load (source, as_of, row_count, added, changed, removed, unchanged)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (source, as_of, summary.rows, summary.added, summary.changed, summary.removed,
             summary.unchanged),
        )
    return summary


def current_counts(conn: psycopg.Connection) -> list[tuple[str, int, date | None]]:
    """Per source: open instrument rows and the date of the last load."""
    return conn.execute(
        """
        SELECT i.source, count(*), (SELECT max(as_of) FROM ops.instrument_load l WHERE l.source = i.source)
          FROM ref.instrument i
         WHERE i.valid_to IS NULL
         GROUP BY i.source
         ORDER BY i.source
        """
    ).fetchall()


_INSTRUMENT_COLUMNS = ("security_id, exchange_segment, instrument, symbol, underlying_symbol, display_name,"
                       " lot_size, expiry, strike, option_type")


def _instrument(row) -> Instrument:
    return Instrument(row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7],
                      None if row[8] is None else float(row[8]), row[9])


def find_underlying(conn: psycopg.Connection, symbol: str, exchange_segment: str | None = None,
                    source: str = "dhan") -> list[Instrument]:
    """Current index or stock rows whose symbol, underlying or display name is ``symbol``.

    NSE is listed before BSE, and indices before stocks.
    """
    rows = conn.execute(
        f"SELECT {_INSTRUMENT_COLUMNS} FROM ref.instrument"
        " WHERE source = %s AND valid_to IS NULL AND instrument IN ('INDEX', 'EQUITY')"
        "   AND %s IN (upper(underlying_symbol), upper(symbol), upper(display_name))"
        "   AND (%s::text IS NULL OR exchange_segment = %s)"
        " ORDER BY instrument DESC, exchange_segment = 'NSE_EQ' DESC, exchange_segment",
        (source, symbol.strip().upper(), exchange_segment, exchange_segment),
    ).fetchall()
    return [_instrument(r) for r in rows]


def nearest_future(conn: psycopg.Connection, underlying: str, as_of: date,
                   source: str = "dhan") -> Instrument | None:
    """The current future on ``underlying`` expiring soonest on or after ``as_of``, NSE first."""
    row = conn.execute(
        f"SELECT {_INSTRUMENT_COLUMNS} FROM ref.instrument"
        " WHERE source = %s AND valid_to IS NULL AND instrument IN ('FUTIDX', 'FUTSTK')"
        "   AND upper(underlying_symbol) = %s AND expiry >= %s"
        " ORDER BY exchange_segment <> 'NSE_FNO', expiry LIMIT 1",
        (source, underlying.strip().upper(), as_of),
    ).fetchone()
    return None if row is None else _instrument(row)
