# 行情功能审查跟进（2026-08-22）

**Status:** As-built 记录
**Related:** [P1 设计](2026-08-02-p1-marketdata-watchlist-design.md)、[P1 API](../api/2026-08-03-p1-marketdata-watchlist-api.md)

对 2026-08-22 行情功能完整性与实测审查（本地最新代码 + 共享远程 PG 实测）结论的落地记录。

## 2026-08-28 增量数据排查与处置

- **A 股增量停更 4 天已补齐**：`tradepulse-cn-marketdata.timer` 自 08-21 后未再触发。开发机无服务器 SSH 凭证（root 公钥被拒），**timer 重启仍需运维在宿主机执行**（`systemctl status/journalctl -u tradepulse-cn-marketdata.service` 查停因 → `systemctl enable --now tradepulse-cn-marketdata.timer`）。缺口 08-24～08-27 已在开发机手工补跑（fetch Sina 08-14..08-27 → 增量导入）：插入 **22,134 根**，sessions 全部覆盖（每日 received≈5,533，missing≈344 为停牌常量），`cn_marketdata_sync_runs` 记 SUCCEEDED。
- **手工导入踩坑**：`import_cn_stock_data.py` 直跑默认 `source=CN_VENDOR_CSV`；走 Sina 数据时必须带 `--source-label SINA_DAILY`（编排脚本 `sync_cn_sina_data.py` 已自动带）。本次已 SQL 纠正血缘。
- **新发现缺陷（建议另开切片）**：Sina 对个别标的返回**空名称**即令整晚导入硬失败（案例 600984 建设机械，08-28 触发）。建议 import 对空名回退库内名称（无则跳过计入 missing），而非整单 FAILED；库内 600984 名称已顺带修正。
- **测试污染已清理**：删除 08-22 测试遗留 `CN:SPOT:WLf6bdb9d4`（1 根 candle + 1 个 TEST 标的）。

## 已修复（08-22 提交 1ee1045）

| # | 问题 | 修复 |
| --- | --- | --- |
| 1 | **WS 自动推送链路断裂**：各写路径事务提交后 `pg_notify('candle_updated')`，但 Java 无 LISTEN 消费者，订阅端收不到采集器/CSV 导入产生的新 K 线 | 新增 `marketdata/ws/CandleNotifyListener`（SmartLifecycle，专用 JDBC 连接 LISTEN → 查最新 bar → `CandlePushService` 推送）；开关 `tradepulse.marketdata.candle-notify-listener.enabled`；集成测试 `CandleNotifyListenerApiTest` 验证「提交写入 → 推送到订阅 session」全链路 |
| 2 | **recompute 无 JDBC 批量**：IDENTITY 实体逐行 INSERT，公网远端 PG 上单标的 ×4 指标（约 2.4 万行）20 分钟未完成，期间全站 409 | `IndicatorService.recomputeSeries` 改 `JdbcTemplate.batchUpdate`（500/批，`?::jsonb`） |
| 3 | **recompute 崩溃残留 → 永久 409**：进程死亡后 RUNNING 任务无人回收（实测复现） | Flyway **V24** `heartbeat_at`；worker 认领与每个工作单元刷新心跳；`enqueue`/`claim` 前把心跳超时（`tradepulse.marketdata.recompute.stale-running-timeout`，默认 10m）的 RUNNING 置 FAILED |
| 4 | **手动 sync 对 SWAP 标的写错 instrumentId**（恒拼 `:SPOT:`）且 SWAP 无期货端点 | `POST /sync/crypto` 新增可选 `productType`（SPOT/SWAP，默认 SPOT）；Binance SWAP 走 `fapi/v1/klines`（新配置 `tradepulse.marketdata.binance-futures-rest-base-url`）；SWAP 规范符号保留连字符（对齐采集器 `BINANCE:SWAP:BTC-USDT`） |
| 5 | **手动 sync 只支持 1d/1w/1M**：分析页 SWAP 暴露 5m–4h 周期，点「拉取行情」必 400 | `CryptoSyncIntervals` 扩展 5m/15m/1h/4h/1d/1w/1M（1y 仍拒绝）；OKX bar 映射（1H/4H/1D/1W/1M）并将 limit 钳到 300 |
| 6 | `CryptoSyncApiTest` 对共享库已有 BTCUSDT 历史断言 `hasSize(1)` 必挂（设计 §7.1 明示避免） | 改为断言 mock 的精确 open_time 单根（source/close） |
| 7 | WS handler 收到畸形 JSON 会断连 session | `handleTextMessage` 包 try/catch 忽略坏帧 |
| 8 | 前端 WS 重连固定 2s、无退避 | 指数退避（1s 起、封顶 30s），重连时重读 access token；`close()` 取消挂起的重连定时器 |
| 9 | 采集器 outbox 无最大重试：持续 5xx 时无限重试，无死信升级 | `OUTBOX_MAX_ATTEMPTS`（默认 20）；非永久失败达上限置 DEAD |

