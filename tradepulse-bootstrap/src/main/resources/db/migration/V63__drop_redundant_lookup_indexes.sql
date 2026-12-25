-- 删除与唯一约束同列同序的冗余查询索引：B-tree 反向扫描即可覆盖倒序查询
DROP INDEX IF EXISTS idx_candles_lookup;
DROP INDEX IF EXISTS idx_indicator_lookup;
