# 工作流 B 进度（平台产品线）

> 合并记录：2026-12-11 将另一人 Track B 工作树（`wip/other-track-b-20261211`）与本分支合并。
>
> 分支：`features/261211-track-b-platform-local`（基于 `5eef0b7`，已合并 Track A）
>
> 2026-12-12 合并：`features/261211-track-b-platform`（`f94de78`）并入本分支，合并结果在 `merge/track-ab-20261212`
>
> 范围来源：`docs/references/requirements/2026-12-11-parallel-workstreams.md` 第 1.2、5 节；需求条目见 `docs/references/requirements/2026-12-11-master-unfinished-requirements.md`

## 另一人 B 已完成（原批次）

| 需求 | 内容 | 状态 |
| --- | --- | --- |
| B10 | 区域 API + 图表读取后端 zones | 已实现并验收 |
| B36 | 图表优先读后端 zones，本地研究层仅预览 | 已实现并验收 |
| B38 | 区域面板：状态、锚点、有效期倒计时、失效价 | 已实现并验收 |
| B37 | 图上显示后端 signal 箭头，hover 展示 thesis | 已实现并验收 |
| A09 | `risk_states_pkey` 并发创建冲突 | 已修复并验收 |
| A02 | 账户手续费率（仅用于估算） | 前后端已实现并验收 |
| A08 | 加密货币最小下单量 / 步长元数据 | 已实现并验收 |
| F01 | CI（后端 / 前端 / Python） | 已实现 |
| F02 | Docker / Testcontainers 集成测试 | 全量后端 994 个用例通过（2026-12-12，合并分支，0 跳过） |
| A12 | 模拟盘做空 / 杠杆 | 已全部实现并验收（2026-12-12）：迁移 V58/V59、撮合引擎保证金与空头记账、强平扫描、Java 订单语义与计划链路、两类提醒、前端下单与持仓展示；四项产品口径待用户确认 |

## 本分支新增（合并后）

| 需求 | 内容 | 证据 |
| --- | --- | --- |
| B39 | 计划卡显示 stop_source、区域 id、风险金额、手数推导 | `PositionPage.tsx`、`PlanViews` |
| B30 | `permission_states` 状态机 + 可观测 | V60、`PermissionStateService`、`/api/v1/permission-states` |
| B31 | `MTF_PERMISSION` 权限闸门（预检 + 人工/自动执行复核） | `PermissionGate`、`SignalPlanPoller`、`PositionPlanService` |
| B32 | 权限影响仓位：0 拒单、0.5 半仓、计划权限快照 | `SignalPlanPoller.buildPlanRequest` |
| B33 | `PERMISSION_CHANGED` / `DIRECTION_VETOED` / `REVERSAL_WATCH` 提醒 | `PermissionStateService` |
| B22 | 反向信号 PAPER 先平旧仓，新计划停 DRAFT 等人工确认 | `SignalPlanPoller.closeOppositeLong` |
| B25 | 止损后 3 根冷却，禁止反向开仓 | `SignalPlanPoller.reversalCooldownRejection` |
| B26 | MTF 冲突拒单 + `MTF_CONFLICT` 提醒 | `SignalPlanPoller.publishMtfConflict` |
| B34 | 策略角色 TREND / STRUCTURE / TREND_STRUCTURE | V61、`PlatformStrategySeeder`、策略 UI |
| B35 | 策略组 + EXECUTION/MTF/HTF 周期绑定与唯一校验；平台 TREND_SMC 三槽 15m/1h/4h + 组 API | V61、`StrategyService`、`StrategyGroupService`、`PlatformStrategySeeder` |
| B41 | 回测指标：信号数、平均 R、期望值、拒单率、利润因子 | V62、`backtest/db.py`、回测面板 |
| B42 | 三组对照：平台 seed + `POST /api/v1/backtests/compare` + 回测面板对照表 | `PlatformStrategySeeder`、`BacktestService.createComparison`、`BacktestPanel` |
| B15 | 止损距离超过 `max_stop_pct` 放弃信号 | `SignalPlanPoller` → `STOP_TOO_WIDE` |
| B14 | tickSize 交易所回填 | `CryptoExchangeInfoClient` 解析 Binance/OKX 现货+永续 `tickSize`，`InstrumentTradingFilterService` 回填 |
| B20 | 订单/提醒追溯计划/信号/区域 | `AlertEventDetailService` 按 `plan-<publicId>` 回查 |
| B35 | 三周期组三槽完整 | 平台 `TREND_SMC` 15m/1h/4h，`/api/v1/strategy-groups` 可观测 |
| B42 | 三组对照 | `/api/v1/backtests/compare` + 回测面板对照表；生产三组任务均成功 |
| B44/B45 | `pure_trend.py` / `pure_smc.py` 可执行基线 | `platform-scripts/` |
| B46/B47 | P0 同 bar 重放 + 8 组手算用例 | `test_p0_acceptance.py`、`test_hand_calculations.py` |
| C33/A09 | `risk_states` 并发初始化统一使用 `ON CONFLICT` | `RiskStateRepository`、`RiskStateConcurrencyTest` |
| F01 | GitHub Actions 三端流水线（保留另一人的 `scripts/ci.sh`） | `.github/workflows/ci.yml`、`scripts/ci.sh` |
| F11 | 信号计划指标 `tradepulse.signal.plan{outcome,reason}` + metrics 端点 | `SignalPlanPoller`、`application.yml` |

