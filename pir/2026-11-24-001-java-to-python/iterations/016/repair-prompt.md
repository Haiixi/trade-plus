Prompt status: READY

# 第 16 轮缺陷修复：通用 Crypto 行情检查点

你是任务 `2026-11-24-001-java-to-python` 第 16 轮实施者 B。任务根为当前 TradePulse 仓库，批次为 `pir/2026-11-24-001-java-to-python/`。本轮来源为 PIR 计划、批次内第 15 轮 `iterations/015/review-report.md` 的 CHANGES_REQUESTED。批次目标是以 Python 接管公共 8080 并保持客户端、数据库、worker 与 Java 回切兼容。本轮修复已注册的 POST /internal/v1/marketdata/crypto/checkpoints 的两项差异。

## 接手与基线

编辑前核对本地规则（适用 AGENTS.md、.cursor/rules/superpowers-docs.mdc、docs/superpowers/README.md）、state.yaml、plan.md、implementation-prompt.md、第 15 轮派工、实施和评审报告及证据。确认任务 ID、批次、iteration=16、来源轮次和结论、活动指针 `artifacts.repair_prompt: iterations/016/repair-prompt.md`、来件与活动文件相符且首行 READY。从 ITERATING / CHANGES_REQUESTED 接手。旧轮、错误来件或处于规划、送审、评审、批准时只读返回实际状态及报告。同轮 IMPLEMENTING / IMPLEMENTING 时依 next_action 和检查点复核后接续。BLOCKED 时仅在 B 是恢复责任方且解除条件已实测、派工 READY 时接续。活动派工自身或基线有无法解释的冲突时保留阶段、轮次和报告指针，记录 BLOCKED 与恢复条件。开工核验通过后进入 IMPLEMENTING / IMPLEMENTING。

原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，当前 `codex/java-to-python-migration` 分支 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 4–15 轮累积变动尚未提交。第 15 轮的检查点路由、测试及对照脚本在送审期间有同轮增补，下面是独立复验版本。先核对各文件归属和真实差异；保护 .zcode/ 和 runtime/python/tradepulse_runtime/quant/ 内的其他工作。

| 相对任务根的文件 | 第 15 轮独立复验 SHA-256 |
| --- | --- |
| runtime/python/tradepulse_runtime/public_api/router_ingest.py | e74314ec5ed34e733ef86215796da11736ef206faff94427a842d544d9073606 |
| runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py | 262913935b61faad9b75a44abf21b2dcabe17b12a775887671e57a91ba4979c9 |
| runtime/python/tradepulse_runtime/public_api/store.py | 26cedd3c89f48115adf0f191564996504362a5d811d8f87c52966ca1cfa53cf7 |
| runtime/python/tests/test_public_api_ingest.py | 541932c557d62ac9eb2ef04e5333e4d5de768eb289898b571c89ded3be39c4df |
| runtime/python/tests/test_public_api_checkpoints.py | 6d013188b13b35509b3ce10545aa8f5bfa2a24710cadcdb0dcebab57b6ec8aaa |
| runtime/python/tests/compat/backlog.json | 35bdcab09c216e57d9c1fc883de75988404cf73a9b58b799f8d9469e4aee9db9 |
| runtime/python/tests/compat/test_contract_coverage.py | f5f966a764be98e2bba0780ba6e685bd10a09690f76cf67bb9cbad07e0d3860a |
| pir/2026-11-24-001-java-to-python/iterations/015/evidence/run_checkpoints_suite.py | e1ba31d6a753ee6aa0994a94510e04b909bbe0de4cd9921dc813e020ef4d33cc |

## 范围

允许修改 `runtime/python/tradepulse_runtime/public_api/` 中与检查点直接相关的时间计算和输入绑定、`runtime/python/tests/` 内对应测试，以及本轮证据、报告与 PIR 状态。Java 业务和 DTO、SQL/POM、现有采集客户端与 worker、8091、Web/UI、历史 PIR 产物仅作参照。遵守原约定，使用回环和一次性隔离库及临时身份，避免访问敏感配置、自动提交推送或生产操作。

