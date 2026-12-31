-- Candles as each provider served them: the same instrument from two sources is
-- kept twice, never merged. Instruments are identified by Dhan's segment and
-- security ID, which stay stable while ref.instrument rows change.
CREATE TABLE market.candle (
    source           text        NOT NULL,
    exchange_segment text        NOT NULL,
    security_id      text        NOT NULL,
    timeframe        text        NOT NULL,
    start_ts         timestamptz NOT NULL,
    open             numeric     NOT NULL,
    high             numeric     NOT NULL,
    low              numeric     NOT NULL,
    close            numeric     NOT NULL,
    volume           bigint      NOT NULL,
    oi               bigint,
    fetched_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source, exchange_segment, security_id, timeframe, start_ts),
    CHECK (low <= high AND low <= open AND low <= close AND high >= open AND high >= close),
    CHECK (volume >= 0)
);

CREATE TABLE ops.candle_fetch (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source           text        NOT NULL,
    exchange_segment text        NOT NULL,
    security_id      text        NOT NULL,
    timeframe        text        NOT NULL,
    range_start      timestamptz NOT NULL,
    range_end        timestamptz NOT NULL,
    fetched          integer     NOT NULL,
    inserted         integer     NOT NULL,
    updated          integer     NOT NULL,
    unchanged        integer     NOT NULL,
    rejected         integer     NOT NULL,
    missing          integer     NOT NULL,
    issues           jsonb       NOT NULL DEFAULT '[]',
    finished_at      timestamptz NOT NULL DEFAULT now()
);
