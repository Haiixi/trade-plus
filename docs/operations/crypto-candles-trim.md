# 加密货币 K 线清理与一年窗口化（2026-08-31 执行）

## 背景

早期用 `runtime/python/scripts/import_binance_swap_data.py` 从币安 CSV ZIP 归档导入过一批 1h 历史数据（`source='BINANCE_CSV'`，930 个 SWAP 交易对，约 1465 万行，截止 2026-08-05）。后增量采集器上线后，自采数据（5m 起步 + 自动聚合）已完整覆盖需求，旧 CSV 数据废弃。

2026-08-31 执行清理后库内状态：

- 只保留自采数据：BINANCE/OKX × 现货/合约 × BTC/ETH 共 8 个标的
- 5m 为原始数据（币安 fapi / OKX 官方 REST+WS），15m/1h/4h/1d/1w/1M/1y 全部由 `AGGREGATED_5M` 链式聚合生成
- 时间窗口统一为近一年（cutoff = 执行日 - 365 天）
- 925 个孤儿 instrument 记录连同分类成员关系一并删除（删除前确认 signals/orders/positions/watchlist/backtest/订阅零引用）

## 清理脚本

位置：`tradepulse-bootstrap/scripts/trim_crypto_candles.sql`

```bash
psql <dsn> -v cutoff_days=365 -f tradepulse-bootstrap/scripts/trim_crypto_candles.sql
```

脚本做的事（单事务，失败整体回滚）：

1. 删除 `source='BINANCE_CSV'` 的全部 K 线
2. 裁剪 BINANCE/OKX 窗口外（`open_time < now() - cutoff_days`）的所有 K 线
3. 清空加密标的的 `indicator_series` 缓存
4. 删除无 K 线且业务表（signals/orders/positions/watchlist_items/backtest_jobs/strategy_subscriptions）零引用的 instruments，连带 `instrument_categories`

清理后需触发指标重算：

```bash
curl -X POST <base>/api/v1/marketdata/indicators/recompute \
  -H "Authorization: Bearer <token>" -H 'Content-Type: application/json' \
  -d '{"assetClass":"CRYPTO"}'
```

注意：

- 脚本只动 `venue IN ('BINANCE','OKX')`，A 股（venue='CN'）零影响
- 重复执行幂等；`cutoff_days` 调大可扩窗口，但**只能找回窗口内仍有 5m 数据的部分**——裁剪会物理删除，扩窗口后如需更早历史要靠采集器重新 bootstrap

## 扩展币种（LTC、SOL 等）

采集器完全由环境变量驱动，加币种**无需改代码**。在采集器所在节点（东京节点，四个实例：BINANCE/OKX × SPOT/SWAP）修改对应实例的环境变量并重启：

```bash
CRYPTO_MARKETDATA_SYMBOLS=BTCUSDT,ETHUSDT,LTCUSDT,SOLUSDT
```

新 symbol 首次启动时库内无 5m checkpoint，采集器自动按 `BOOTSTRAP_LOOKBACK_HOURS`（默认 17568 小时 ≈ 2 年）全量回拉，之后由 reconcile/WS 增量维护；15m 以上级别由 ingest 侧 `BinanceFuturesCandleRollupService` 在 5m 写入时自动聚合，无需干预。回拉完成后如需收窄窗口，重跑 trim 脚本即可。

相关配置项（详见 `runtime/python/tradepulse_runtime/marketdata_collector/config.py`）：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `CRYPTO_MARKETDATA_VENUE` | BINANCE | BINANCE / OKX |
| `CRYPTO_MARKETDATA_PRODUCT_TYPE` | SWAP | SPOT / SWAP |
| `CRYPTO_MARKETDATA_SYMBOLS` | BTCUSDT,ETHUSDT | 逗号分隔 |
| `BOOTSTRAP_LOOKBACK_HOURS` | 17568（2 年） | 首次全量回拉深度 |
| `RECONCILE_LOOKBACK_HOURS` | 72 | 对账回看窗口 |
