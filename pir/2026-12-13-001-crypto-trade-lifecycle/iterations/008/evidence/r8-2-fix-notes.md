# R8-2 / F-09 修复记录：影子记录原因标签区分账户冻结 / 交易未开启

## 改动

- `apps/web/src/features/position/shadowLabels.ts`
  - 第 2 行：改为显式引入 `enumLabel`（`../../shared/enumLabels.ts`）与 `UiLang` 类型，供 Node 测试直接 import。
  - 第 20–21 行：新增 `ShadowHoldReason = 'ACCOUNT_FROZEN' | 'TRADE_NOT_RUNNING'`。
  - 第 23–27 行：新增 `SHADOW_HOLD_LABELS` 双语短标签。
  - 第 29–42 行：新增 `shadowHoldReason(reason, reasonDetail)`，仅在 `reason === 'MANUAL'` 时按 `reasonDetail` 关键词匹配「账户已冻结」/「交易未开启或已暂停」，其余返回 `null`。
  - 第 44–53 行：新增 `shadowReasonLabel(reason, reasonDetail, lang)`，命中暂停原因时返回短标签，否则回退原 `enumLabel(SHADOW_REASON_LABELS, ...)`。
- `apps/web/src/features/trades/components/TradeDetail.tsx`
  - 第 21–25 行：替换 import，引入 `shadowReasonLabel`，移除未再使用的 `SHADOW_REASON_LABELS`。
  - 第 578–582 行：「最近拦截」首行改用 `shadowReasonLabel(recentFlow.lastShadow.reason, recentFlow.lastShadow.reasonDetail, lang)`；`reasonDetail` 与时间行保持不变。
- `apps/web/src/features/position/components/ShadowOrdersPanel.tsx`
  - 第 6–10 行：替换 import，引入 `shadowReasonLabel`，移除未再使用的 `SHADOW_REASON_LABELS`。
  - 第 129 行：原因列改用 `shadowReasonLabel(order.reason, order.reasonDetail, lang)`（传入原始 `order.reasonDetail`，非截断后的展示副本）。
- 新增 `apps/web/tests/shadowReasonLabel.test.ts`（未包含在 `r8-2-diff.patch` 中，因为 `git diff` 不显示未跟踪文件）：覆盖冻结/未开启中英文、MANUAL 空详细与空白详细、AUTO_REJECTED 及其他枚举不变、未知原因回退原码、关键词仅对 MANUAL 生效、短标签双语非空。

## 最终标签文案

| 代码 | zh | en |
|---|---|---|
| `MANUAL` + 「账户已冻结」 | 账户冻结 | Account frozen |
| `MANUAL` + 「交易未开启或已暂停」 | 交易未开启或已暂停 | Trade not enabled or paused |
| `MANUAL` 无匹配详细（真实人工确认） | 等待人工确认 | Awaiting manual confirmation |

页面展示为：首行短标签（如「账户冻结」），下一行保留原 `reasonDetail`（如「账户已冻结，未自动执行」）。

## 验证

1. 在 `apps/web` 下运行：
   `node --experimental-strip-types --test tests/shadowReasonLabel.test.ts tests/shadowOrders.test.ts tests/enumLabels.test.ts tests/tradeFilters.test.ts tests/tradeFormat.test.ts tests/accountFilters.test.ts tests/positionMath.test.ts`
   结果：`# tests 128`、`# pass 128`、`# fail 0`（原六个文件 122 项 + 新文件 6 项）。
2. 在 `apps/web` 下运行 `./node_modules/.bin/tsc -b --pretty false`：退出码 0。
3. 在 `apps/web` 下运行 `./node_modules/.bin/eslint src/features/position/shadowLabels.ts src/features/trades/components/TradeDetail.tsx src/features/position/components/ShadowOrdersPanel.tsx`：退出码 0。
4. 从仓库根运行 `python3 -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/007/evidence/review-flow.py`：退出码 0，T1 仍显示「等待人工确认」，T2 两例首行显示「账户冻结」且不再出现「等待人工确认」。完整输出见 `r8-2-review-flow-after.txt`。

## 证据文件

- `r8-2-review-flow-after.txt`：复验脚本前后头部、逐字输出与 `EXIT=0`。
- `r8-2-diff.patch`：`git diff -- apps/web`（已跟踪的三个文件；新测试文件见上）。
- `r8-2-fix-notes.md`：本文件。
