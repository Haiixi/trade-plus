# 工作流 B 进度（平台产品线）

> 批次：`pir/2026-12-11-001-track-b-round1/`
>
> 日期：2026-12-11
>
> 分支：`features/261211-track-b-platform`
>
> 基线：`5eef0b7284258f4f2e90dd054814785f577da555`
>
> 范围来源：`docs/references/requirements/2026-12-11-parallel-workstreams.md` 第 1.2、5 节；需求条目见 `docs/references/requirements/2026-12-11-master-unfinished-requirements.md`

本文件只记录工作流 B 的进度。按零冲突规则，需求总文档与并行工作流文档不直接修改；A 线进度按约定写入 `progress-track-a.md`，合并后统一更新需求总文档。

## 第一轮及后续轮次

| 需求 | 内容 | 所属轮次 | 状态 |
| --- | --- | --- | --- |
| B10 | 区域 API 已具备，图表读取后端 zones | 第 1 轮 | 已实现，主会话验收通过 |
| B36 | 图表优先读取后端 zones，本地研究层仅预览 | 第 1 轮 | 已实现，主会话验收通过 |
| B38 | 区域面板：状态、锚点、有效期倒计时、失效价 | 第 1 轮 | 已实现，主会话验收通过 |
| B37 | 图上显示后端 signal 箭头，hover 展示 thesis | 第 2 轮 | 已实现，主会话验收通过 |
| A09 | `risk_states_pkey` 并发创建冲突 | 第 3 轮 | 已修复并验收通过 |
| A02 | 账户手续费率（仅用于估算） | 第 3 轮 | 前后端均已实现并验收通过 |
| A08 | 加密货币最小下单量 / 步长元数据 | 第 3 轮 | 已实现并验收通过 |
| F01 | CI（后端 / 前端 / Python） | 第 4 轮 | 已实现 |
| F02 | Docker / Testcontainers 集成测试实际执行 | 第 4 轮 | 已实现；全量后端测试实跑 914 个用例全部通过 |
| A12 | 模拟盘真正支持做空与杠杆（2026-12-11 口径变更） | 另立批次 | 已实现，主会话验收通过（2026-12-12）；四项产品口径待用户确认 |

## 口径调整（2026-12-11）

用户确认：A02 为账户级单一费率、只用于估算；A08 只对加密现货检查、取不到交易规则时跳过、沿用现有拒绝码；CI 按仓库内脚本，不接托管流水线。

A12 原口径是「模拟盘不支持做空 / 杠杆，做限制显式化」，用户决定改为真正支持做空和杠杆，已移出本批次、另立批次先出设计。

因此本批次由 5 轮调整为 4 轮：第 1 轮 B10/B36/B38，第 2 轮 B37，第 3 轮 A09/A02/A08，第 4 轮 F01/F02。

## A09 修复记录

新建账户时，持仓监控任务与下单请求可能同时首次创建风控状态行，原实现「先查再插」会撞 `risk_states_pkey`。已修复：

- `RiskStateRepository.insertIfAbsent`：原生 `INSERT … ON CONFLICT (account_id) DO NOTHING`；
- `RiskStateService.stateOf` 与 `AccountRiskTracker.observe` 两个入口都改为「插入忽略冲突 + 重读」；
- 并发测试 `RiskStateConcurrencyTest`（`stateOf` 与 `observe` 各 10 轮双线程首触）通过。

状态：已修复并验收通过。

## A12 进展（另立批次）

- 已实现并验收通过：设计与接口文档；迁移 V58、V59 与实体字段；撮合引擎的保证金、空头记账与强平扫描（含未迁移库的兼容路径）；Java 订单语义、估值、平仓与计划链路（反向信号只平不开）；两类提醒（已强平、逼近强平）；前端下单与持仓展示。
- 验证：后端全量 982 个用例全部通过（含引擎契约测试）；Python 全量 722 通过、20 跳过；前端 lint 与构建通过，单测 438 项（437 通过、1 跳过）；模拟盘页面浏览器端到端 52 项通过。
- 实施记录：`docs/superpowers/plans/2026-12-11-paper-margin-short-leverage.md`（设计与接口文档见 `README.md` 第 7 节）。
- 四项产品口径（保证金模式、多空并存、强平规则、适用范围）仍待用户确认，当前按规划假设实施。

## F01 / F02 产物

- 仓库内 CI 入口 `scripts/ci.sh`：`backend`（`mvn -pl tradepulse-bootstrap test`）、`frontend`（lint / build / node 单测）、`python`（pytest）三段，可按段执行，任一段失败立即非零退出。
- 测试上下文缓存上限固化：`tradepulse-bootstrap/src/test/resources/spring.properties` 设置 `spring.test.context.cache.maxSize=8`。
- 全量后端测试实跑 914 个用例全部通过（0 失败 0 错误，构建成功）。

## 评审方式调整（2026-12-11）

评审方式已改为「主会话规划、子智能体实施、主会话评审」，不再走外部评审流程；`pir/` 目录下的两份批次记录保留为历史记录，不再更新。

## 本轮产物

- 设计与接口：`docs/superpowers/specs/2026-12-11-market-zones-chart-design.md`、`docs/superpowers/api/2026-12-11-market-zones-chart-api.md`。
- 实施计划：`docs/superpowers/plans/2026-12-11-market-zones-chart.md`。
- 代码与测试：`apps/web/src/features/markets/` 下的区域客户端、模型、取数 hook、面板组件与样式；`apps/web/tests/marketZoneModel.test.ts`、`apps/web/tests/browser/market-zones.e2e.mjs`。
- B37 设计与接口：`docs/superpowers/specs/2026-12-11-market-signals-chart-design.md`、`docs/superpowers/api/2026-12-11-market-signals-chart-api.md`；实施计划：`docs/superpowers/plans/2026-12-11-market-signals-chart.md`。
- A02 设计与接口：`docs/superpowers/specs/2026-12-11-account-fee-rate-design.md`、`docs/superpowers/api/2026-12-11-account-fee-rate-api.md`；实施计划：`docs/superpowers/plans/2026-12-11-account-fee-rate.md`。
- A08 设计与接口：`docs/superpowers/specs/2026-12-11-instrument-trading-filters-design.md`、`docs/superpowers/api/2026-12-11-instrument-trading-filters-api.md`；实施计划：`docs/superpowers/plans/2026-12-11-instrument-trading-filters.md`。
- 需求入口：`README.md` 第 7 节已加入各阶段三份文档的链接。
- 实施报告与证据：`pir/2026-12-11-001-track-b-round1/`（历史记录，不再更新）。
