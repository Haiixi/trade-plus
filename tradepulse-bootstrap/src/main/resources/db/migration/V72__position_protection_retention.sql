-- 第 29 轮（F-61/C7）：保护与审计记录留存策略——禁止保护/腿/事件/动作随业务父行级联硬删。
-- 仅收紧以下五个外键为 ON DELETE RESTRICT；保留 allocation_id / protection_events.leg_id 的
-- ON DELETE SET NULL。
-- 注意：既有 fallback_order_id（V71:35）与 protection_legs.order_id（V71:62）保持
-- ON DELETE SET NULL——订单行被删除时引用会被置空，但事件 detail 中仍保留 orderPublicId
-- （审计并非静默丢失）。取舍：存在保护记录的账户删除已被 409 PROTECTION_HISTORY_PRESENT 拒绝，
-- 订单行也无其它删除路径，该置空路径仅为防御性保留。
-- 不修改 V71。

ALTER TABLE position_protections
  DROP CONSTRAINT position_protections_trade_task_id_fkey,
  DROP CONSTRAINT position_protections_entry_order_id_fkey;

ALTER TABLE position_protections
  ADD CONSTRAINT fk_pp_trade_task_restrict
    FOREIGN KEY (trade_task_id) REFERENCES trade_tasks (id) ON DELETE RESTRICT,
  ADD CONSTRAINT fk_pp_entry_order_restrict
    FOREIGN KEY (entry_order_id) REFERENCES orders (id) ON DELETE RESTRICT;

ALTER TABLE protection_legs
  DROP CONSTRAINT protection_legs_protection_id_fkey;

ALTER TABLE protection_legs
  ADD CONSTRAINT fk_pl_protection_restrict
    FOREIGN KEY (protection_id) REFERENCES position_protections (id) ON DELETE RESTRICT;

ALTER TABLE protection_events
  DROP CONSTRAINT protection_events_protection_id_fkey;

ALTER TABLE protection_events
  ADD CONSTRAINT fk_pe_protection_restrict
    FOREIGN KEY (protection_id) REFERENCES position_protections (id) ON DELETE RESTRICT;

ALTER TABLE protection_actions
  DROP CONSTRAINT protection_actions_protection_id_fkey;

ALTER TABLE protection_actions
  ADD CONSTRAINT fk_pa_protection_restrict
    FOREIGN KEY (protection_id) REFERENCES position_protections (id) ON DELETE RESTRICT;

COMMENT ON TABLE position_protections IS '持仓保护（R28，R29 审计留存 RESTRICT）：REAL 开仓同事务登记，Python 执行器挂止损/止盈触发单';
COMMENT ON TABLE protection_legs IS '保护腿（R28，R29 审计留存 RESTRICT）：每代次一条，client_order_id 为交易所幂等/对账键';
COMMENT ON TABLE protection_events IS '保护审计事件（R28，R29 append-only 留存）：双方共用 event_type 词表';
COMMENT ON TABLE protection_actions IS '人工/系统保护处置动作（R28，R29 审计留存 RESTRICT）：持久化幂等';
