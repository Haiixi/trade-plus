-- V37: 平台内置策略 / 平台指标 / 平台图表产物（user_id 可空 + is_platform + builtin_key）
-- 平台行 user_id = NULL、is_platform = TRUE，builtin_key 唯一（部分唯一索引只约束非空键）。

-- strategies：平台趋势策略（超级趋势特殊形态）
ALTER TABLE strategies ALTER COLUMN user_id DROP NOT NULL;
ALTER TABLE strategies ADD COLUMN is_platform BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE strategies ADD COLUMN builtin_key VARCHAR(64);
CREATE UNIQUE INDEX uq_strategies_builtin_key ON strategies (builtin_key) WHERE builtin_key IS NOT NULL;
CREATE INDEX idx_strategies_platform ON strategies (is_platform) WHERE is_platform = TRUE;

-- custom_indicators：平台指标库（SMC）
ALTER TABLE custom_indicators ALTER COLUMN user_id DROP NOT NULL;
ALTER TABLE custom_indicators ADD COLUMN is_platform BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE custom_indicators ADD COLUMN builtin_key VARCHAR(64);
ALTER TABLE custom_indicators ADD COLUMN schema_version INT NOT NULL DEFAULT 1;
ALTER TABLE custom_indicators ADD COLUMN chart_meta JSONB;
CREATE UNIQUE INDEX uq_custom_indicators_builtin_key ON custom_indicators (builtin_key) WHERE builtin_key IS NOT NULL;

-- chart_artifacts：平台图表产物（SMC 指标 + 超级趋势策略脚本）
ALTER TABLE chart_artifacts ALTER COLUMN user_id DROP NOT NULL;
ALTER TABLE chart_artifacts ADD COLUMN is_platform BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE chart_artifacts ADD COLUMN builtin_key VARCHAR(64);
CREATE UNIQUE INDEX uq_chart_artifacts_builtin_key ON chart_artifacts (builtin_key) WHERE builtin_key IS NOT NULL;

COMMENT ON COLUMN strategies.is_platform IS 'TRUE = 平台内置策略（只读，user_id 为空）';
COMMENT ON COLUMN strategies.builtin_key IS '平台内置策略稳定键（SUPERTREND_SPECIAL_PATTERNS），非空时唯一';
COMMENT ON COLUMN custom_indicators.is_platform IS 'TRUE = 平台内置指标（只读，user_id 为空）';
COMMENT ON COLUMN custom_indicators.builtin_key IS '平台内置指标稳定键（SMC），非空时唯一';
COMMENT ON COLUMN custom_indicators.schema_version IS '指标目录 schema 版本（平台指标 = 2）';
COMMENT ON COLUMN custom_indicators.chart_meta IS '图表校验器输出的完整 META（与 chart_artifacts.meta 同源）';
COMMENT ON COLUMN chart_artifacts.is_platform IS 'TRUE = 平台内置图表产物（所有用户可挂载，只读）';
COMMENT ON COLUMN chart_artifacts.builtin_key IS '平台内置产物稳定键（SMC / SUPERTREND_SPECIAL_PATTERNS），非空时唯一';
