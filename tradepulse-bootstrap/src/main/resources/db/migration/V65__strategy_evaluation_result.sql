-- 第 16 轮（F-15）：按策略评估事实补充最近一次评估结果。
-- 既有行默认 UNKNOWN（结果未知），诊断按「尚未评估」过渡期口径处理，最长一个周期后由 runner 自然更新。
ALTER TABLE strategy_evaluations
    ADD COLUMN last_result VARCHAR(16) NOT NULL DEFAULT 'UNKNOWN';

ALTER TABLE strategy_evaluations
    ADD CONSTRAINT strategy_evaluations_last_result_check
    CHECK (last_result IN ('UNKNOWN', 'SUCCESS', 'ERROR'));

COMMENT ON COLUMN strategy_evaluations.last_result IS '该策略最近一次评估结果：SUCCESS（评估成功）/ ERROR（评估报错）/ UNKNOWN（升级前既有行，结果未知）；与 last_bar_open_time 对应同一根 K 线';
