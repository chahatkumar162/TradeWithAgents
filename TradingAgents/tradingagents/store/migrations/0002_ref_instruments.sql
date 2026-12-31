-- One row per validity period of a contract: a changed lot size or a delisting
-- closes the old row (valid_to) instead of overwriting it.
CREATE TABLE ref.instrument (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source            text    NOT NULL,
    exchange_segment  text    NOT NULL,
    security_id       text    NOT NULL,
    instrument        text    NOT NULL,
    symbol            text    NOT NULL,
    underlying_symbol text    NOT NULL DEFAULT '',
    display_name      text    NOT NULL DEFAULT '',
    lot_size          integer NOT NULL,
    expiry            date,
    strike            numeric,
    option_type       text CHECK (option_type IN ('CE', 'PE')),
    valid_from        date    NOT NULL,
    valid_to          date,
    CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

CREATE UNIQUE INDEX instrument_current_key
    ON ref.instrument (source, exchange_segment, security_id)
    WHERE valid_to IS NULL;

CREATE INDEX instrument_current_underlying
    ON ref.instrument (underlying_symbol, instrument, expiry)
    WHERE valid_to IS NULL;

CREATE TABLE ops.instrument_load (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source     text        NOT NULL,
    as_of      date        NOT NULL,
    row_count  integer     NOT NULL,
    added      integer     NOT NULL,
    changed    integer     NOT NULL,
    removed    integer     NOT NULL,
    unchanged  integer     NOT NULL,
    loaded_at  timestamptz NOT NULL DEFAULT now()
);
