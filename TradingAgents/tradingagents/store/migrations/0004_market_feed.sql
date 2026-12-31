-- Raw live-feed records, kept as received. Ticks and open-interest updates are
-- partitioned by receive time, one partition per India day, created by
-- store.ticks.ensure_partitions before a batch is written. There is deliberately
-- no default partition: a day nobody prepared fails loudly instead of landing
-- somewhere it would later block that day's partition.
CREATE TABLE market.tick (
    source           text        NOT NULL,
    exchange_segment text        NOT NULL,
    security_id      text        NOT NULL,
    exchange_time    timestamptz NOT NULL,
    received_time    timestamptz NOT NULL,
    ltp              numeric     NOT NULL,
    last_quantity    bigint,
    volume           bigint,
    oi               bigint,
    bid              numeric,
    bid_quantity     bigint,
    ask              numeric,
    ask_quantity     bigint,
    CHECK (ltp > 0)
) PARTITION BY RANGE (received_time);

CREATE INDEX tick_instrument_time
    ON market.tick (source, exchange_segment, security_id, received_time);

CREATE TABLE market.oi_update (
    source           text        NOT NULL,
    exchange_segment text        NOT NULL,
    security_id      text        NOT NULL,
    received_time    timestamptz NOT NULL,
    oi               bigint      NOT NULL
) PARTITION BY RANGE (received_time);

CREATE INDEX oi_update_instrument_time
    ON market.oi_update (source, exchange_segment, security_id, received_time);

-- Sent once per subscription: the previous session's close and open interest.
CREATE TABLE market.prev_close (
    source           text        NOT NULL,
    exchange_segment text        NOT NULL,
    security_id      text        NOT NULL,
    received_time    timestamptz NOT NULL,
    price            numeric     NOT NULL,
    oi               bigint,
    PRIMARY KEY (source, exchange_segment, security_id, received_time)
);

-- An option chain as the provider served it at one moment, kept as a whole so a
-- snapshot can be replayed exactly. captured_at is our receive time.
CREATE TABLE market.chain_snapshot (
    id                      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source                  text        NOT NULL,
    underlying_segment      text        NOT NULL,
    underlying_security_id  text        NOT NULL,
    expiry                  date        NOT NULL,
    spot                    numeric,
    captured_at             timestamptz NOT NULL,
    UNIQUE (source, underlying_segment, underlying_security_id, expiry, captured_at)
);

CREATE TABLE market.chain_quote (
    snapshot_id      bigint  NOT NULL REFERENCES market.chain_snapshot (id) ON DELETE CASCADE,
    strike           numeric NOT NULL,
    option_type      text    NOT NULL CHECK (option_type IN ('CE', 'PE')),
    security_id      text,
    ltp              numeric,
    average_price    numeric,
    bid              numeric,
    bid_quantity     bigint,
    ask              numeric,
    ask_quantity     bigint,
    volume           bigint,
    previous_volume  bigint,
    oi               bigint,
    previous_oi      bigint,
    previous_close   numeric,
    iv               numeric,
    delta            numeric,
    gamma            numeric,
    theta            numeric,
    vega             numeric,
    PRIMARY KEY (snapshot_id, strike, option_type)
);

-- One row per recorder run, with its totals once it ends.
CREATE TABLE ops.recorder_run (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source           text        NOT NULL,
    mode             text        NOT NULL,
    instruments      integer     NOT NULL,
    started_at       timestamptz NOT NULL,
    finished_at      timestamptz,
    status           text        NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'finished', 'failed')),
    ticks            bigint      NOT NULL DEFAULT 0,
    oi_updates       bigint      NOT NULL DEFAULT 0,
    prev_closes      bigint      NOT NULL DEFAULT 0,
    notices          bigint      NOT NULL DEFAULT 0,
    dropped          bigint      NOT NULL DEFAULT 0,
    flushes          bigint      NOT NULL DEFAULT 0,
    db_errors        bigint      NOT NULL DEFAULT 0,
    max_age_seconds  numeric,
    error            text
);

-- Health while a run is going: what happened since the previous sample.
CREATE TABLE ops.recorder_sample (
    run_id           bigint      NOT NULL REFERENCES ops.recorder_run (id) ON DELETE CASCADE,
    sampled_at       timestamptz NOT NULL,
    ticks            integer     NOT NULL,
    oi_updates       integer     NOT NULL,
    notices          integer     NOT NULL,
    dropped          integer     NOT NULL,
    backlog          integer     NOT NULL,
    max_age_seconds  numeric,
    flush_seconds    numeric     NOT NULL,
    PRIMARY KEY (run_id, sampled_at)
);

-- Notices from the feed itself, gaps included: where data is missing is recorded, never filled.
CREATE TABLE ops.feed_notice (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id           bigint REFERENCES ops.recorder_run (id) ON DELETE SET NULL,
    source           text        NOT NULL,
    kind             text        NOT NULL,
    noticed_at       timestamptz NOT NULL,
    detail           text        NOT NULL,
    since            timestamptz,
    exchange_segment text,
    security_id      text
);

CREATE INDEX feed_notice_time ON ops.feed_notice (noticed_at);