## 阻塞（无法在开发机完成）

- **部署机出网访问交易所受限**：测试服务器（117.72.111.152）上 `POST /sync/crypto` 对 Binance 返回 500、对 OKX 超时——该主机到交易所 REST 不通，加密数据完全依赖东京采集器链路。需要运维在部署机上配置可访问 Binance/OKX 的代理（或调 `tradepulse.marketdata.*-rest-base-url` 指向可达镜像），代码侧无法解决。
- **部署机版本更新**：上述监听器/批量写入等改动需重启部署机服务并应用 Flyway V24 才生效。

## 实测发现的存量问题（与本次改动无关，纯净 master 可复现）

- **~~策略部署部分失败（transpile 400）~~（08-28 复查更正）**：StrategyApiTest 等失败的根因是 **Windows 开发机 PATH 上 `python3` 为商店占位 stub**，`PythonSyntaxValidator`（shell 出 `python3 -c "ast.parse"`）与 PYTHON 方言校验因此失败落 ERROR，非转译服务问题（日志中的 `POST /v1/transpile 400` 是负向用例的预期输出）。PATH 带真实 python3 后各方言创建/新增版本实测全部 ACTIVE。改进建议：校验器/回退进程的 Python 命令可配置（如 `py -3` 或 `TRADEPULSE_PYTHON_BIN`），避免依赖 PATH 恰好可用。
- **PINE/AISCRIPT 转译为极窄子集（符合当前设计）**：仅支持双均线交叉——PINE 仅 `ta.sma/ta.ema` ×2 + `ta.crossover/crossunder`（`plot`/`strategy.entry` 等一律拒绝）；AISCRIPT 仅 `{kind: sma_cross|ema_cross, fast, slow}`。更宽方言兼容属路线图后续（TDX/MAI/EASYLANGUAGE/THINKSCRIPT/AFL/TB 未动）。
- Python 采集器测试中 `test_publish_snapshot_replaces_symlink` 在 Windows 因符号链接权限（WinError 1314）失败，Linux 环境正常。

## 有意延迟（记录原因）

| 项 | 原因 |
| --- | --- |
| `GET /candles` 仅 `from` 无 `to` 的过滤分支 | 当前无调用方使用该形态（前端只用 to+limit / 无范围）；实现需动核心查询路径，收益低 |
| A 股同步运行状态（`cn_marketdata_sync_runs`）API 暴露 | 新增端点属新功能切片，建议独立设计文档后实施 |
| 旧 `BinanceFuturesIngestService`（合约白名单硬编码）清理 | 部署中的采集器仍在向 `/internal/v1/marketdata/binance-futures/*` 推数；需先迁移采集器再下线，单方面删除会断数据 |
| recompute 多实例并发锁（JVM 内 `synchronized`） | 当前单实例部署；多实例需 DB 级锁或 advisory lock，随扩容需求再做 |
| 采集器批量 notify 的推送合并（coalescing） | 监听器按 notify 推「最新 bar」，批写入时订阅端会收到少量重复最新值，前端幂等更新，暂无实际影响 |
