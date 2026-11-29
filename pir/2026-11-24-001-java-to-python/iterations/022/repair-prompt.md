Prompt status: READY

# 第 22 轮 · 可靠核对双端场景并交付旧采集端检查点 GET

你是实施者 B。任务 2026-11-24-001-java-to-python，目标轮次 22，根目录为当前 trade-pulse 仓库，批次为 pir/2026-11-24-001-java-to-python/。下文 iterations/ 路径相对该批次。规划来源为 PIR 2.3.0，原方案 plan.md 和生效的分级计划 iterations/021/plan-v2.3.md 共用七项发版验收。派工类型为缺陷修复，交付优先级 P0。来源 iterations/021/review-report.md，第 21 轮 CHANGES_REQUESTED，1/3，82/100。目标是由 Python 接管公共 8080，兼容现有客户端、历史账户/数据库、worker 及回切。

## 接单与基线

编辑前读适用的 AGENTS.md、.cursor/rules/superpowers-docs.mdc、docs/superpowers/README.md、本地相关规格、原始方案、分级计划和来源评审。读取 state.yaml，核对任务 ID、相对批次、iteration=22、artifacts.repair_prompt=iterations/022/repair-prompt.md、收到的完整派工与活动文件及首行 READY。首轮的 artifacts.implementation_prompt 仅供追溯。被替换或旧轮消息、其他批次、尚未生效派工、已送审或已进入评审/批准状态只读返回现有状态或报告。活动派工自身或基线存在无法解释的冲突时，保留 phase、轮次与指针，记录 BLOCKED 和恢复条件，尚未开工不建实施报告。

本轮以 ITERATING / CHANGES_REQUESTED 接手。只有核验完成才设 IMPLEMENTING / IMPLEMENTING。同轮恢复先核对检查点、摘要和 next_action。BLOCKED 仅在 B 属于指定恢复方、派工就绪且解除条件实测成立时接续。分支 codex/java-to-python-migration，原始干净基线 8e84954aba4c6ad494aefc87c6c8448e21fc0dfb，预期 HEAD 5b55a52d94e4196ab6a0e2b4eeef5d395458dbba。用 git status --short --untracked-files=all、git diff、当前状态与 iterations/021/evidence/b-acceptance/sha256-source-after.txt、modified-files.sha256（同目录）、iterations/021/evidence/review/verification.json 比对。源码和测试累计有未提交改动，改前保存目标文件的摘要、相关 diff 与归属。.zcode/ 及 quant/ 属前序其他工作。

允许修改 runtime/python/tradepulse_runtime/public_api/ 中旧 GET 直接用到的路由、鉴权调用、服务或数据读取，runtime/python/tests/ 中对应的回归与契约清单，以及本轮 iterations/022/ 与指定状态字段。索引/工具在 022/evidence/ 建新版本，从 021 的构建器和独立校验器接续。保留历史报告、运行、源文件快照及指针。Java、POM、历史 SQL、前端、采集器、8091、worker、部署与无关目录作为参照。使用一次性隔离环境、显式临时身份及回环端口。仅清理本次取得的资源。沿用批次不读取敏感配置、不自动提交、推送或触碰生产的约束。

## 三项必达结果

上轮已经证实原前端的日线读取。剩余两项归属缺陷会影响阶段计数，均为缺陷严重性 P1。它们共同涉及实际请求是否足以支撑双端声明。旧 Binance Futures 检查点 GET 具备独立 Java 样本，可与两项修复合派。原方案步骤 1–3，修复 2 项和业务增量 1 组分别验收。

| 必达结果 | 对应 AC | 输入、入口与通过条件 |
|---|---|---|
| 修复 1 · 缺少后端原始请求/响应时撤销声明 | AC-1/3/4 | 在临时副本使用 iterations/021/evidence/review/backend-observations.py 的输入。020 和 021 的行情记录都仅有 Java 时，两个品种 GET 的双端声明消失，同时 021 的客户端链应显示缺 Python、无法双端验证。还原完整输入，只删除 021 日线 9 份 Python 实测步骤、令覆盖记录缺 9 项，保留汇总断言时，构建、独立校验都要拒绝或明确降级该日线双端声明。只改 020 且 021 齐全时应保留有独立支撑的双端路径。正常原件仍能核对两端、路由、具名步骤、请求响应和对应断言。 |
| 修复 2 · 同一路由、同一场景的两端结果须可定位并可比 | AC-1/3/4 | iterations/021/evidence/review/route-attribution.py 复现两种误判，原始 016 的脚本与 UTC/纽约日志均保持。将两端 candles-leading-zero 的 400 关联给实际返回 200 的 checkpoints，或把 candles structured venue 两个不同的错误文本登记为相符，构建与独立校验均须拒绝或降级该具体声明。保留实际 50 项检查点矩阵、其他运行确认的 candles 观察。遇到旧文本无法关联时可从结构化原记录导出可定位的证据或明确降级。使用既有正反例证明有效项不受牵连。 |
| 业务增量 · 旧采集端读检查点 | AC-1/3/4 | 实现 GET /internal/v1/marketdata/binance-futures/checkpoints。使用项目采集器的 signed_headers、空正文、真实 Java/Python HTTP 与同种子隔离 V28 克隆，演示空库 GET → 既有通用 Crypto POST 写入已收盘 BTC SWAP 5m bar → 再次 GET。BTC 最新时间只前进到此次写入时刻，ETH 仍为空。用下述历史种子、鉴权与只读矩阵验两端，保存逐端原始观察与对照，作为 1 组原目标增量计数。 |

