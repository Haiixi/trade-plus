# Track B 平台侧进度（2026-12-11）

分支：`features/261211-track-b-platform-local`（从 `5eef0b7` 创建）
集成：已合并 `origin/features/261211-track-a-python-quant`（共享分析核心、权限矩阵、纯趋势/SMC、回测指标）

## 已完成

| 任务 | 结果 | 证据 |
| --- | --- | --- |
| B36 图表读后端 zones | `/api/v1/zones` 按标的+周期读取，合并进图表对象层 | `backendOverlays.ts`、`MarketAnalysisPage.tsx` |
| B37 后端 signal 箭头 + thesis | 新增 `/api/v1/signals` 跨策略查询；箭头 + 悬停 legend 展示 `payload.thesis` | `ChartSignalController`、`CandleChart.tsx` |
| B38 区域面板 | 状态、锚点、有效期倒计时、失效价，30 秒轮询 | `MarketZonePanel.tsx` |
| B39 计划卡止损来源 | `stop_source`、区域 id、风险金额、`qty × stopDistance` 推导 | `PositionPage.tsx`、`PlanViews` |
| B30 权限状态机 | V56 `permission_states`（当前/上一状态、迁移次数、仓位乘数） | `PermissionState`、`PermissionStateService` |
| B31 MTF_PERMISSION 闸门 | 预检 + 人工/自动执行前复核；旧信号 `permission==null` 放行 | `PermissionGate`、`SignalPlanPoller`、`PositionPlanService` |
| B32 权限影响仓位 | `sizeMultiplier=0` 拒单，0.5 半仓乘到 `planRisk`；计划保存权限快照 | `SignalPlanPoller.buildPlanRequest` |
| B33 权限提醒 | `PERMISSION_CHANGED` / `DIRECTION_VETOED` / `REVERSAL_WATCH` | `PermissionStateService` |
| B34 策略角色 | V57 `strategy_role`；纯趋势/纯 SMC/融合 seed + API/UI 标签 | `Strategy`、`PlatformStrategySeeder`、`StrategiesPage` |
| B35 多周期绑定 | V57 `strategy_group` + `timeframe_role`，同组同角色唯一校验 | `StrategyService`、`StrategyRepository` |
| B22 反向信号 | PAPER 多头反向先平旧仓，新计划停在 DRAFT 等人工确认 | `SignalPlanPoller.closeOppositeLong` |
| B25 止损冷却 | 最近 STOP 影子后 3 根内拒绝反向开仓 | `SignalPlanPoller.reversalCooldownRejection` |
| B26 MTF 冲突提醒 | 拒单 `MTF_CONFLICT` + 提醒事件 | `SignalPlanPoller.publishMtfConflict` |
| B41 回测指标 | V58 列 + Python 写入 + API + 面板（信号数/平均 R/期望值/拒单率/利润因子） | `V58__backtest_metrics.sql`、`backtest/db.py` |
| B42 对照基线 | 平台 seed 纯趋势 / 纯 SMC / 融合；三组报告已合并 | `PlatformStrategySeeder`、`docs/references/backtest/2026-12-11-track-a-three-way.md` |
| B44/B45 | `pure_trend.py` / `pure_smc.py` 可执行平台策略 | `platform-scripts/` |
| B46/B47 | P0 同 bar 重放 + 8 组手算用例 | `test_p0_acceptance.py`、`test_hand_calculations.py` |
| CI | Java / Web / Python 三端流水线 | `.github/workflows/ci.yml` |

## 验证

- Java `test-compile`：通过。
- 前端 `tsc -b`：通过。
- 前端单测：`389` 个，`388 passed, 1 skipped`。
- Python：`662 passed, 6 skipped`（`pytest -q`）。
- 本机无 Docker，Spring/Testcontainers 集成测试未实际执行；CI 配置可在有 Docker 的 runner 执行。

## 未完成 / 阻塞

| 项 | 状态 | 原因 |
| --- | --- | --- |
| B35 三周期联合调度 | ◐ | 数据模型与唯一校验已落库；运行侧尚未按组自动调度 EXECUTION/MTF/HTF |
| B48 / C25 / C28 / C29 LIVE | ❌ | 缺深币 API 凭据 / 测试网；LIVE 仍只记影子 |
| A01 实盘开启前置阶梯校验 | 按文档延后 | 需产品确认 |
| C02-C08 流动性/时段闸门 | ❌ | 缺成交额/价差/深度/交易日历数据源 |
| F02 集成测试 | ❌ | 本机无 Docker |
| F03 备份/扩容 | ❌ | DB 约 56 GB，磁盘剩约 7.3 GB |
| 生产部署 | 阻塞 | 服务器 `117.72.111.152` 仅开放 publickey/password，本机无可用密钥/密码 |

## 生产部署前置

1. 确认 Track A 的 V55（`instruments.tick_size`）与 Track B 的 V56/V57/V58 顺序执行。
2. 重点验证：V56 建表、V57 加列/约束、V58 加列；均无数据回填。
3. 部署后验证：图表 zones/信号、权限条、计划 stop_source、回测新指标、平台纯趋势/纯 SMC seed。
