ALTER TABLE strategies
  ADD COLUMN IF NOT EXISTS execution_json JSONB NOT NULL DEFAULT '{"mode":"OFF"}';

COMMENT ON COLUMN strategies.execution_json IS
  '{"mode":"OFF|PAPER","accountPublicId":"<uuid>","qty":"<decimal>"}；engine 信号下单；P4 再扩 LIVE';