**旧 GET 的契约与样本。** 参照 tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ingest/ 下的 BinanceFuturesIngestController.checkpoints 与 BinanceFuturesIngestService.currentCheckpoints、iterations/020/evidence/java-baseline/ 下的回放、iterations/018/repair-prompt.md 的「行为参照」和「必达项」。后者为历史范围资料，活动轮次与计数采用本派工。空库返回 200 JSON 的两行固定合约，字段为 symbol、instrumentId、interval、latestOpenTime，合约是 BTCUSDT→BINANCE:SWAP:BTC-USDT 与 ETHUSDT→BINANCE:SWAP:ETH-USDT，周期 5m。保留原始顺序，核同一 JVM 内多次稳定，跨 JVM 按不遗漏、不重复的合约对应关系比较字段。实际观察历史 BTC/ETH、同合约同周期不同 venue 的较新行、异周期与无关合约，核实 latestOpenTime 按 instrumentId 与 5m 在所有 venue 取最新。GET 前后比对相关数据内容与行数不变，独立 LISTEN 分开记录 GET 零通知及真实 POST 提交事件。按 Java 样本核对合法查询串，以及凭据缺失、错签、过期和同 nonce 重用的状态及错误体，并检查旧 GET 和通用 POST 沿用的 nonce 行为。运行现有检查点及 ingest 定向回归。仅新增旧 GET 映射，旧 Binance 写入另行派发。

**回归入口和证据。** 在仓库根使用 runtime/python/.venv/bin/python -B。上轮的两个 A 探针硬指向 021，先在原版观察缺陷，再用相同输入指向 022 工具。逐次标明被测工具/输入/出处及退出码，输出必须区分整条映射与某份记录的场景。可复用已核验的早期反例，在受影响路径复验。真实服务测试按所属驱动的锁约定运行，使用新轮输出目录，继续按代码/制品身份核验。需要回归日线消费时，使用 iterations/021/evidence/review/read-client-returns.py 实读原函数返回对象。保留当前 9 个日线双端样本及其他真实观察。候选端点的测试可先于索引修复进行，计数按原始记录独立复核。

```sh
r=pir/2026-11-24-001-java-to-python/iterations/021/evidence/review
py=runtime/python/.venv/bin/python
"$py" -B "$r/backend-observations.py"
"$py" -B "$r/route-attribution.py"
(cd runtime/python && .venv/bin/python -B -m pytest -q -p no:cacheprovider tests/compat tests/test_public_api_checkpoints.py tests/test_public_api_ingest.py)
```

正常输入的起点是 Python 注册 32/100、具名双端观察 5/100、Java 实测 14/100，整批 0/7。如果旧 GET 独立验过且历史观察仍有效，分别可达 33/100、6/100、14/100。修复导致有效旧项需要重分类时写出路由和原始证据，按去重集合重算。真实 worker 到 PAPER、旧写入与重试、同库单写回切属后续 P0。全 P0 经独立评审后再进入 P1。报告中分别写修复通过数 / 2、业务组通过数 / 1 及本轮总数 / 3。

## 自验与送审

在同轮修复可恢复的失败并重跑受影响行为。需留检查点时记录 PARTIAL、未完成项及实际改动。只余外部依赖且无法等效验证时保持 IMPLEMENTING / BLOCKED，写明实测缺口及恢复条件。包含已改源文件的检查点和送审报告须记录相关文件相对路径、归属、当前 SHA-256 或 DELETED，更新 workspace.current_revision 与 workspace.current_dirty_files。全部 3 项有 PASS 证据后，在 iterations/022/implementation-report.md 按以下完整骨架保存 COMPLETED，置 READY_FOR_REVIEW / IMPLEMENTING，指向独立 A。B 的子任务与自验均属实施阶段，仅更新本轮实施进度、阻塞、当前工作区、实施报告指针。说明未跑测试、偏离与局限，证据先脱敏。history、iteration、正式评审和下轮派工归 A。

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

## 阶段进度
记录本轮交付优先级（如适用）、涉及的步骤、首次实测通过的结果及证据、同级待办与恢复条件。同轮包含修复和原目标增量时分别统计。能从工作记录区分修复用时的，附实际耗时和依据，供评审汇总。

## 相对于提示词的偏离
- 无，或逐项描述偏离及其原因。

## 未解决问题与风险
-

## 建议评审重点
-
```
