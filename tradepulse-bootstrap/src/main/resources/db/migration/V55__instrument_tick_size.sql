-- B14：标的 tickSize 元数据（策略区域缓冲 2×tickSize 使用；由行情/标的同步后续回填）
ALTER TABLE instruments ADD COLUMN tick_size NUMERIC(28, 10);
COMMENT ON COLUMN instruments.tick_size IS '最小价格变动单位；为空时区域缓冲忽略 tickSize 项';
