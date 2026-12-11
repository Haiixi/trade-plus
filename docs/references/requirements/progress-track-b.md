# AB 合并分支进度（仅我们自己的 A + B）

> 分支：`features/261212-track-ab-merge-own`
>
> 基线：`5e82d73`（我的 Track B + 已合并 Track A，未包含另一人的 B）
>
> 用途：只合并我们自己的 Track A 与 Track B；另一人的 B 保留在原分支/快照分支，不进入本分支。

## 包含范围

- Track A：共享趋势/SMC 核心、zones、权限矩阵、纯趋势/纯 SMC 基线、回测指标、P0/手算用例
- 我的 Track B：
  - B22/B25/B26 信号/计划/执行链路
  - B30–B35 权限状态机、MTF 闸门、仓位乘数、提醒、策略角色/三周期组
  - B36–B39 图表区域/信号、区域面板、计划卡
  - B41 回测指标落库/API/UI
  - B44/B45 纯趋势/纯 SMC 平台基线
- 本分支额外 cherry-pick 的我们自己的后补提交：
  - B15 止损上限
  - B20 提醒追溯计划/信号/区域
  - B35 平台 `TREND_SMC` 三周期槽位
  - B42 三组对照回测 API + UI
  - 图表事件标题去重修复

## 明确不包含

- 另一人的 Track B 工作树/分支内容：
  - 账户手续费率、交易过滤、模拟盘保证金/空头、A12 估值与强平
  - 对方的图表区域/信号前端实现
- 因此本分支不会出现 `V56__account_fee_rate.sql`、`V57__instrument_trading_filters.sql`、`V58__orders_direction_margin.sql`、`V59__positions_margin.sql` 等另一人迁移。

## 验证

- Java `test-compile`：通过
- 前端 `tsc -b`：通过
- 前端单测：`389` 个，`388 passed, 1 skipped`
- Python：`662 passed, 6 skipped`（基线已包含 Track A）

## 剩余

- B14：tickSize 通道/区域缓冲公式已在 Track A/B 侧，但交易所 tick 自动回填依赖另一人的交易过滤模块，未纳入本分支，保持 ◐
- B22：当前仅多头反向自动平仓路径，空头老仓自动平仓仍为 ◐
- B48：LIVE 实盘自动下单依赖深币凭据/测试网，仍 ❌
