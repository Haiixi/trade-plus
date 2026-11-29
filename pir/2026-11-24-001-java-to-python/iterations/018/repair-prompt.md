Prompt status: READY

# 第 18 轮计划内交付 · 旧版 Binance Futures 检查点查询

你是任务 `2026-11-24-001-java-to-python` 第 18 轮实施者 B。任务根为当前 TradePulse 仓库，批次为 `pir/2026-11-24-001-java-to-python/`。规划来源为 PIR，本轮承接第 17 轮 `iterations/017/review-report.md` 的 ROUND_ACCEPTED。批次目标是由 Python 接管原 8080 服务，保留既有客户端、历史数据、worker 与 Java 回切的兼容性。本轮从原方案第 3 步选择旧版 `GET /internal/v1/marketdata/binance-futures/checkpoints`。实施前有 31 个已注册、69 个待交付 HTTP 映射。

## 接手、范围与基线

先读适用 AGENTS.md、.cursor/rules/superpowers-docs.mdc、docs/superpowers/README.md，以及批次 state.yaml、plan.md、implementation-prompt.md、第 17 轮实施和评审报告。核对 task_id、相对批次、iteration=18、来源报告与结论，并核对收到的派工与活动指针 `artifacts.repair_prompt: iterations/018/repair-prompt.md` 的内容和 READY 首行一致。从 READY_FOR_IMPLEMENTATION / PLANNED 接手。已经归档或尚未生效的派工、不同批次/轮次、以及规划、送审、正式评审或已批准时，只读返回当前任务和报告。处于 IMPLEMENTING / IMPLEMENTING 时，根据同轮检查点、实际摘要和 next_action 接续。若 BLOCKED，须为 B 负责恢复且记录的解除条件已实测满足，才从原阶段恢复。活动派工或基线有无法解释的冲突时，保留轮次与报告指针，记录原阶段 BLOCKED 和恢复条件。未开工不生成实施报告。接手条件全部满足后进入 IMPLEMENTING / IMPLEMENTING。

原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，分支 `codex/java-to-python-migration`，送审 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 4–17 轮有未提交累积改动；用 state.yaml 和对应报告逐项区分归属。以下为第 17 轮评审版本。

| 相对任务根的文件 | SHA-256 |
| --- | --- |
| `runtime/python/tradepulse_runtime/public_api/router_ingest.py` | `9d15678d678bf4957040096e2e1048ce2a9b367a41872e1fd0dba5ba8f60fec8` |
| `runtime/python/tradepulse_runtime/public_api/main.py` | `157eba9dc1d75211988f5e7cf8b547d5a45937fa54531dabe01454d28b49645b` |
| `runtime/python/tradepulse_runtime/public_api/store.py` | `26cedd3c89f48115adf0f191564996504362a5d811d8f87c52966ca1cfa53cf7` |
| `runtime/python/tradepulse_runtime/public_api/config.py` | `65b0bd05bfe071e904d2851eb93e31f8fd2ba94c481a746256be48a9b42eac9e` |
| `runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py` | `8d512cad47cd307049694fe2ce8d7589ab2facb764d0cbd285e424f8242bc1fd` |
| `runtime/python/tests/test_public_api_checkpoints.py` | `b21e3800038e7382769cad1d7e62fb89ade5383a78a67d9e35d8c78de76e55f3` |
| `runtime/python/tests/test_public_api_ingest.py` | `541932c557d62ac9eb2ef04e5333e4d5de768eb289898b571c89ded3be39c4df` |
| `runtime/python/tests/compat/backlog.json` | `35bdcab09c216e57d9c1fc883de75988404cf73a9b58b799f8d9469e4aee9db9` |
| `runtime/python/tests/compat/test_contract_coverage.py` | `f5f966a764be98e2bba0780ba6e685bd10a09690f76cf67bb9cbad07e0d3860a` |

本轮可修改 `runtime/python/tradepulse_runtime/public_api/` 中直接实现或注册该 GET 所需的代码、`runtime/python/tests/` 中的对应测试和兼容清单，以及本轮 PIR 报告、证据和实施状态。Java、SQL、POM、原采集客户端、worker、8091、前端、先前 PIR 产物仅为参照。保护其他未提交工作，尤其 .zcode/ 和 runtime/python/tradepulse_runtime/quant/。按批次约束使用回环地址、一次性隔离库和临时身份，避免生产操作、读取敏感配置或自动提交推送。

## 行为参照

