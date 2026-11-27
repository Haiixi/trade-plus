Prompt status: READY

# 实施提示词 · 超级趋势收盘信号上图

你是 trade-pulse 的代理 B。执行任务 `2026-11-27-001-indicator-strategy-chart` 第 1 轮，交付优先级 P0。工作根目录是接收会话的仓库根 `.`，相对批次路径为 `pir/2026-11-27-001-indicator-strategy-chart`。此为常规 PIR 2.3.0 派工，来源是用户批准的本地定稿。

## 接手与版本核验

1. 打开本批次 `state.yaml`、`plan.md` 和 `evidence/baseline.json`，核对任务 ID、迭代 1、活动指针 `artifacts.implementation_prompt=implementation-prompt.md`、收到的提示词与落盘内容一致，首行为 `Prompt status: READY`。阅读当前项目/子目录规则与 `.cursor/rules/superpowers-docs.mdc`。
2. 原始 HEAD `ae7ce499c592692303375f4d938ceedac4f4977d`，初始已有 README 三条索引、设计、接口、原计划、技术评审和两份样例。它们已单独提交到 `7e36ee3c9029866b49acc31df2250848ca367bb3`。执行 `git merge-base --is-ancestor 7e36ee3c9029866b49acc31df2250848ca367bb3 HEAD`、`git diff --name-status 7e36ee3c9029866b49acc31df2250848ca367bb3 HEAD`、`git diff --cached --name-status`、`git status --short --untracked-files=all`，核对交接提交只添加本批次及后续已明确归属的变更。用清单逐个核对原文 Git blob 摘要，归档成员按原始字节摘要验证。不能解释的基线变化要记录并在原阶段恢复，禁止自行覆写。
3. 新派工在 `READY_FOR_IMPLEMENTATION / PLANNED` 接手。同轮 `IMPLEMENTING / IMPLEMENTING` 先验同轮报告、未提交文件摘要及 `next_action`。旧轮、错误身份、被替代的提示词、规划中、已经送审或评审中均只读返回现况。BLOCKED 只有原轮归 B、已满足解除条件且指针 READY 才复验恢复。应就绪却文件或基线不符时，保留阶段、迭代和报告指针，记录 BLOCKED、差异和恢复条件；开工前不生成实施报告。
4. 通过后更新为 `IMPLEMENTING / IMPLEMENTING`。一个时间只由 B 修改工作区。用户本次的 Git 授权用于规划交付；后续产品代码提交遵守实施会话的授权。

## 目标、输入与边界

在行情页叠加一个既有指标与“超级趋势特殊形态策略”，从固定 OHLCV、独立 Python 计算、Java 快照/收盘增量直达真实 Lightweight Charts 5.2.0 组件。能够逐根重放，且不会产生交易侧写入。首轮使用手工参考 Python，原始 Pine 的自动转译在后续轮验收。

- 原始需求和契约位于 `docs/superpowers/specs/2026-11-27-indicator-strategy-chart-design.md`、`docs/superpowers/api/2026-11-27-indicator-strategy-chart-api.md` 和 `docs/superpowers/plans/2026-11-27-indicator-strategy-chart.md`。两份用户原稿位于 `docs/references/strategy/超级趋势特殊形态策略.txt`、`docs/references/indicator/SMC.txt`。本批次 `input/original-plan.zip` 提供同字节原材料，归档内的路径从仓库根解析。
- 固定标的、周期、时区/交易日历、量价单位、参数、历史开始和行情修订。构造至少一组可重复行情能触发趋势反转、形态及多空开平，预热要覆盖递推与成交量均线；用可推导的短例单独验证边界。记录 Python、Java、Node、浏览器版本和启动测试环境所需步骤。原平台数据未到时，在报告显式标为本地因果回放。
- 可写 Python 图表计算/适配及对应 tests、Java 图表接口和行情读取/授权 WS，以及必要的增量迁移与 Java tests、Web 行情页/图层、所需最小指标或策略引用接入和浏览器测试。各目录以状态文件为准。为接收手工 Python，只执行静态校验并在可终止、无网络和交易凭据的受限进程中计算。首轮可将受控测试来源通过已有可授权引用或私有图表产物挂载。保持生产正常入口，不以仅测试页面、硬编码图形、前端重算策略或绕过鉴权作为验收。
- 保留 CRUD、已有交易订阅和 v1 输出，使用隔离库及模拟执行探针。运行时无权连接交易系统。冻结的原稿和来源归档只读。排除 SMC 实现、全语法转译、盘中源、L0–L2 完整压测、下单功能和无关重构。

