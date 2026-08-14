ALTER TABLE orders
  ADD COLUMN IF NOT EXISTS connection_id BIGINT REFERENCES exchange_connections(id),
  ADD COLUMN IF NOT EXISTS venue_order_id VARCHAR(64);

COMMENT ON COLUMN orders.connection_id IS 'LIVE 订单绑定的 exchange_connections.id；PAPER 为 NULL';
COMMENT ON COLUMN orders.venue_order_id IS '交易所订单 id（Binance orderId 等）';
COMMENT ON COLUMN orders.status IS 'NEW | SUBMITTED | FILLED | REJECTED | CANCELLED';

CREATE INDEX IF NOT EXISTS idx_orders_connection ON orders (connection_id)
  WHERE connection_id IS NOT NULL;
