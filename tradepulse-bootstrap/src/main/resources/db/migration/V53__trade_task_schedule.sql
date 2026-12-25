-- 交易定时开启与有效期（T13）：到点自动开启（仅模拟账户）；到期自动关闭。
-- 定时开启只尝试一次，auto_start_attempted_at 防止重复执行；用户修改时间时由应用层清空。
ALTER TABLE trade_tasks
    ADD COLUMN IF NOT EXISTS scheduled_start_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS auto_start_attempted_at TIMESTAMPTZ;

COMMENT ON COLUMN trade_tasks.scheduled_start_at IS '计划自动开启时间（仅模拟账户会执行；实盘需手动开启）';
COMMENT ON COLUMN trade_tasks.expires_at IS '有效期结束时间，到点自动关闭交易';
COMMENT ON COLUMN trade_tasks.auto_start_attempted_at IS '定时开启尝试时间，防止同一计划重复自动开启';

CREATE INDEX IF NOT EXISTS idx_trade_tasks_schedule_start
    ON trade_tasks (scheduled_start_at)
    WHERE enabled = false AND archived = false;

CREATE INDEX IF NOT EXISTS idx_trade_tasks_expires
    ON trade_tasks (expires_at)
    WHERE enabled = true AND archived = false;
