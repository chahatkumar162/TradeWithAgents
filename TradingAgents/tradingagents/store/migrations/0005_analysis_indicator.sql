-- Technical indicator values, one row per bar and indicator, computed from stored
-- candles (see analysis/indicators.py for the formulas). The key is the bar, not the
-- computation, so recomputing writes the same rows again; a changed rule_version or a
-- history that grew backwards changes the values in place. bars_used is how many bars
-- from the start of the stored history the value rests on (for vwap: how many bars of
-- the session so far), so a reader can judge how far a recursive indicator has settled.
CREATE TABLE analysis.indicator (
    source           text        NOT NULL,
    exchange_segment text        NOT NULL,
    security_id      text        NOT NULL,
    timeframe        text        NOT NULL,
    start_ts         timestamptz NOT NULL,
    name             text        NOT NULL,
    value            numeric     NOT NULL,
    bars_used        integer     NOT NULL CHECK (bars_used >= 1),
    rule_version     text        NOT NULL,
    computed_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source, exchange_segment, security_id, timeframe, start_ts, name)
);

CREATE INDEX indicator_latest
    ON analysis.indicator (source, exchange_segment, security_id, timeframe, name, start_ts DESC);
