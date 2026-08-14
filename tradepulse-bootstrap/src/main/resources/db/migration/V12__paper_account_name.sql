ALTER TABLE accounts
  ADD COLUMN IF NOT EXISTS name VARCHAR(64) NOT NULL DEFAULT '';

COMMENT ON COLUMN accounts.name IS '用户可见账户名；空串则前端回退 assetClass+现金';
