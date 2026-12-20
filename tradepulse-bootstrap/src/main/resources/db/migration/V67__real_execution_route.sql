-- 第 20 轮（AC-5）：交易的真实执行意图与 Deepcoin 执行连接路由。
-- NULL = 升级前的存量交易，一律影子；只有显式选择 REAL 且服务端校验通过才写 'REAL'。
ALTER TABLE trade_tasks
    ADD COLUMN execution_channel       VARCHAR(16),
    ADD COLUMN execution_connection_id BIGINT REFERENCES exchange_connections (id);

ALTER TABLE trade_tasks
    ADD CONSTRAINT ck_trade_tasks_execution_channel
        CHECK (execution_channel IS NULL OR execution_channel IN ('SHADOW', 'REAL')),
    ADD CONSTRAINT ck_trade_tasks_real_requires_connection
        CHECK (execution_channel <> 'REAL' OR execution_connection_id IS NOT NULL),
    ADD CONSTRAINT ck_trade_tasks_connection_only_for_real
        CHECK (execution_connection_id IS NULL OR execution_channel = 'REAL');

CREATE INDEX ix_trade_tasks_execution_connection
    ON trade_tasks (execution_connection_id) WHERE execution_connection_id IS NOT NULL;

COMMENT ON COLUMN trade_tasks.execution_channel IS '真实执行意图：NULL|SHADOW 影子（不发真实订单）|REAL 真实执行（需 execution_connection_id，且受部署级总开关约束）';
COMMENT ON COLUMN trade_tasks.execution_connection_id IS 'REAL 交易的执行连接 exchange_connections.id（须属主、同账户、DEEPCOIN、MAINNET、ACTIVE）';

ALTER TABLE exchange_connections ADD COLUMN status_reason VARCHAR(64);
COMMENT ON COLUMN exchange_connections.status_reason IS '最近一次校验结果码（INVALID_API_KEY/INVALID_SECRET/INVALID_PASSPHRASE/KEY_ENV_MISMATCH/PERMISSION_DENIED/API_FROZEN/TIMESTAMP_REJECTED/IP_NOT_ALLOWED/NETWORK_UNREACHABLE 等）';
