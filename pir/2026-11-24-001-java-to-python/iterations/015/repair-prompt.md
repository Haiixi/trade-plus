Prompt status: READY

# 第 15 轮计划内交付：通用 Crypto 行情检查点

你是任务 `2026-11-24-001-java-to-python` 第 15 轮实施者 B。任务根为当前 TradePulse 仓库，批次相对路径为 `pir/2026-11-24-001-java-to-python/`，规划来源 PIR。来源评审为批次内 `iterations/014/review-report.md`，结论 ROUND_ACCEPTED。本轮承接原方案“行情到推送”中的通用 Crypto 检查点。批次目标为 Python 接管公共 8080 后，现有客户端、历史 PG 数据、worker 和 Java 回切可继续使用。

## 接手与基线

先读适用的仓库规则（含 .cursor/rules/superpowers-docs.mdc 和 docs/superpowers/README.md）、批次 state.yaml、plan.md、implementation-prompt.md 和来源评审。核对 task_id、批次、iteration=15、来源轮次及结论、活动指针 `artifacts.repair_prompt: iterations/015/repair-prompt.md`、落盘文件与来件一致且首行为 READY。本轮接手状态是 READY_FOR_IMPLEMENTATION / PLANNED。旧轮或错误来件、已送审、评审、批准及规划状态只读返回当前状态和已有报告。IMPLEMENTING / IMPLEMENTING 时依 next_action 和同轮检查点复验后接续。BLOCKED 时仅在 B 是恢复责任方且解除条件已实测时接续。活动派工自身冲突、缺失、基线归属无法解释时，保留原阶段、轮次和报告指针，记录 BLOCKED 与恢复动作。开工核验完成后进入 IMPLEMENTING / IMPLEMENTING。

原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，预期分支 `codex/java-to-python-migration`，HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 4–14 轮已有未提交文件，state.yaml 与前序报告记录归属，第 14 轮仅改动清理套件及测试。`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 为其他工作。开工时核对 Git 工作区、已有改动和下列送审后文件字节。遇到同文件已有修改按实际差异保留。

| 本轮可能涉及的已有文件（相对任务根） | SHA-256 |
| --- | --- |
| runtime/python/tradepulse_runtime/public_api/router_ingest.py | 739357a2602c6748afa90c13efc2c7353733b02e6d3d87df56f80af87874799e |
| runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py | ea3388bd24b99cfda9c1e6607ee1fbfb4e416d7baeb527864f427d4bd6b0af3a |
| runtime/python/tradepulse_runtime/public_api/store.py | 26cedd3c89f48115adf0f191564996504362a5d811d8f87c52966ca1cfa53cf7 |
| runtime/python/tests/test_public_api_ingest.py | 541932c557d62ac9eb2ef04e5333e4d5de768eb289898b571c89ded3be39c4df |
| runtime/python/tests/compat/backlog.json | 1520353ed78f090bcd1e21344f825c4660ab63cc060ed441fbf24c1052feb0d1 |
| runtime/python/tests/compat/test_contract_coverage.py | 63bc42ade32be252e28f427f22dcd881d5d0bd840150093217e33abd73993434 |

## 工作区映射与允许范围

- Java 参照为 `tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ingest/` 内的 CryptoIngestController、CryptoIngestService 和 BinanceFuturesIngestAuthenticator。对照同包测试 CryptoIngestApiTest、CryptoIngestServiceIntegrationTest 及仓库中的 DTO 和查询。
- 现有客户端在 `runtime/python/tradepulse_runtime/marketdata_collector/clients.py`，TradePulseIngestClient 已有 checkpoints 和 ingest。现有 Python router_ingest.py 已注册 POST /candles，crypto_ingest_service.py 内有 _checkpoints 计算和品种映射，store.py 有最新时间与窗口计数查询。复用既有实现、鉴权入口、错误映射及事务边界。
- 允许修改 `runtime/python/tradepulse_runtime/public_api/` 直接相关的路由、服务、必要的数据访问，以及 `runtime/python/tests/` 的相关用例和契约清单。本轮 PIR 产物位于 `iterations/015/`。保留 Java、迁移 SQL/POM、客户端、worker、8091、Web/UI、历史规格、其他批次与历史评审。差分运行用回环地址、临时测试材料、同种子的独立数据库。保留仓库对敏感配置、生产环境及 Git 提交/推送的限制。

## 本轮必达结果

| 对应批次 AC | 交付与独立验收入口 |
| --- | --- |
| AC-1/4 路由与客户端 | 在 Python 公共应用实现 POST /internal/v1/marketdata/crypto/checkpoints。用现有 TradePulseIngestClient 对隔离的 Java 和 Python 两端分别执行“查空检查点 → 写入同一根合法已收盘 5m 行情 → 再查”。对比原始 HTTP 状态、JSON 结构、items 顺序和六个字段（symbol、instrumentId、interval、latestOpenTime、missingBarsIn72h、lagSeconds），以及客户端转换出的时间和 last_quality。验证 BINANCE、OKX 的 SPOT 与 SWAP 标识。空品种 latestOpenTime=null、缺 864、延迟 -1。 |
| AC-3/4 时间窗口与只读性 | 分品种、venue、5m 核对 SQL 和返回值。例：固定参考时间 2026-11-26T09:14:55Z 时，72 小时窗口为 11-23 09:10Z 至 11-26 09:05Z，含首尾。仅首尾各一条匹配行情时缺 862、latest 为右端、lag 为 295 秒。仅有窗口外旧行情时 latest 仍返回该历史值，缺 864。可用固定时钟测试精确边界，真实双端按各自请求前后读时约束动态 lag。检查点查询本身保持品种及行情行数、事件数不变，独立区分 ingest 写入的变更。 |
| AC-1/4 输入、签名和回归 | 对照 Java 的 1 至 100 个 symbols、规范化后重复、非法品种及非法 JSON 的 400 响应和错误体。使用本地测试密钥核验正确签名、错签、过期及两个路由共用 nonce 的重放拒绝（/candles 与 /checkpoints 两个入口）。按 Java 原始时间戳头文本、nonce、方法、无查询串的 URI 路径和原始请求体校验。契约清单将此映射移出 backlog，已注册 30→31、待办 70→69、总计 100。运行项目虚拟环境下的相关新增检查、tests/test_public_api_ingest.py 和 tests/compat，确认已有 /candles 客户端仍工作。 |

其余采集路由、前端、历史密文、迁移和事件、重算、交易与计算、实时协议及回切属于原方案的后续交付。第 14 轮清理修复已完成验收。

## 验证、报告与送审

自验从真实路由和客户端开始，报告记录实际输入、预期与实测、退出码、对照字段及数据/事件证据。运行时差异只归一化明确的动态部分，保留所有影响用户行为的差异。将可复验的脱敏记录存入本轮 evidence，写清未运行、跳过或环境受限的检查。可修复项在同轮修复并复验。B 及其子代理的复验属于实施自验。

PARTIAL 或已有修改的 BLOCKED 检查点写 `iterations/015/implementation-report.md`，列出本轮相关未提交文件、归属及 SHA-256 或 DELETED，同步 workspace.current_revision、workspace.current_dirty_files、报告指针和 next_action。仅当剩余必达项依赖已核实的外部条件且无等效检查时记 IMPLEMENTING / BLOCKED。全部本轮必达项有 PASS 证据后在同一路径保存 COMPLETED 报告，将状态设 READY_FOR_REVIEW / IMPLEMENTING，next_action 交独立 A。实施者只更新本轮实施状态、报告与工作区进度字段。历史、派工、评审结论与轮次由 A 管理。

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
