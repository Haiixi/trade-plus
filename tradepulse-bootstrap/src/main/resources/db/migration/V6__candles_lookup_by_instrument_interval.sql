CREATE INDEX IF NOT EXISTS idx_candles_instrument_interval_time
    ON candles (instrument_id, interval, open_time DESC);
