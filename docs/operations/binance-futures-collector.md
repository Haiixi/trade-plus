# Binance Futures 增量行情采集

## 数据口径

- Binance USD-M 永续合约公开行情，无需交易所 API Key。
- API 符号：`BTCUSDT`、`ETHUSDT`。
- 数据库标的：`BINANCE:SWAP:BTC-USDT`、`BINANCE:SWAP:ETH-USDT`，续接现有历史数据。
- 基础周期：`5m`；主服务逐级计算并落库 `15m`、`1h`、`4h`、`1d`、`1w`、`1M`、`1y`。
- 只写完整收盘 K 线。REST 每 5 分钟负责启动、重连和定时补漏；WebSocket 负责实时收盘事件。
- 周线以 UTC 周一 00:00 开始，日/月/年线均按 UTC 自然周期划分；源 K 线不完整时不会生成错误的聚合 K 线。

## 链路

```text
fapi.binance.com / fstream.binance.com
                    |
                    v
             Tokyo collector
             SQLite outbox
                    |
             HMAC signed HTTP
                    |
                    v
  /internal/v1/marketdata/binance-futures/*
                    |
                    v
          PostgreSQL candles + pg_notify
```

东京节点不持有 PostgreSQL 凭据。推荐两台服务器间使用 WireGuard，主服务的内部接口仅允许 WireGuard 地址或东京出口 IP 访问。

## 主服务配置

生成至少 32 字节的共享密钥：

```bash
openssl rand -hex 32
```

将同一个值分别配置到主服务和东京采集器：

```bash
export TRADEPULSE_BINANCE_FUTURES_INGEST_SECRET='<generated-secret>'
```

重启 Java 服务后，内部接口为：

- `GET /internal/v1/marketdata/binance-futures/checkpoints`
- `POST /internal/v1/marketdata/binance-futures/candles`

每个请求都必须包含以下请求头：

- `X-TradePulse-Timestamp`：Unix 秒。
- `X-TradePulse-Nonce`：每次请求唯一，五分钟内不可重放。
- `X-TradePulse-Signature`：小写十六进制 HMAC-SHA256。

签名原文为：

```text
timestamp + "\n" + nonce + "\n" + HTTP_METHOD + "\n" + request_path + "\n" + sha256(raw_body)
```

未配置密钥时接口保持关闭并返回 `401`。

仓库提供了主服务 systemd unit。安装或更新 JAR 后可以这样启用：

```bash
sudo install -d -m 700 /etc/tradepulse
sudo install -m 600 /path/to/tradepulse.env /etc/tradepulse/tradepulse.env
sudo install -m 644 deploy/tradepulse-bootstrap.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tradepulse-bootstrap.service
```

主服务状态和日志：

```bash
systemctl status tradepulse-bootstrap.service
journalctl -u tradepulse-bootstrap.service -f
```

## 东京节点部署

```bash
cd deploy/binance-futures-collector
cp .env.example .env
```

编辑 `.env`，至少设置：

```dotenv
TRADEPULSE_INGEST_BASE_URL=http://<main-wireguard-ip>:8080
TRADEPULSE_BINANCE_FUTURES_INGEST_SECRET=<same-generated-secret>
```

首次部署默认回补 732 天 `5m` 数据，以形成至少一个完整年线。升级已有 `.env` 时，
需将 `BINANCE_FUTURES_INTERVAL` 改为 `5m`，并将 `BOOTSTRAP_LOOKBACK_HOURS=168`
改为 `17568`；后续按数据库 `5m` 检查点增量补漏。

启动：

```bash
docker compose up -d --build
docker compose logs -f collector
```

正常日志应周期性出现：

```text
REST reconciled symbol=BTCUSDT ...
REST reconciled symbol=ETHUSDT ...
Binance WebSocket connected streams=btcusdt@kline_5m/ethusdt@kline_5m
ingest acknowledged received=... changed=... unchanged=...
outbox status pending=0 dead=0
```

采集器停止或主服务不可用时，未确认 K 线保存在 Docker volume 的 SQLite outbox 中。容器恢复后自动重试；不要在普通重启或升级时删除 `collector-data` volume。

## 验收

在主数据库执行：

```sql
SELECT instrument_id,
       interval,
       MAX(open_time) AS latest_open_time,
       NOW() - MAX(open_time) AS lag,
       COUNT(*) AS bars
FROM candles
WHERE instrument_id IN (
    'BINANCE:SWAP:BTC-USDT',
    'BINANCE:SWAP:ETH-USDT'
)
GROUP BY instrument_id, interval
ORDER BY instrument_id;
```

`5m` 的 `lag` 应小于约 10 分钟；其他周期在对应周期完整收盘后生成。重复重启采集器后，唯一键 `(instrument_id, venue, interval, open_time)` 应保证行数不会重复增长。

## 故障检查

1. `401 Invalid ingest credentials`：两端密钥不一致、时钟偏差超过五分钟，或请求 nonce 被重放。先确认两端 NTP。
2. `outbox pending` 持续增长：检查东京到主服务的网络、主服务健康状态和内部接口防火墙。
3. `outbox dead` 大于零：主服务返回了不可重试的 4xx，检查 collector 日志中的响应内容；不要直接删除 volume。
4. Binance WebSocket 重连：采集器会指数退避，并在下一次 REST reconciliation 自动补洞。
