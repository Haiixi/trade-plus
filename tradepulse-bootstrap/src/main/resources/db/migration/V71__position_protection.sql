-- 第 28 轮：持仓保护（止损/止盈触发单）、保护腿、审计事件与人工处置动作。
-- 与 Python 保护执行器共用契约：表名/列名/状态值/事件词表不得单方更改。

ALTER TABLE orders DROP CONSTRAINT ck_orders_order_source;
ALTER TABLE orders ADD CONSTRAINT ck_orders_order_source
  CHECK (order_source IN ('MANUAL', 'PLAN', 'LIQUIDATION', 'PROTECTION'));

CREATE TABLE position_protections (
  id                    BIGSERIAL PRIMARY KEY,
  public_id             UUID NOT NULL UNIQUE,
  account_id            BIGINT NOT NULL REFERENCES accounts(id),
  trade_task_id         BIGINT NOT NULL REFERENCES trade_tasks(id) ON DELETE CASCADE,
  allocation_id         BIGINT REFERENCES strategy_allocations(id) ON DELETE SET NULL,
  entry_order_id        BIGINT NOT NULL UNIQUE REFERENCES orders(id) ON DELETE CASCADE,
  connection_id         BIGINT NOT NULL REFERENCES exchange_connections(id),
  instrument_id         VARCHAR(64) NOT NULL,
  inst_id               VARCHAR(32) NOT NULL,
  venue                 VARCHAR(16) NOT NULL DEFAULT 'DEEPCOIN',
  direction             VARCHAR(8) NOT NULL,
  entry_price           NUMERIC(36,18) NOT NULL,
  stop_price            NUMERIC(36,18),
  take_profit_price     NUMERIC(36,18),
  planned_quantity      NUMERIC(36,18) NOT NULL,
  contracts             NUMERIC(36,18),
  contract_value        NUMERIC(36,18),
  leverage              INTEGER NOT NULL,
  status                VARCHAR(24) NOT NULL,
  fallback_mode         VARCHAR(16) NOT NULL DEFAULT 'FULL_CLOSE',
  retry_count           INTEGER NOT NULL DEFAULT 0,
  max_retries           INTEGER NOT NULL DEFAULT 3,
  next_retry_at         TIMESTAMPTZ,
  naked_since           TIMESTAMPTZ,
  last_naked_alert_at   TIMESTAMPTZ,
  cancel_requested_at   TIMESTAMPTZ,
  fallback_order_id     BIGINT REFERENCES orders(id) ON DELETE SET NULL,
  fallback_requested_at TIMESTAMPTZ,
  closed_at             TIMESTAMPTZ,
  last_error            VARCHAR(64),
  last_detail           TEXT,
  created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT ck_pp_direction CHECK (direction IN ('LONG', 'SHORT')),
  CONSTRAINT ck_pp_prices CHECK (stop_price IS NOT NULL OR take_profit_price IS NOT NULL),
  CONSTRAINT ck_pp_stop_positive CHECK (stop_price IS NULL OR stop_price > 0),
  CONSTRAINT ck_pp_tp_positive CHECK (take_profit_price IS NULL OR take_profit_price > 0),
  CONSTRAINT ck_pp_leverage CHECK (leverage BETWEEN 1 AND 10),
  CONSTRAINT ck_pp_status CHECK (status IN ('PENDING','ATTACHING','ATTACHED','TRIGGERED','RETRY_WAIT','RETRY_EXHAUSTED','FALLBACK_CLOSE','MANUAL_REVIEW','ALERT_ONLY','CLOSED','VOIDED')),
  CONSTRAINT ck_pp_fallback_mode CHECK (fallback_mode IN ('FULL_CLOSE', 'ALERT_ONLY')),
  CONSTRAINT ck_pp_retries CHECK (retry_count >= 0 AND max_retries >= 0),
  CONSTRAINT ck_pp_contracts CHECK (contracts IS NULL OR (contracts > 0 AND contracts = trunc(contracts)))
);
CREATE INDEX ix_pp_trade_task_status ON position_protections (trade_task_id, status);
CREATE INDEX ix_pp_status_retry ON position_protections (status, next_retry_at);
CREATE INDEX ix_pp_account_status ON position_protections (account_id, status);

