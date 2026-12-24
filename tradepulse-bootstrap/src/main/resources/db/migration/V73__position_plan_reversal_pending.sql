-- 第 35 轮（R35-2 / F-99）：反向信号只平不开的等待人工确认草稿使用结构化标记，不靠 execution_note 文案匹配。
-- 每日开仓计划上限（B23）只统计自动开仓计划：reversal_pending_confirmation = TRUE 的反向草稿不计入。
-- 仅追加 V73，不修改 V72 及更早迁移；存量计划默认 FALSE。
ALTER TABLE position_plans
    ADD COLUMN reversal_pending_confirmation BOOLEAN NOT NULL DEFAULT FALSE;

CREATE INDEX ix_position_plans_subscription_created_open
    ON position_plans (subscription_id, created_at)
    WHERE reversal_pending_confirmation = FALSE;

COMMENT ON COLUMN position_plans.reversal_pending_confirmation IS '反向信号已平旧仓、等待人工确认开新仓的草稿（R35-2）；TRUE 不计入每日开仓计划上限';
