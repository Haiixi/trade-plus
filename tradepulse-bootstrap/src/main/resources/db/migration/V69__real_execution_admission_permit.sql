-- 第 21 轮（F-22/F-26）：真实执行短期授权（permit）与准入快照字段。只新增列，不改历史数据。
ALTER TABLE order_submit_intents
    ADD COLUMN admission_token VARCHAR(64),
    ADD COLUMN admission_issued_at TIMESTAMPTZ,
    ADD COLUMN admission_expires_at TIMESTAMPTZ,
    ADD COLUMN admission_consumed_at TIMESTAMPTZ,
    ADD COLUMN admission_revoked_at TIMESTAMPTZ,
    ADD COLUMN admission_revoked_reason VARCHAR(64),
    ADD COLUMN admission_snapshot JSONB;

COMMENT ON COLUMN order_submit_intents.admission_token IS '最近一次准入签发的 32 位大写 hex 短期授权令牌；发单前 Python 原子复核，消费/撤销后失效';
COMMENT ON COLUMN order_submit_intents.admission_issued_at IS '短期授权签发时间（UTC）';
COMMENT ON COLUMN order_submit_intents.admission_expires_at IS '短期授权过期时间（UTC，签发后 30 秒）';
COMMENT ON COLUMN order_submit_intents.admission_consumed_at IS '短期授权消费时间；非空表示已被发送路径原子消费';
COMMENT ON COLUMN order_submit_intents.admission_revoked_at IS '短期授权撤销时间（如交易停用）';
COMMENT ON COLUMN order_submit_intents.admission_revoked_reason IS '短期授权撤销原因码（如 TASK_DISABLED）';
COMMENT ON COLUMN order_submit_intents.admission_snapshot IS '签发短期授权时的完整 gate 快照 JSON（Python 发单前原子复核）';
