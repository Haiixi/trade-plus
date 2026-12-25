-- 第 23 轮（F-37）：区分本地准备提交与已开始外部 POST，并新增人工处置状态 MANUAL_REVIEW。
-- 不改历史迁移；仅扩展状态约束、新增提交阶段时间列并回填旧已提交标记。

ALTER TABLE order_submit_intents DROP CONSTRAINT ck_osi_state;

ALTER TABLE order_submit_intents ADD CONSTRAINT ck_osi_state CHECK (state IN (
    'PENDING', 'SENDING', 'UNKNOWN', 'OPEN', 'PARTIAL', 'FILLED', 'CANCELED',
    'REJECTED', 'CANCEL_PENDING', 'CANCEL_SENDING', 'BOOKING_HELD', 'MANUAL_REVIEW'));

ALTER TABLE order_submit_intents
    ADD COLUMN submit_prepared_at TIMESTAMPTZ,
    ADD COLUMN submit_started_at TIMESTAMPTZ;

COMMENT ON COLUMN order_submit_intents.submit_prepared_at IS '本地准备提交时间（UTC）：订单/意图已完成发送前准备，尚未证明已开始外部 POST';
COMMENT ON COLUMN order_submit_intents.submit_started_at IS '开始外部 POST 的持久标记时间（UTC）：非空表示交易所可能已受理；与 submit_prepared_at 区分本地准备与外部提交';

-- 兼容回填（旧代码未持久化外部提交标记）：旧 UNKNOWN 以及非 NEW 订单的旧 SENDING 视为已开始外部提交；
-- 旧 SENDING 且订单仍为 NEW（可证明未发送的 F-32 路径）保留提交标记为空。
UPDATE order_submit_intents i
SET submit_prepared_at = COALESCE(i.submit_prepared_at, i.last_submitted_at, i.updated_at),
    submit_started_at = COALESCE(i.submit_started_at, i.last_submitted_at, i.updated_at)
FROM orders o
WHERE o.id = i.order_id
  AND (i.state = 'UNKNOWN' OR (i.state = 'SENDING' AND o.status <> 'NEW'));
