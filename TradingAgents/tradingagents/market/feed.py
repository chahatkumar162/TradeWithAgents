"""The interface a live market feed implements.

Kept apart from ``MarketDataProvider``: a feed pushes events for as long as it is
open, a provider answers one request. Consumers (the recorder, the live agents)
depend on this, never on a vendor module.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol, runtime_checkable

from tradingagents.market.models import FeedEvent, Instrument


@runtime_checkable
class MarketFeed(Protocol):
    name: str

    def stream(self, instruments: list[Instrument]) -> Iterator[FeedEvent]:
        """Events for ``instruments`` until ``close()`` is called.

        Reconnects on its own after a dropped connection and says so with a
        ``FeedNotice("gap")``; it never invents data for the time it was away.
        Raises a ``VendorError`` for a failure that retrying cannot fix.
        """

    def close(self) -> None:
        """Stop ``stream`` at its next opportunity; safe to call from another thread."""
