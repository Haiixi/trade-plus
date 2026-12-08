# PAPER 全链路验收报告（2026-12-08）

> 目标：以同类产品为参照，诊断并修复 TradePulse「账户 ↔ 策略 ↔ 执行 ↔ 提醒 ↔ 持仓」的断点，端到端跑通一条 PAPER 链路，并给出可复现证据。

## 1. 结论

**链路已跑通**（默认账户限额，无测试夹具）：

```
策略订阅（绑定账户） → 信号 → 风控计划(EXECUTED) → AUTO 下单 → 撮合成交 → 持仓 → 提醒
```

自检脚本 `scripts/e2e/paper_chain_check.py` 8/8 PASS，退出码 0。

## 2. 环境

| 组件 | 地址 | 状态 |
| --- | --- | --- |
| PostgreSQL 17 | 127.0.0.1:5432 | ✅ |
| 后端 Spring Boot | 127.0.0.1:8080 | ✅ |
| Python runtime | 127.0.0.1:8091 | ✅ |
| 前端 Vite | 127.0.0.1:5173 | ✅ |
| execution engine worker | 进程内 | ✅ |

## 3. 参照产品与结论

| 产品 | 关键做法 | 对我们的启示 |
| --- | --- | --- |
| [3Commas](https://help.3commas.io/en/articles/3108945-dashboard-the-3commas-user-interface) | 先连交易所，建 bot 时必须选账户 | 账户是执行前置条件，绑定必须显式 |
| [OctoBot](https://oss.octobot.online/guides/strategies/getting-started) | profile 统一「交易所 + 策略 + 交易对 + 模拟/实盘」 | 一份配置表达完整执行上下文 |
| [Freqtrade](https://www.freqtrade.io/en/develop/exchanges/) | 一个进程一个 exchange + 策略，启动即校验 | 绑定关系要可校验、可失败提示 |
| [TradingView](https://www.volcengine.com/article/995943) | 策略/指标 → alert → 绑定 paper/broker | 提醒与执行同源 |

## 4. 诊断出的断点（按影响排序）

| # | 断点 | 根因 | 处理 |
| --- | --- | --- | --- |
| 1 | 账户与策略「关联不上」 | 执行配置实际挂在**订阅**上（`PUT /strategy-subscriptions/{id}/execution`），策略级接口返回 400；前端没有入口 | 修正认知 + 策略详情新增「执行账户（按标的绑定）」面板 |
| 2 | 账户侧看不到绑了哪些策略 | 只有策略→账户单向视图 | 账户页新增「账户 ↔ 策略绑定」总览 |
| 3 | 新账户 AUTO 永久失败 | 计划按周期档 2% 计风险，账户 LOW 限额 1%，预检必然 `RISK_LIMIT_BREACH` | 计划风险取 `min(周期档, 账户限额)` |
| 4 | 被拒原因不可见 | 只写计划备注/影子订单 | `ORDER_REJECTED` 告警进提醒中心，并带具体拦截项 |
| 5 | 平台策略无法执行 | 平台策略只读，必须先复制 | CTA 改为「复制并绑定账户」+ 绑定提示 |
| 6 | 信号缺 K 线静默跳过 | 仅 debug 日志 | 见「已知问题」 |

## 5. 代码改动（分支 `features/261205-cleanup-and-autotrade`）

| 提交 | 内容 |
| --- | --- |
| `2ac1fcd` | 策略详情「执行账户」面板（按订阅绑定账户、校验、空态引导） |
| `ef04729` | 账户页「账户 ↔ 策略绑定」反向总览 |
| `4661629` | 计划风险取周期档与账户限额较小值 |
| `efc0024` | 自动执行被拒写入提醒中心（ORDER_REJECTED） |
| `794446f` | 自检脚本以最近 EXECUTED 计划为准 |
| `28ba521` `1aaaf66` | 拦截提示带具体检查项（盈亏比等）+ 中文名映射 |
| `98d1fc7` | 平台策略 CTA「复制并绑定账户」+ 提示 |
| `4900af1` | PAPER 链路自检脚本 |

## 6. 验收证据

### 6.1 自检脚本输出（8/8 PASS）

```
[PASS] 账户存在且为 PAPER: e2e-account cash=4308.91
[PASS] 订阅已绑定该账户（PAPER）: BINANCE:SPOT:ETHUSDT 1h
[PASS] 信号已生成计划并执行: plan=12 status=EXECUTED mode=PAPER
[PASS] 生成 PAPER 订单: order=4 BUY 1.25475 @3192.44 status=FILLED
[PASS] 订单已成交: status=FILLED
[PASS] 订单由 AUTO 自动下单: auto_executed=True
[PASS] 持仓已建立: qty=1.78523993 avg=3187.85
[PASS] 提醒事件已落库: alert_events=17
```

复现：

```bash
PG_DSN='host=127.0.0.1 port=5432 dbname=tradepulse user=tradepulse password=tradepulse' \
python scripts/e2e/paper_chain_check.py
```

### 6.2 截图

| 文件 | 内容 |
| --- | --- |
| `E:\Work\trade-pulse-toolchain\tmp\evidence\strategy-execution.png` | 策略详情执行账户面板（已绑定 e2e-account） |
| `E:\Work\trade-pulse-toolchain\tmp\evidence\paper-chain.png` | 模拟盘持仓/订单（成交累积、自动执行徽标） |
| `E:\Work\trade-pulse-toolchain\tmp\evidence\account-links.png` | 账户页「账户 ↔ 策略绑定」总览 |
| `E:\Work\trade-pulse-toolchain\tmp\evidence\alerts-reject.png` | 提醒中心「自动执行被拒」事件 |
| `E:\Work\trade-pulse-toolchain\tmp\evidence\platform-cta.png` | 平台策略「复制并绑定账户」 |

### 6.3 关键接口返回

```
PUT /api/v1/strategy-subscriptions/{id}/execution
→ {"mode":"PAPER","accountPublicId":"ed39f911-…","qty":"1"}

策略详情 GET /api/v1/strategies/{id}
→ execution.mode=OFF（策略级），subscriptions[0].execution.mode=PAPER（真正生效）

计划拒绝（示例）
→ 自动执行被拒：计划存在拦截项，不能执行：盈亏比 1.4781 < 2.0（短线）
```

## 7. 已知问题与后续

| # | 问题 | 影响 | 状态 |
| --- | --- | --- | --- |
| 1 | 止损过宽时「计划金额太小，无法执行」提示不友好 | 新手困惑 | 待优化 |
| 2 | 信号 `bar_time` 与 K 线 `open_time` 不一致时静默跳过 | 排查困难 | 待加告警/诊断 |
| 3 | `SignalPlanPoller.java` 等历史文件存在中文日志编码损坏（GBK 乱码） | 日志可读性 | 待单独修复 |
| 4 | 企业微信渠道下线未落代码（仅需求文档） | 冗余入口仍在 | 待排期（§15.7 R3） |
| 5 | 深币仅有连接配置，无下单适配器 | 无法实盘 | M6 独立里程碑 |
| 6 | UI 空态/状态色/跨页跳转尚未统一 | 观感 | 待 UX 收尾 |

## 8. 复现步骤（从零）

1. 启动 PG、后端（8080）、Python runtime（8091）、前端（5173）、execution worker；
2. 登录后创建 PAPER 账户；
3. 复制平台策略为「我的策略」；
4. 在「模拟盘 → 策略订阅」创建订阅（标的 + 周期）；
5. 在策略详情「执行账户」绑定账户 + PAPER；
6. 在执行模式里把账户+标的设为 AUTO（需 acknowledgedRisk）；
7. 产生一条信号（bar_time 与 K 线 open_time 一致）；
8. 观察计划 EXECUTED、订单 FILLED、持仓建立、提醒事件产生；
9. 运行 `scripts/e2e/paper_chain_check.py` 验证。