## 验证

- Java `test-compile`：通过。
- 前端 `tsc -b`：通过。
- 前端单测：`438` 个，`437 passed, 1 skipped`（合并另一人 B 后）。
- Python：`662 passed, 6 skipped`。
- 合并后定向后端测试：`PositionPlanServiceTest`、`SignalPlanPollerTest`、`RiskStateConcurrencyTest`、`UserSignalsApiTest`、`PaperOrderSemanticsApiTest`、`PaperPositionDirectionApiTest` 共 86 个用例通过。
- 合并后全量后端测试在服务器跑到 99 个测试类、0 失败；剩余用例因测试环境真实飞书 webhook 超时反复阻塞而中止（非代码断言失败），关键 86 用例已定向通过。
- Flyway 在 Testcontainers 中验证 62 个迁移（V1-V62）全部通过。

### 2026-12-12 合并后验证（`merge/track-ab-20261212`）

- 合并结果后端全量 994 个用例全部通过（0 失败、0 错误、0 跳过），含引擎契约测试。
- 合并时发现基线自带的 14 个失败（B15 止损上限、B14 永续规则同步改了行为但测试未更新；在纯基线 `6f0225c` 上同样失败），已在 `09451ef` 更新测试并补测；合并本身没有引入新失败。
- Python：747 通过、20 跳过。前端：lint 0 错误、构建通过、单测 438 项（437 通过、1 跳过）。

## 生产测试部署（2026-12-12）

- 合并分支 `features/261211-track-b-platform-local`（`9069a54`）部署到 `117.72.111.152`。
- Flyway 从 V54 顺序执行到 V62，8 个迁移全部成功；`/actuator/health` 返回 `UP`。
- 平台策略 seed 已生效：`PURE_TREND_BASELINE`=TREND、`PURE_SMC_BASELINE`=STRUCTURE、`TREND_SMC_COMBO`=TREND_STRUCTURE。
- 浏览器实测：
  - 入场权限条显示 `趋势 + SMC 联动策略副本 · 多空半仓 · 仓位 x0.5`；
  - 区域面板显示订单块状态/区间/锚点/倒计时/失效价；
  - 图表显示后端 BUY 箭头，悬停显示 thesis（执行/HTF 趋势、触发结构、区域类型/状态）；
  - 计划卡显示「止损来源: 区域」、风险金额 200.0 (0.95%)、`4.22163588 × 22.5 (1.19%)`。
- 回测 API 实测新指标：`signalCount=1`、`skippedSignals=1`、`rejectionRate=1`、`averageR/expectancy/totalR/profitFactor/closedPnls` 均返回。
- B42 生产实测：`POST /api/v1/backtests/compare` 创建三组任务，纯趋势/纯 SMC/趋势+SMC 均 `SUCCEEDED` 并返回完整指标。
- B35 生产实测：`TREND_SMC` 组 `complete=true`，执行/MTF/HTF 三槽分别为 15m/1h/4h。
- B14：Binance/OKX 直连在当前服务器被重置，BTC/ETH SWAP 的 `tick_size` 已按交易所已知值临时回填；代码路径已支持现货+永续自动同步，配置代理后可自动覆盖。
- 验证用 zone/signal/permission/plan/backtest 数据已清理。
- 因服务器原工作树仍有另一人未提交的 A12 修改，部署使用独立克隆 `/root/workspace/projects/trade-pulse-deploy`；`tradepulse-web-merged.service` 与原 Python 服务的 deploy-clone drop-in 指向该克隆，原工作树未被覆盖。

## 未完成 / 阻塞

| 项 | 状态 | 原因 |
| --- | --- | --- |
| B35 三周期联合调度 | ◐ | 数据模型与唯一校验已落库；运行侧尚未按组自动调度 EXECUTION/MTF/HTF |
| A12 四项产品口径 | ◐ | 逐仓、多空并存、强平规则、适用范围仍是待用户确认的规划假设，实现按默认取值落地 |
| B48 / C25 / C28 / C29 LIVE | ❌ | 缺深币 API 凭据 / 测试网；LIVE 仍只记影子（B 段唯一未完成项） |
| A01 实盘开启前置阶梯校验 | 按文档延后 | 需产品确认 |
| C02-C08 流动性/时段闸门 | ❌ | 缺成交额/价差/深度/交易日历数据源 |
| F03 备份/扩容 | ❌ | DB 约 56 GB，磁盘剩约 7.3 GB |

## 迁移顺序（合并后）

1. V55 `instruments.tick_size`（Track A）
2. V56 `account_fee_rate`
3. V57 `instrument_trading_filters`
4. V58 `orders_direction_margin`
5. V59 `positions_margin`
6. V60 `permission_states`
7. V61 `strategy_roles`
8. V62 `backtest_metrics`

V56-V59 来自另一人 B 工作树，V60-V62 是本分支从 V56-V58 顺序后移，避免 Flyway 版本冲突。
