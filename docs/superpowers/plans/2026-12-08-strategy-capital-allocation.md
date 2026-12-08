# 策略资金桶实施计划（2026-12-08）

> 设计：`specs/2026-12-08-strategy-capital-allocation-design.md` · 接口：`api/2026-12-08-strategy-capital-allocation-api.md`

## 0. 决策（已定）

| # | 决策 | 结论 |
| --- | --- | --- |
| D1 | 同标的跨策略持仓 | 账本隔离（桶内独立持仓） |
| D2 | 分配方式 | 固定金额，页面显示百分比 |
| D3 | 一个策略几个桶 | 同账户同策略唯一；跨账户允许 |
| D4 | 再平衡 | P0/P1 仅手动 |
| D5 | 存量数据 | 懒迁移 + 默认桶回填 |

## 1. P0 范围

> 目标：同一账户两个策略、资金隔离、分策略统计、账户汇总。

### P0a：资金桶数据与接口

| 任务 | 文件 | 验收 |
| --- | --- | --- |
| V47 迁移（表 + 3 张表 allocation_id + 默认桶回填） | `db/migration/V47__strategy_allocations.sql` | 迁移可重复执行（测试库从 V46 升级） |
| 实体 + 仓库 | `position/domain/StrategyAllocation.java`、`position/repo/StrategyAllocationRepository.java` | 编译通过 |
| 服务：列表/汇总/创建/调整/删除 | `position/service/StrategyAllocationService.java` | 校验：归属、资产类别、总额 ≤ 现金、唯一 |
| 控制器 | `position/api/StrategyAllocationController.java` | 对应 API 文档 5 个端点 |
| 订阅绑定桶 | `subscription` 执行配置校验 | `allocationPublicId` 与策略/账户一致 |

### P0b：执行按桶

| 任务 | 文件 | 验收 |
| --- | --- | --- |
| 计划/订单写 allocation_id | `PositionPlanService`、`SignalPlanPoller`、`PaperService` | 新计划/订单有桶 id |
| 计划按桶权益计算 | `SignalPlanPoller.buildPlanRequest` | 桶预算 4000 时风险按 4000 计算 |
| 持仓按桶隔离 | `positions` 唯一键改 `(allocation_id, instrument_id)`（V48） | 同标的两个桶各自一行 |
| 撮合按桶 | `runtime/python` matching / db | 桶 A 买入不影响桶 B 持仓 |
| 桶级风控 | 预检 | 桶用满不阻塞其它桶 |

### P0c：UI

| 页面 | 内容 |
| --- | --- |
| 模拟盘账户详情 | 「资金分配」卡片：账户现金 / 已分配 / 未分配；每桶一行（策略、分配、已用、可用、已实现、胜率）+ 调整/释放 |
| 策略详情执行面板 | 订阅执行改为选资金桶；无桶给「去分配资金」 |
| 提醒 | 拒绝原因带桶名 |

## 2. 验收脚本

`scripts/e2e/allocation_chain_check.py`：

1. 建账户 10000；建两个桶 A=3000、B=4000；`Σ=7000 ≤ 10000`；
2. 两个策略各自订阅绑定桶；
3. 各产生一条信号 → 两个计划、两个订单、两个持仓（互不合并）；
4. 桶 A 用满时桶 B 仍可下单；
5. 统计：两桶已实现/费用/胜率独立；账户汇总 = 两桶之和；
6. 默认桶回填：历史订单 `allocation_id` 非空。

## 3. 兼容与回滚

- `allocation_id` 全部可空；未绑定桶时回退账户级（P0 保留）；
- 回滚：停用新表读取 → 删除 V47/V48 列（保留表）→ 前端隐藏分配卡片；
- 迁移脚本只新增表/列，不删除既有数据。

## 4. 非目标

- 自动再平衡、跨账户调拨、桶间共享保证金、实盘桶级净额对冲。

## 5. 状态

| 阶段 | 状态 |
| --- | --- |
| 设计三件套 | ✅ 2026-12-08 |
| V47/V48/V49 迁移 + 实体/仓库 | ✅ 2026-12-08 |
| P0a 服务/控制器 | ✅（5 接口 + 校验） |
| P0b 执行按桶 | ✅（桶权益 + 桶金额 + 桶持仓 + 桶级风控） |
| P0c UI | ✅（资金分配卡片；执行面板待改选桶） |

## 6. 验收结果（2026-12-08）

`scripts/e2e/allocation_chain_check.py` 10/10 PASS（账户 alloc-e2e，两桶各 5000）：

```
[PASS] 分配总额 ≤ 账户现金: allocated=10000 cash=18571.43
[PASS] 每个桶都有 ACTIVE 订阅绑定: 2/2
[PASS] 每个桶都有已执行计划: executed={4: 1, 5: 1}
[PASS] 每个桶都有已成交订单: filled={4: 1, 5: 1}
[PASS] 持仓按资金桶隔离（多行）: rows=[(4, 0.22489092), (5, 0.2290426)]
[PASS] 同一标的由不同桶各持一行: ETHUSDT
[PASS] 桶级可用资金 ≥ 0: {4: 4285.7, 5: 4285.73}
```

截图：`E:\Work\trade-pulse-toolchain\tmp\evidence\allocation-two-buckets.png`