CREATE TABLE protection_legs (
  id                BIGSERIAL PRIMARY KEY,
  protection_id     BIGINT NOT NULL REFERENCES position_protections(id) ON DELETE CASCADE,
  leg_type          VARCHAR(16) NOT NULL,
  attempt_no        INTEGER NOT NULL,
  client_order_id   VARCHAR(20) NOT NULL UNIQUE,
  order_id          BIGINT UNIQUE REFERENCES orders(id) ON DELETE SET NULL,
  venue_order_id    VARCHAR(64),
  trigger_price     NUMERIC(36,18) NOT NULL,
  contracts         NUMERIC(36,18) NOT NULL,
  base_quantity     NUMERIC(36,18) NOT NULL,
  side              VARCHAR(8) NOT NULL,
  pos_side          VARCHAR(8) NOT NULL,
  status            VARCHAR(16) NOT NULL,
  filled_contracts  NUMERIC(36,18) NOT NULL DEFAULT 0,
  avg_fill_px       NUMERIC(36,18),
  fee_total         NUMERIC(36,18) NOT NULL DEFAULT 0,
  fee_ccy           VARCHAR(16),
  realized_pnl      NUMERIC(36,18) NOT NULL DEFAULT 0,
  error_code        VARCHAR(64),
  last_error        TEXT,
  raw_last_response JSONB,
  submitted_at      TIMESTAMPTZ,
  opened_at         TIMESTAMPTZ,
  triggered_at      TIMESTAMPTZ,
  filled_at         TIMESTAMPTZ,
  cancelled_at      TIMESTAMPTZ,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT ck_pl_leg_type CHECK (leg_type IN ('STOP_LOSS', 'TAKE_PROFIT')),
  CONSTRAINT ck_pl_attempt CHECK (attempt_no >= 1),
  CONSTRAINT ck_pl_client_order_id CHECK (client_order_id ~ '^[A-Z0-9]{1,20}$'),
  CONSTRAINT ck_pl_side CHECK (side IN ('BUY', 'SELL')),
  CONSTRAINT ck_pl_pos_side CHECK (pos_side IN ('long', 'short')),
  CONSTRAINT ck_pl_contracts CHECK (contracts > 0 AND contracts = trunc(contracts)),
  CONSTRAINT ck_pl_status CHECK (status IN ('PENDING','SUBMITTING','OPEN','TRIGGERED','FILLED','CANCEL_PENDING','CANCELLED','REJECTED','UNKNOWN','CANCEL_UNKNOWN')),
  CONSTRAINT uq_pl_generation UNIQUE (protection_id, leg_type, attempt_no)
);
CREATE INDEX ix_pl_protection_status ON protection_legs (protection_id, status);
CREATE UNIQUE INDEX uq_pl_venue_order_id ON protection_legs (venue_order_id) WHERE venue_order_id IS NOT NULL;

CREATE TABLE protection_events (
  id             BIGSERIAL PRIMARY KEY,
  protection_id  BIGINT NOT NULL REFERENCES position_protections(id) ON DELETE CASCADE,
  leg_id         BIGINT REFERENCES protection_legs(id) ON DELETE SET NULL,
  event_type     VARCHAR(48) NOT NULL,
  detail         JSONB NOT NULL DEFAULT '{}'::jsonb,
  actor          VARCHAR(64) NOT NULL DEFAULT 'SYSTEM',
  reason         VARCHAR(500),
  created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX ix_pe_protection ON protection_events (protection_id, id);
CREATE INDEX ix_pe_type ON protection_events (protection_id, event_type, created_at);

CREATE TABLE protection_actions (
  id              BIGSERIAL PRIMARY KEY,
  public_id       UUID NOT NULL UNIQUE,
  protection_id   BIGINT NOT NULL REFERENCES position_protections(id) ON DELETE CASCADE,
  action          VARCHAR(24) NOT NULL,
  actor           VARCHAR(64) NOT NULL,
  reason          VARCHAR(500),
  idempotency_key VARCHAR(80),
  status          VARCHAR(16) NOT NULL,
  status_before   VARCHAR(24),
  status_after    VARCHAR(24),
  error_code      VARCHAR(64),
  result          JSONB,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  applied_at      TIMESTAMPTZ,
  CONSTRAINT ck_pa_action CHECK (action IN ('REARM', 'FALLBACK_CLOSE', 'ACCEPT_ALERT_ONLY', 'MARK_RESOLVED')),
  CONSTRAINT ck_pa_status CHECK (status IN ('PENDING', 'APPLIED', 'REJECTED', 'FAILED')),
  CONSTRAINT uq_pa_idempotency UNIQUE (protection_id, action, idempotency_key)
);
CREATE INDEX ix_pa_protection_status ON protection_actions (protection_id, status);

COMMENT ON TABLE position_protections IS '持仓保护（R28）：REAL 开仓同事务登记，Python 执行器挂止损/止盈触发单';
COMMENT ON TABLE protection_legs IS '保护腿（R28）：每代次一条，client_order_id 为交易所幂等/对账键';
COMMENT ON TABLE protection_events IS '保护审计事件（R28）：双方共用 event_type 词表';
COMMENT ON TABLE protection_actions IS '人工/系统保护处置动作（R28）：持久化幂等';
