-- V7 already created signals.book_id (nullable, no FK) plus
-- uq_signals_book (book_id, instrument_id, interval, bar_time) WHERE book_id IS NOT NULL
-- and chk_signals_source (strategy_id XOR book_id).
-- strategy_books exists from V15; attach the FK now.

ALTER TABLE signals
    ADD CONSTRAINT fk_signals_book
    FOREIGN KEY (book_id) REFERENCES strategy_books(id) ON DELETE CASCADE;

COMMENT ON TABLE strategy_books IS '策略融合 Book；PRIORITY 融合由 fusion_engine 写 signals.book_id';
COMMENT ON COLUMN signals.book_id IS 'P4 融合信号所属 Book；策略信号恒为 NULL；FK → strategy_books';