- Java 入口在 `tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ingest/BinanceFuturesIngestController.java` 的 checkpoints 方法。它使用与通用 Crypto 接口共用的 BinanceFuturesIngestAuthenticator。GET 对空字节签名，签名目标为请求路径，查询串另行传送。沿用现有时间戳、时钟误差、密钥配置和跨路由 nonce 语义。
- BinanceFuturesIngestService 的 currentCheckpoints 逐个查询固定合同。返回对象含 items 数组，其中 BTCUSDT 的 instrumentId 为 `BINANCE:SWAP:BTC-USDT`，ETHUSDT 为 `BINANCE:SWAP:ETH-USDT`。每个元素仅有 symbol、instrumentId、interval、latestOpenTime 四个字段，interval 为 `5m`。无行情时 latestOpenTime 为 JSON null，有值时输出 UTC Instant。
- Java 查询按 instrumentId 和 interval 取最新 open_time。相同 instrumentId、相同周期且 venue 不同的行也参与比较。Python 仓储的 `SqlAuthStore.latest_candles` 已支持该口径。通用 Crypto 检查点按 venue 过滤并额外返回质量字段。Java 固定合同表使用 `Map.copyOf`，跨 JVM 的数组顺序没有固定契约。记录原始顺序，验证同一进程多次调用的顺序稳定，并按 symbol 对照两个合同的全部字段及个数。
- 可复用 `public_api/router_ingest.py` 的验签、`public_api/config.py` 的采集配置及已存在的 UTC 时间序列化。实际旧 GET 由 HTTP 客户端配合 `runtime/python/tradepulse_runtime/marketdata_collector/signing.py` 的 signed_headers 构造。既有 TradePulseIngestClient 的 checkpoints 方法调用通用 POST；本轮需直接访问旧 GET。

## 必达项

| 对应标准 | 输入、入口与验收结果 |
| --- | --- |
| AC-1/4 路由及旧客户端契约 | 通过真实 Java 和 Python 的回环 HTTP 端口分别使用签名 GET 查询已迁移的空库；每端均 200 JSON，含上述两份四字段记录，时间均为 null。用现有通用签名 POST /internal/v1/marketdata/crypto/candles 写入一根已收盘且时间对齐的 BTC、BINANCE/SWAP、5m 行情，再调用旧 GET，两个实现的 BTC 时间均移至该根开盘时刻，ETH 仍为空。保留原始响应并检查字段、类型和时间表示。 |
| AC-3/4 历史数据与查询只读性 | 对隔离双库施加相同历史种子，覆盖 BTC 与 ETH 各自历史、同合约同 5m 不同 venue 的较新行情、较新 15m 行情和其他品种。预期每个固定合同取所有 venue 中该合同最新的 5m 时间。分别对空库和有行情的 GET 前后采集品种/行情行数；无新增行，已存在记录不变。用独立 LISTEN 观察查询期间 candle_updated 为 0，分开记录夹在两次 GET 之间的实际写入通知。 |
| AC-1/4 鉴权、回归与覆盖清单 | 用已有 signed_headers 为 GET、真实路径和空字节生成临时凭证；成功调用可带独立查询串。按 Java 行为对照缺少凭证、错签、过期和同一 nonce 重复使用的响应，并验证旧 GET 与通用 POST 共享 nonce。保留已有通用检查点和 /candles 的正常流程及第 17 轮重复字段回归。兼容清单合计仍为 100，新增本 GET 后已注册 32、待办 68（其中旧版 POST /candles 仍待交付）。 |

在第 18 轮 evidence 下留存可重复执行的旧 GET 双端探针或等效入口，写明从仓库根启动它的准确命令。隔离 PG16、V1–V28 初始化、Java/uvicorn、回环和清理可参照批次 `iterations/015/evidence/run_checkpoints_suite.py`。新轮另存证据。运行本轮新增的定向测试，并从仓库根运行既有回归：

```sh
(cd runtime/python && .venv/bin/python -B -m pytest -q -s tests/test_public_api_checkpoints.py tests/test_public_api_ingest.py tests/compat -p no:cacheprovider)
```

原方案其余交付包括旧 Binance Futures 写入、剩余公共 HTTP 与 React、历史身份和密文、其他数据库事件、行情重算、交易计算、WS/SSE/MCP、接管和回切，继续由该批次跟踪。

## 验证、报告与送审

在结果报告记录输入、预期和实测响应、SQL/事件证据、命令、退出码、实际工作区和相关文件归属。保存可复验的脱敏片段，报告所有未运行、跳过、受限检查及原因。有可修复的失败时在同轮继续。阶段性保存用 `iterations/018/implementation-report.md` 记录 PARTIAL 或有修改的 BLOCKED；记录相关未提交文件 SHA-256 或 DELETED，刷新 workspace.current_revision、workspace.current_dirty_files、报告指针与 next_action。只有剩余必达项单纯依赖已核实的外部条件且无等效途径时记 IMPLEMENTING / BLOCKED，写清恢复条件。

实施子代理及 B 主会话的自验属于实施阶段。所有本轮必达项均有 PASS 证据后，保存同路径 COMPLETED 报告，设置 READY_FOR_REVIEW / IMPLEMENTING，next_action 指向独立 A。B 维护本轮实施状态、报告指针和工作区进度；A 负责历史、评审结论、轮次与后续派工。

```markdown
# 实施报告

## 状态
COMPLETED | PARTIAL | BLOCKED

## 摘要

## 工作区与基线
- 任务 ID 和相对批次路径：
- 本地任务根目录：
- 提示词基线版本：
- 当前版本：
- 已有未提交文件：
- 本任务负责的修改文件：
- 生成的 PIR 文档：

## 修改文件
| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `<path>` | | |

## 关键决策
-

## 本轮必达结果自验
| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| | | | PASS / FAIL / SKIPPED / ENV_BLOCKED | |

补充受影响项的复验结果和外部阻塞的恢复条件。可选检查单独标明，说明其与本轮验收标准的关系。报告与附件中的证据均应脱敏。

## 相对于提示词的偏离
- 无，或逐项描述偏离及其原因。

## 未解决问题与风险
-

## 建议评审重点
-
```
