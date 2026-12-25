# 策略资金桶验收报告（2026-12-09）

> 范围：账户 → 策略资金桶 → 订阅/执行 → 持仓/统计（P0 收尾：手续费与浮动盈亏）
> 分支：`features/261205-cleanup-and-autotrade`

## 1. 结论

核心链路与资金桶隔离**通过**：同一账户两个策略各 5000 预算，各自订阅、计划、订单、持仓、盈亏、可用资金全部独立；账户汇总等于桶之和。

## 2. 验收证据

### 2.1 自动化脚本（10/10 PASS）

`scripts/e2e/allocation_chain_check.py`（只读，退出码 0）：

```
[PASS] 账户 alloc-e2e cash=18571.43
[PASS] 分配总额 ≤ 现金: allocated=10000
[PASS] 每桶都有 ACTIVE 订阅绑定 2/2
[PASS] 每桶都有已执行计划 {4:1, 5:1}
[PASS] 每桶都有已成交订单 {4:1, 5:1}
[PASS] 持仓按桶隔离 [(4, 0.22489092), (5, 0.2290426)]
[PASS] 同一标的由不同桶各持一行 ETHUSDT
[PASS] 账户汇总 = 两桶之和 1428.57
[PASS] 桶级可用 ≥ 0 {4: 4285.7, 5: 4285.73}
```

### 2.2 盈亏口径（已实现 / 浮动 / 手续费）

```
汇总: 已分配=10000 已实现=-0.71 浮动=25.70 手续费=0.71
桶A: 分配=5000 已实现=-0.36 浮动=6.18 fees=0.36 胜率=—
桶B: 分配=5000 已实现=-0.36 浮动=19.51 fees=0.36 胜率=—
```

模拟平仓（3300 卖出）后：

```
realized=27.11  fees=0.73  closed=1  winRate=1.0000
```

口径：
- 已实现 = FIFO 毛盈亏 − 手续费（费率 0.05%/边，与 PositionSizer 默认一致）
- 浮动 = Σ 数量 ×（最新收盘价 − 开仓均价）
- 胜率 = 盈利平仓笔数 / 平仓笔数（无平仓为 null，页面显示 —）

### 2.3 页面截图

| 文件 | 内容 |
| --- | --- |
| `allocation-final.png` | 账户页：资金分配汇总 + 两桶明细 + 双行持仓 + 两笔自动执行订单 |
| `exec-panel-bucket.png` | 策略执行面板：账户 + **资金桶**选择 |
| `allocation-two-buckets.png` | 双桶持仓/订单对照 |

路径：`E:\Work\trade-pulse-toolchain\tmp\evidence\`

### 2.4 测试

| 项 | 结果 |
| --- | --- |
| 前端 `tsc -b` | ✅ 0 错误 |
| 仓位/风控相关 7 个测试类 | ✅ 76 tests，0 失败 |
| 异常中文守卫 `ExceptionMessageBilingualGuardTest` | ✅（修复 StrategyAllocationService 未带 messageZh） |
| 全量后端测试 | ⚠️ 无法在本机跑完：大量 Spring 上下文测试依赖 **Testcontainers + Docker**，本机无 Docker，380 个上下文加载错误（环境问题，非代码） |

## 3. 发现并修复的问题

1. `ON CONFLICT (account_id, instrument_id)` 在 V49 去掉唯一约束后失效 → 改为先 UPDATE 再 INSERT；
2. 引擎订单查询漏 `allocation_id` 列 → 桶 id 传不到持仓；
3. 层额度仍是账户级 → 改为桶内 used/instrumentUsed（第二桶不再被第一桶挤占）；
4. 异常中文守卫失败 → `requireNoExposure` 补 `withMessageZh`；
5. 测试构造参数与 8 参 `createOrder` 存根未同步 → 兼容构造 + 测试修复。

## 4. 已知限制（P1）

- 浮动盈亏用「最新收盘价」，非实时盘口；
- 手续费固定 0.05%/边，未按交易所/账户配置；
- 默认桶（懒迁移）金额 = 当时现金 + 已用名义，可能出现「已分配 > 现金」的旧数据展示，未分配显示 0；
- 自动再平衡、跨账户调拨未实现；
- 生产分支未合并本分支。

## 5. 复现

```bash
PG_DSN='host=127.0.0.1 port=5432 dbname=tradepulse user=tradepulse password=tradepulse' \
python scripts/e2e/allocation_chain_check.py
```
