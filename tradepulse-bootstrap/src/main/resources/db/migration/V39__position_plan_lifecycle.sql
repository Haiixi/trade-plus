-- 计划生命周期（批次 B）：审批人 / 审批时间 / TTL 过期 / 订单被拒回退记录

ALTER TABLE position_plans
    ADD COLUMN approved_by    BIGINT REFERENCES users(id) ON DELETE SET NULL,
    ADD COLUMN approved_at    TIMESTAMPTZ,
    ADD COLUMN execution_note VARCHAR(500);

COMMENT ON COLUMN position_plans.approved_by IS '审批人用户 id（AUTO 升级审批时为触发用户）';
COMMENT ON COLUMN position_plans.approved_at IS '审批时间；审批后 expires_at 由此 + plan-ttl-hours 得出';
COMMENT ON COLUMN position_plans.execution_note IS '执行备注：订单被拒 / 取消后回退为待执行时的原因记录';
