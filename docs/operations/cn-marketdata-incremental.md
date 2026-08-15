# A股日线增量导入

## 数据口径

- 供应商文件：每只股票一个 GB18030 CSV，文件名为 `sh600000.csv`、`sz000001.csv`、`bj920000.csv`。
- 标的 ID：`CN:SPOT:600000.SH`、`CN:SPOT:000001.SZ`、`CN:SPOT:920000.BJ`。
- K 线周期固定为 `1d`，`open_time` 使用交易日 `00:00:00Z`。
- Sina 自动采集写入 `SINA_DAILY`，供应商文件手工导入默认写入 `CN_VENDOR_CSV`；采集时间来自目录中的 `timestamp.txt`。
- 同一标的、交易日通过 candles 唯一键幂等写入；只有 OHLCV 变化才修正已有数据。

## 手工验收和导入

先校验供应商目录，不写数据库：

```bash
runtime/python/.venv/bin/python runtime/python/scripts/import_cn_stock_data.py \
  /path/to/cn-marketdata --dry-run --from-date 2026-08-01
```

确认统计后执行增量导入：

```bash
export TRADEPULSE_DATABASE_URL='postgresql://user:password@127.0.0.1:5432/tradepulse'
runtime/python/.venv/bin/python runtime/python/scripts/import_cn_stock_data.py \
  /path/to/cn-marketdata --incremental --lookback-days 7
```

默认从数据库最新非测试 A 股日线向前回看七个自然日。指定回补起点时使用：

```bash
runtime/python/.venv/bin/python runtime/python/scripts/import_cn_stock_data.py \
  /path/to/cn-marketdata --incremental --from-date 2026-08-06
```

运行结果写入 `cn_marketdata_sync_runs`；每个供应商交易日的覆盖写入 `cn_market_sessions`，未返回的标的写入 `cn_marketdata_sync_missing`。正常结果应为 `SUCCEEDED`；重复执行相同目录时 `inserted_bars=0`、`updated_bars=0`。

## 定时运行

生产定时任务会读取数据库最新 A 股日线检查点，从 Sina 拉取回看窗口，成功导入后再原子更新固定软链接。手工跑完整链路：

```bash
runtime/python/.venv/bin/python runtime/python/scripts/sync_cn_sina_data.py \
  --data-root /root/workspace/data \
  --current-link /root/workspace/data/cn-marketdata-current \
  --lookback-days 7 --max-source-lag-business-days 3 --workers 4
```

每次采集使用独立的 `cn-sina-*` 快照目录。请求或导入失败时不会切换 `current` 软链接，失败快照保留用于排查。供应商 CSV 仍可按上一节命令手工导入，作为 Sina 不可用时的回退入口。

安装环境文件和 systemd 单元：

```bash
sudo install -d -m 700 /etc/tradepulse
sudo install -m 600 deploy/cn-marketdata.env.example /etc/tradepulse/cn-marketdata.env
sudo install -m 644 deploy/tradepulse-cn-marketdata.service /etc/systemd/system/
sudo install -m 644 deploy/tradepulse-cn-marketdata.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tradepulse-cn-marketdata.timer
```

定时器在上海时区工作日 16:10 后执行，并随机延迟最多两分钟。默认以 4 并发请求 Sina，要求最新交易日距离当前不超过 3 个工作日；超过则失败并告警。节假日较长时可在环境文件中将 `TRADEPULSE_CN_MAX_SOURCE_LAG_BUSINESS_DAYS` 调大，正式接入交易日历 Provider 后再替换这个保护。

查看状态：

```bash
systemctl list-timers tradepulse-cn-marketdata.timer
journalctl -u tradepulse-cn-marketdata.service -n 200 --no-pager
```

## 数据质量规则

- 股票代码必须与文件名一致，交易日期必须合法且单文件内唯一。
- 价格必须为正、成交量不能为负。
- 整行无价格时跳过；缺少部分 OHLCV 时按已有价格修复。
- 供应商历史高低价未包住开盘/收盘时扩展 high/low，并计入 `repaired_rows`。
- 任一不可修复错误会回滚本次行情写入，并将运行标记为 `FAILED`。

旧的 `--truncate` 模式仅用于从空库恢复完整基线，不得用于日常增量。