Java 参照为 `tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ingest/CryptoIngestService.java` 的 currentCheckpoints、normalize 与 CryptoIngestController 的 DTO 绑定。Python 参照为 router_ingest.py、crypto_ingest_service.py 的 checkpoints、_checkpoints、_normalize 与 store.py 的时间查询。采集器通过 TradePulseIngestClient 使用该端点。

## 必达结果

从仓库根用项目虚拟环境执行 `iterations/015/evidence/review-checkpoints.py`（脚本路径相对批次目录），末尾可追加本轮 evidence 下尚不存在的 JSON 输出路径。脚本复用原真实双端套件，额外打印输入差异、通知次数和每次请求时钟所允许的延迟区间。按值对照第 15 轮 `iterations/015/evidence/review-endpoints.json` 判定；先记录修复前观察，再使用相同或等效入口验证最终代码。后续证据写入本轮目录。

| 对应批次 AC | 输入、验证入口与预期结果 |
| --- | --- |
| AC-1/3/4 时间和只读性 | 在 PG 会话 America/New_York 与 UTC 分别读取同一根行情开盘时刻 2026-11-01T06:25:00Z。冻结参考时刻为 06:40Z 时，lagSeconds 都为 600；真实双端运行时，用各自请求前后的 UTC 秒计算上下界，两端均落在界内。确认 latestOpenTime、missingBarsIn72h 保留 Java 定义，未来时刻算出的延迟下限为 0。保留 UTC 72h 首尾 862/295、窗口外旧行情、空行情的原断言，独立 SQL 和 LISTEN 观察查询零写入、零 candle_updated。 |
| AC-1/4 输入与错误体 | 对结构化 venue={} 或 productType=["SPOT"] 以及正常的其他字段，两端均 400，code=VALIDATION_ERROR，message=Invalid crypto marketdata JSON。对不换行空格 U+00A0 包围 BTCUSDT 的请求，两端均 400 并保留 Java 非法品种文本；普通 ASCII 空格和大小写继续按 Java 规范化。对原始 JSON `"symbols":[1e2]` 两端均应报 `unsupported BINANCE quote currency: 1E2`。以 Java Jackson DTO 绑定及 String.trim 语义处理相关输入，验证条件组合时绑定与业务校验的先后顺序。运行正常字符串、100 个有序品种、101 个及重复品种对照。 |
| AC-1/3/4 客户端与回归 | 现有采集客户端在真实 Java 和 Python 隔离库上依次空查、写同一根合法已收盘 5m、再查，比较原始 JSON 六字段、顺序、客户端时间和 last_quality。保留四类 venue/product、原始时间戳文本、错签/过期/跨路由 nonce 的既有对照，回归已注册 /candles。以项目虚拟环境运行 tests/test_public_api_checkpoints.py、tests/test_public_api_ingest.py、tests/compat 及受影响的定向用例。契约计数仍为已注册 31、待办 69、总计 100；本轮对已注册路由进行修复。 |

原方案剩余 69 个 HTTP 映射和前端、历史身份与密文、其余迁移和事件、采集与重算、交易和计算、实时协议、接管回切继续按原批次跟踪。

## 验证、报告与送审

自验从真实路由和客户端开始，报告记录实际输入、预期与实测、退出码、对照字段及数据/事件证据。运行时差异只归一化明确的动态部分，保留所有影响用户行为的差异。将可复验的脱敏记录存入本轮 evidence，写清未运行、跳过或环境受限的检查。可修复项在同轮修复并复验。B 及其子代理的复验属于实施自验。

PARTIAL 或已有修改的 BLOCKED 检查点写 `iterations/016/implementation-report.md`，列出本轮相关未提交文件、归属及 SHA-256 或 DELETED，同步 workspace.current_revision、workspace.current_dirty_files、报告指针和 next_action。仅当剩余必达项依赖已核实的外部条件且无等效检查时记 IMPLEMENTING / BLOCKED。全部本轮必达项有 PASS 证据后在同一路径保存 COMPLETED 报告，将状态设 READY_FOR_REVIEW / IMPLEMENTING，next_action 交独立 A。实施者只更新本轮实施状态、报告与工作区进度字段。历史、派工、评审结论与轮次由 A 管理。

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
