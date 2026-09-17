# 数字货币增量行情采集

## 覆盖范围

采集器现在按一个实例处理一个 `venue + productType`。**2026-09 起产品侧决策：只保留币安永续 `BTCUSDT/ETHUSDT`，现货与 OKX 实例已停采**，当前部署 1 个实例：

| 实例 | 数据源 | 默认标的 | 状态 |
| --- | --- | --- | --- |
| `binance-swap` | Binance USD-M 永续 | `BTCUSDT,ETHUSDT` | ✅ 在采 |
| `binance-spot` | Binance 现货 | `BTCUSDT,ETHUSDT` | ⛔ 已停（2026-09 精简） |
| `okx-swap` | OKX 永续 | `BTC-USDT-SWAP,ETH-USDT-SWAP` | ⛔ 已停（2026-09 精简） |
| `okx-spot` | OKX 现货 | `BTC-USDT,ETH-USDT` | ⛔ 已停（2026-09 精简） |

历史遗留的 OKX / 现货数据清理见 [`crypto-instrument-trim.md`](crypto-instrument-trim.md)。后续如需恢复多实例，下表配置仍可用。

所有实例采集已收盘的 `5m` K 线。主服务按 venue 写入数据库，并逐级生成 `15m`、`1h`、`4h`、`1d`、`1w`、`1M`、`1y`。

## 可靠性

- 启动时先做 REST 全量补齐；之后每 5 分钟执行一次 REST 对账。
- 每次对账会从数据库最新 checkpoint 向前回看 72 小时，修复 WebSocket 断线期间的多根历史缺口，而不是只重试上一根。
- WebSocket 只接受确认收盘事件；Binance 由 close time 判断，OKX 由 `confirm=1` 判断。
- SQLite outbox 使用 WAL + `synchronous=FULL`，主服务不可用时数据保存在独立 Docker volume。
- 主服务使用 HMAC-SHA256 请求签名、时间窗口和 nonce 防重放，数据库使用唯一键幂等 upsert。
- checkpoint 响应包含最近 72 小时的 `missingBarsIn72h` 和 `lagSeconds`，便于日志和监控判断。

## 主服务配置

生成共享密钥：

```bash
openssl rand -hex 32
```

主服务和采集器设置相同的：

```dotenv
TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET=<generated-secret>
```

通用内部接口为：

- `POST /internal/v1/marketdata/crypto/checkpoints`
- `POST /internal/v1/marketdata/crypto/candles`

请求必须带 `X-TradePulse-Timestamp`、`X-TradePulse-Nonce`、`X-TradePulse-Signature`。签名原文为：

```text
timestamp + "\n" + nonce + "\n" + HTTP_METHOD + "\n" + request_path + "\n" + sha256(raw_body)
```

旧的 `/internal/v1/marketdata/binance-futures/*` 接口仍保留，便于已有采集器平滑升级。

## 东京节点部署

```bash
cd deploy/binance-futures-collector
cp .env.example .env
# 修改 TRADEPULSE_INGEST_BASE_URL 和共享密钥
docker compose up -d --build
docker compose ps
docker compose logs -f binance-swap
```

四个服务各自有独立 volume，普通升级或重启不得删除：

- `binance-swap-data`
- `binance-spot-data`
- `okx-swap-data`
- `okx-spot-data`

首次部署默认回补 732 天。若网络或交易所限流导致首次回补较慢，容器 healthcheck 有 30 分钟启动宽限期。日常增量由 `RECONCILE_LOOKBACK_HOURS=72` 控制；需要覆盖更长中断时可临时增大该值。

自定义标的：

```dotenv
BINANCE_SWAP_SYMBOLS=BTCUSDT,ETHUSDT,SOLUSDT
BINANCE_SPOT_SYMBOLS=BTCUSDT,ETHUSDT,SOLUSDT
OKX_SWAP_SYMBOLS=BTC-USDT-SWAP,ETH-USDT-SWAP,SOL-USDT-SWAP
OKX_SPOT_SYMBOLS=BTC-USDT,ETH-USDT,SOL-USDT
```

## 健康检查和故障处理

每个实例在 volume 中写入 `health.json`，Docker healthcheck 会检查：

- 最近一次 REST 对账是否在 `HEALTH_MAX_RECONCILE_AGE_SECONDS` 内成功；
- outbox `dead` 数是否为零；
- 以当前最新应收盘 K 线为终点，最近 72 小时是否存在缺失；
- 最新 K 线延迟是否超过 `HEALTH_MAX_RECONCILE_AGE_SECONDS`。

查看状态：

```bash
docker compose ps
docker inspect --format '{{json .State.Health}}' binance-swap
docker compose logs --tail=200 okx-spot
```

`outbox pending` 持续增长时先检查东京到主服务的网络、HMAC 密钥和主服务健康状态。`outbox dead` 大于零表示服务返回不可重试的 4xx，需要查看对应日志；不要直接删除 volume。

## 数据验收

```sql
SELECT instrument_id,
       interval,
       MAX(open_time) AS latest_open_time,
       NOW() - MAX(open_time) AS lag,
       COUNT(*) AS bars
FROM candles
WHERE instrument_id IN (
    'BINANCE:SWAP:BTC-USDT',
    'BINANCE:SPOT:BTCUSDT',
    'OKX:SWAP:BTC-USDT-SWAP',
    'OKX:SPOT:BTC-USDT'
)
GROUP BY instrument_id, interval
ORDER BY instrument_id, interval;
```

对账返回的 `missingBarsIn72h` 应为 0。5m 的 `lag` 通常应小于 10 分钟；更高周期必须等完整周期收盘后才会生成。重复重启采集器后，唯一键行数不得重复增长。
