-- Indecision patterns (a doji, an inside bar) have no direction, so pattern_event.direction also allows 'neutral'.
ALTER TABLE analysis.pattern_event DROP CONSTRAINT pattern_event_direction_check;
ALTER TABLE analysis.pattern_event
    ADD CONSTRAINT pattern_event_direction_check CHECK (direction IN ('bullish', 'bearish', 'neutral'));
