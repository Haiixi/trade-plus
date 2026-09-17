# 加密标的精简（只留币安永续 BTC/ETH）

2026-09 产品决策：行情以**币安**为准，仅保留 **USDT 本位永续 `BTC-USDT` / `ETH-USDT`**。OKX（含 DEMO）与现货的全部标的、K 线、指标缓存删除；采集实例从 4 个缩减为 1 个（`binance-swap`）。

> **顺序强约束（2026-09-17 实测验证）**：必须**先停东京多余采集实例再跑脚本**。采集器每 5 分钟对账会把 OKX/现货的 instruments 与近期 K 线自动重建——先跑脚本等于白跑。
>
> **symbol 格式坑**：币安 SWAP 的 `symbol` 是连字符格式 `BTC-USDT`/`ETH-USDT`（instrument_id `BINANCE:SWAP:BTC-USDT`），现货才是 `BTCUSDT`。脚本保留清单按 symbol 匹配，写错会把要保留的 SWAP 一起删掉（2026-09-17 首跑踩过，靠 pre-trim 备份恢复）。

## 步骤

### 1. 停多余采集实例（东京节点）

```bash
cd deploy/binance-futures-collector
docker compose stop binance-spot okx-swap okx-spot
# 确认稳定后再 down（volume 可保留作回滚）
```

### 2. 下线被引用订阅（预检会提示）

脚本对被 `signals` / `orders` / `positions` / `backtest_jobs` / `strategy_subscriptions` 引用的标的**跳过删除**。先在模拟盘暂停/删除挂在这些标的上的订阅与回测，否则对应标的保留并在收尾清单里列出。

### 3. 执行清理脚本

```bash
psql <主库DSN> -f tradepulse-bootstrap/scripts/trim_crypto_non_binance_swap.sql
```

单事务、幂等；`watchlist_items` 随标的一并清理，`instrument_categories` / `candles` / `indicator_series` 级联删除。收尾会打印剩余标的与被跳过清单（应为空）。

### 4. 重建指标缓存

```bash
curl -X POST http://localhost:8080/api/v1/marketdata/indicators/recompute \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer <token>" \
  -d '{"assetClass":"CRYPTO","intervals":["5m","15m","1h","4h","1d","1w","1M"]}'
```

### 5. 币安补拉对账

`binance-swap` 实例每 5 分钟 REST 对账 + 72h 回看，无需手工干预；如担心缺口可临时调大 `RECONCILE_LOOKBACK_HOURS` 后重启一次。

## 回滚

- 标的级删除不可逆；恢复方式是重开对应采集实例（数据从交易所重新回补 732 天）或从备份恢复。
- 采集实例恢复：`docker compose start binance-spot okx-swap okx-spot`（volume 未删时增量续传）。

## 关联

- 采集实例现状：[`binance-futures-collector.md`](binance-futures-collector.md)
- 退市 A 股打标（打标过滤、可逆）：[`tradepulse-bootstrap/scripts/mark_delisted_cn_instruments.sql`](../../tradepulse-bootstrap/scripts/mark_delisted_cn_instruments.sql)
