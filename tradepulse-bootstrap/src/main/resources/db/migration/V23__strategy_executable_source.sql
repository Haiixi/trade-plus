-- P2 strategy dialects: store transpiled Python separately from user source.
ALTER TABLE strategy_versions
    ADD COLUMN executable_source TEXT;

COMMENT ON COLUMN strategy_versions.executable_source IS
    '执行用 Python（COALESCE 于 runner）；PYTHON 通常等于 source_text；PINE_*/AISCRIPT 为转译结果';

COMMENT ON COLUMN strategy_versions.dialect IS
    'PYTHON | PINE_LIKE | PINE_SCRIPT | AISCRIPT';
