-- Detectors and the events they emit; see analysis/patterns for the rules.
--
-- analysis.detector_version records the exact parameters of every detector version that has produced
-- events. A version's parameters never change: registering the same name and version with other
-- parameters is refused, so a stored event always means what it meant when it was written.
CREATE TABLE analysis.detector_version (
    name          text        NOT NULL,
    version       text        NOT NULL,
    params        jsonb       NOT NULL,
    params_hash   text        NOT NULL,
    description   text        NOT NULL,
    registered_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (name, version)
);

-- One row per pattern found: for the breakout/retest detector, one breakout and at most one retest per level.
-- confirmed_at is when the pattern became knowable (the close of its confirming bar); invalidated_at is when
-- a later close showed it had failed, set only for failures inside the rule's tracking window. Recomputing
-- keeps the table equal to what the candles give now, per instrument, timeframe, detector and version.
CREATE TABLE analysis.pattern_event (
    source             text        NOT NULL,
    exchange_segment   text        NOT NULL,
    security_id        text        NOT NULL,
    timeframe          text        NOT NULL,
    detector           text        NOT NULL,
    detector_version   text        NOT NULL,
    pattern            text        NOT NULL,
    direction          text        NOT NULL CHECK (direction IN ('bullish', 'bearish')),
    anchor_ts          timestamptz NOT NULL,
    confirmed_at       timestamptz NOT NULL,
    price              numeric     NOT NULL,
    invalidation_price numeric     NOT NULL,
    invalidation_rule  text        NOT NULL,
    invalidated_at     timestamptz,
    evidence           jsonb       NOT NULL,
    computed_at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source, exchange_segment, security_id, timeframe, detector, detector_version, pattern,
                 direction, anchor_ts),
    FOREIGN KEY (detector, detector_version) REFERENCES analysis.detector_version (name, version),
    CHECK (confirmed_at > anchor_ts),
    CHECK (invalidated_at IS NULL OR invalidated_at > confirmed_at)
);

CREATE INDEX pattern_event_known
    ON analysis.pattern_event (source, exchange_segment, security_id, timeframe, confirmed_at);
