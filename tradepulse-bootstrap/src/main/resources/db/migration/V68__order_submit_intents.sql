-- 第 20 轮（AC-6）：真实执行订单的耐久提交意图（一个 orders 行至多一条），以及交易所成交去重列。
-- 客户单号在发外部请求之前落库；SENDING/UNKNOWN 状态永不自动重发。
CREATE TABLE order_submit_intents (
    id                   BIGSERIAL PRIMARY KEY,
    order_id             BIGINT        NOT NULL UNIQUE REFERENCES orders (id),
    client_order_id      VARCHAR(20)   NOT NULL UNIQUE,
    account_id           BIGINT        NOT NULL REFERENCES accounts (id),
    trade_task_id        BIGINT        REFERENCES trade_tasks (id) ON DELETE SET NULL,
    allocation_id        BIGINT,
    connection_id        BIGINT        NOT NULL REFERENCES exchange_connections (id),
    venue                VARCHAR(16)   NOT NULL,
    inst_id              VARCHAR(32)   NOT NULL,
    market_instrument_id VARCHAR(64)   NOT NULL,
    direction            VARCHAR(8)    NOT NULL,
    position_effect      VARCHAR(8)    NOT NULL,
    order_type           VARCHAR(16)   NOT NULL,
    leverage             INTEGER       NOT NULL,
    contracts            NUMERIC(36, 18) NOT NULL,
    contract_value       NUMERIC(36, 18) NOT NULL,
    planned_base_qty     NUMERIC(36, 18) NOT NULL,
    limit_price          NUMERIC(36, 18),
    ref_price            NUMERIC(36, 18),
    est_margin           NUMERIC(36, 18),
    spec_json            JSONB         NOT NULL,
    state                VARCHAR(24)   NOT NULL,
    venue_order_id       VARCHAR(64),
    filled_contracts     NUMERIC(36, 18) NOT NULL DEFAULT 0,
    avg_fill_px          NUMERIC(36, 18),
    fee_total            NUMERIC(36, 18) NOT NULL DEFAULT 0,
    fee_ccy              VARCHAR(16),
    realized_pnl         NUMERIC(36, 18) NOT NULL DEFAULT 0,
    send_attempts        INTEGER       NOT NULL DEFAULT 0,
    last_submitted_at    TIMESTAMPTZ,
    cancel_requested_at  TIMESTAMPTZ,
    cancel_sent_at       TIMESTAMPTZ,
    last_reason          VARCHAR(64),
    last_detail          TEXT,
    raw_last_response    JSONB,
    created_at           TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at           TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_osi_client_order_id CHECK (client_order_id ~ '^[A-Z0-9]{1,20}$'),
    CONSTRAINT ck_osi_state CHECK (state IN (
        'PENDING', 'SENDING', 'UNKNOWN', 'OPEN', 'PARTIAL', 'FILLED', 'CANCELED',
        'REJECTED', 'CANCEL_PENDING', 'CANCEL_SENDING', 'BOOKING_HELD')),
    CONSTRAINT ck_osi_contracts CHECK (contracts > 0 AND contracts = trunc(contracts)),
    CONSTRAINT ck_osi_leverage CHECK (leverage BETWEEN 1 AND 10)
);

CREATE UNIQUE INDEX uq_osi_venue_order_id
    ON order_submit_intents (venue, venue_order_id) WHERE venue_order_id IS NOT NULL;
CREATE INDEX ix_osi_account_inst_state
    ON order_submit_intents (account_id, inst_id, state);
CREATE INDEX ix_osi_connection_state
    ON order_submit_intents (connection_id, state);
CREATE INDEX ix_osi_trade_task
    ON order_submit_intents (trade_task_id) WHERE trade_task_id IS NOT NULL;

COMMENT ON TABLE order_submit_intents IS '真实执行提交意图：状态机 PENDING→SENDING→{OPEN|PARTIAL→FILLED|CANCELED, UNKNOWN, REJECTED}；CANCEL_PENDING→CANCEL_SENDING→CANCELED；SENDING/UNKNOWN 永不自动重发';
COMMENT ON COLUMN order_submit_intents.client_order_id IS '交易所客户单号：TP + base36(毫秒时间戳,补零 9 位) + base36(orders.id,补零 9 位)，共 20 位大写字母数字；外部请求前落库';
COMMENT ON COLUMN order_submit_intents.spec_json IS '建单时的合约规格快照 {ctVal,ctValCcy,lotSz,minSz,tickSz,maxMktSz,maxLmtSz,lever,state,quoteCcy,ctType}';
COMMENT ON COLUMN order_submit_intents.ref_price IS '建单准入时使用的参考价：行情标的最新收盘价（不用计划入场价）';
COMMENT ON COLUMN order_submit_intents.est_margin IS '建单时估算的初始保证金：contracts×ctVal×ref_price/leverage';

ALTER TABLE fills
    ADD COLUMN venue          VARCHAR(16),
    ADD COLUMN venue_trade_id VARCHAR(64),
    ADD COLUMN fee_ccy        VARCHAR(16),
    ADD COLUMN contracts      NUMERIC(36, 18),
    ADD COLUMN realized_pnl   NUMERIC(36, 18);

CREATE UNIQUE INDEX uq_fills_venue_trade_id
    ON fills (venue, venue_trade_id) WHERE venue_trade_id IS NOT NULL;

COMMENT ON COLUMN fills.venue_trade_id IS '交易所成交编号（Deepcoin tradeId）；与 venue 组成部分唯一索引，重复轮询/推送不重复入账';