## 本轮四项必达结果

| 本轮项 / 批次 AC | 输入、验证入口和预期 |
|---|---|
| R1 / AC-01 · 原码计算 | 依源码实现 Wilder ATR(10)、上下轨、五根前的形态确认、50 根极值、120 根成交量、TD、内部仓位和止盈。以固定行情比较整段/逐根的数值、空值和信号，保留可读时间序列与样本摘要。在 t−1 无标，t 收盘可以同时出现形态与开仓。空头默认止盈为入场价的 96.4%；TD 子条件持续时，平仓仍需满足原代码的仓位与收益条件。 |
| R2 / AC-01 · 可操作的主图 | 在正常行情页从用户所属来源挂指标和策略，通过鉴权 HTTP chart-studies 会话和 Python 数据实际绘图。检查两条趋势分段、两组到隐藏 HL2 的填色、两种形态和四种开平标记，核对缺口与同根顺序。缩放、切标的、移除后没有旧图层残留。保留可重跑的浏览器步骤和关键时刻证据。 |
| R3 / AC-01 · 收盘增量和回放 | 固定一批收盘蜡烛，用相同状态边界读取快照并在已有授权 WS 收增量。按相同 bar 重发、断开重连、指定 asOf 回放确认前后时刻；检查触发时间、观察时间、事件 ID、同根次序和终态与重算一致。实时会话按定稿最多 2,000 根。 |
| R4 / AC-02 · 零交易副作用 | 隔离环境准备 OFF、PAPER 和模拟 LIVE 订阅。挂图、收盘、重复/重连、改参、历史回放、退出，通过前后计数与通知/执行探针断言交易信号写入、signal_created、模拟与真实订单调用均为零。另对受控执行路径做阳性对照，证明同一类探针能记录调用。 |

## 验证和交接

- 已有 Python 入口可从 `runtime/python` 用已安装项目的解释器运行 `python -m pytest -q tests/test_indicator_compute.py tests/test_indicator_transpile.py tests/test_indicator_transpile_corpus.py tests/test_transpile.py`。首轮必须另跑新逐根计算和独立隔离用例。
- 从仓库根在项目测试库上运行 `mvn -pl tradepulse-bootstrap "-Dtest=CustomIndicatorApiTest,StrategyApiTest" test` 并运行本轮新增的会话、WS 和零交易副作用测试。从 `apps/web` 运行 `npm ci`、`npm run lint`、`npm run build`。仓库根用 `node --experimental-strip-types --test apps/web/tests/trendMacd.test.ts apps/web/tests/crosshairSync.test.ts` 检查相关既有行为。记录实际新增测试名、命令、退出码和隔离环境配置的方法，严禁把密码写进证据。
- 分别报告四个 R 项和所属批次 AC。未通过或未运行的必达检查留在同轮修复。外部阻塞先完成可独立验证部分，再保存 PARTIAL 或 BLOCKED 恢复点。本轮四项全部 PASS 才保存 `implementation-report.md` 为 COMPLETED，进入 `READY_FOR_REVIEW / IMPLEMENTING`，并将 next_action 交给独立 A。
- B 刷新本轮 phase、status、blocker、next_action、workspace.current_* 和实施报告指针，记录每个未提交文件的相对路径、归属和 SHA-256（删除记 DELETED）。历史、迭代、评审结论和下一轮指针由 A 更新。归档证据写入本批次 evidence 并脱敏。
- 同级剩余 AC-03 渲染预算和 AC-04 模板语义。A 独立验完全部 P0 才派 P1 的 AC-05 至 AC-12。G6 属可选 P2，由用户另选。当前四项均未实施，未开始计执行分。

## 实施者报告格式

首轮将以下完整骨架保存到本批次根目录，替换示例行并附可复核结果。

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
