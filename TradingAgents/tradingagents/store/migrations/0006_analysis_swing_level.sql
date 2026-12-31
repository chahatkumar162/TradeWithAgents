-- Swing highs and lows (support and resistance candidates) found in stored candles; see
-- analysis/levels.py for the rules. confirmed_at is the earliest moment the level was
-- knowable: the close of the bar `swing_window` bars after the pivot. A level must not be
-- used for any decision made before it. broken_at is when a later close went beyond it.
-- Recomputing keeps the table equal to what the stored candles give now: new rows appear,
-- broken_at is filled in, and rows the candles no longer support are removed.
CREATE TABLE analysis.swing_level (
    source           text        NOT NULL,
    exchange_segment text        NOT NULL,
    security_id      text        NOT NULL,
    timeframe        text        NOT NULL,
    swing_window     smallint    NOT NULL CHECK (swing_window >= 1),
    kind             text        NOT NULL CHECK (kind IN ('high', 'low')),
    pivot_ts         timestamptz NOT NULL,
    price            numeric     NOT NULL,
    confirmed_at     timestamptz NOT NULL,
    broken_at        timestamptz,
    rule_version     text        NOT NULL,
    computed_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source, exchange_segment, security_id, timeframe, swing_window, kind, pivot_ts),
    CHECK (confirmed_at > pivot_ts),
    CHECK (broken_at IS NULL OR broken_at > confirmed_at)
);

CREATE INDEX swing_level_known
    ON analysis.swing_level (source, exchange_segment, security_id, timeframe, confirmed_at);
