Prompt status: READY

# 第 5 轮缺陷修复 · 已接收的信号写入失败后重试

你是批次 `2026-12-13-001-crypto-trade-lifecycle` 第 5 轮实施者 B，任务根为当前仓库 `.`，批次目录 `pir/2026-12-13-001-crypto-trade-lifecycle/`。PIR 自行规划，沿用 2.3.0 人工核验。来源为第 4 轮 `iterations/004/review-report.md`，结论 CHANGES_REQUESTED。目标是让用户从账户、指标、策略和新建交易正常入口启停数字货币交易，核验模拟成交并接通经对账验证的实盘。AC-1、AC-3 已通过，批次 2/7，P0 为 2/4。第 4 轮关闭 F-02 和 F-06。

## 接手条件及基线

编辑前读项目规则、state.yaml、plan.md、首轮派工、历轮实施与评审报告。核对任务、轮次、来源结论、活动指针 `artifacts.repair_prompt: iterations/005/repair-prompt.md`、首行 READY 和正文。原始与本轮派工基线同为 `features/261213-trend-smc-full-chain` 的 `be198625602b82572dfd27949afd4f08a233f338`。核对第 4 轮实施报告 16 个已有未提交文件。该表第 37 行误录，`scripts/e2e/paper_lifecycle_check.py` 采用 A 实测且与第 3 轮相同的 SHA-256 `128ba15d9542f656335982277b6c2a3fe0cb53d54f19e4d6affebbc25202e0bc`，其余 15 个按原表。保留之前的成果。

从 ITERATING / CHANGES_REQUESTED 接手，确认后先切 IMPLEMENTING / IMPLEMENTING，再动手。同轮按检查点和 next_action 恢复。旧轮、错批、已替换、已送审、评审中或已批准时只读返回当前进度。有效派工出现不可解释差异时保留阶段、轮次、报告指针，置 BLOCKED 并记录原因和解除条件。尚未开工时报告指针保持 null。仅在指定 B 恢复且确认解除后接续。

允许 `runtime/python/`、`scripts/e2e/` 及必要的 `tradepulse-bootstrap/`、`apps/web/`、`docs/superpowers/specs/`、`docs/superpowers/api/` 内直接相关行为与回归。排除三个 gui-test-screenshots、gui-test-screenshots-r2、gui-test-screenshots-r11 目录、其他批次、外部 chart_compute.py 及在用 target jar。使用隔离构建、独立 PostgreSQL、正常业务 API、签名行情和 PAPER 测试资产，保留用户服务、现有隔离资源、风控、最小权限、默认 plan 和实盘影子语义。凭据走环境注入，证据脱敏。

## 本轮必达项

交付优先级 P0，步骤 2 修复 1 项，计划内新交付 0 项。仓库根执行以下入口。

```bash
runtime/python/.venv/bin/python -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/004/evidence/review-first-write.py
runtime/python/.venv/bin/python -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/003/evidence/review-sweep.py
```

| 必达项 | 输入和现象 | 关闭条件 |
|---|---|---|
| R5-1 / F-05 / AC-2 | 五根 5m 收盘 13、13、13、9、14。第 4 根 SELL 提交前失败一次。增量与先补扫均恢复，首次通知 4 失败后先到 5，以及先到 5 再收到迟到的 4 且写失败，两组补扫两次均零行。 | 四组均由正常通知与周期补扫恢复第 4 根唯一 SELL，成功清除待重试记录。双策略各一条，重送无重复，游标正常推进，第 6 根与顺序计算一致。失败恢复保留预热无信号写入、标的隔离及已通过的重试边界。 |

连续返修诊断从应用调度开始。窗口截止、前驱重建、同事件立即重算和已有游标后的顺序缺口已在前轮通过。对照空游标、较早游标、较晚游标的异常登记、补扫所选时间、写入结果和游标。若异常未登记或时间落在查询下界之前，保留实际接收过且失败的正式事件并使其可独立重试。若已再次选中而零行，再查执行器缓存、事务和唯一键。避免把预热输出写成正式信号。用现有替身与隔离 PG 核实实际持久化结果，保留同一失败重复发生、通知和补扫交错时的证据。

## 回归和送审

复跑前四轮复现、策略时点、角色、游标及受影响的执行测试。AC-2 恢复须保留 SMA 第 3/5 根为 11/13、无前视与迟到正例。回归 AC-1 归属和启用、AC-3 旧行情零单、新鲜上穿一单、复投同桶及现金一致。说明复用证据及其适用性。F-06 清理负例仅用替身。AC-4 停用恢复和断线诊断依赖同一补扫入口，待当前问题关闭再推进，AC-5 至 AC-7 待全部 P0 通过。

保留前后输入、命令、输出、归属及未运行检查。可修复项同轮继续，连续两次无改善先区分原因再换方法。PARTIAL、有改动的 BLOCKED 或送审时记录未提交文件相对路径、字节 SHA-256 和 workspace.current_*。只余外部阻塞时写明解除条件与恢复角色。全部必达和回归有 PASS 证据才写 COMPLETED 并置 READY_FOR_REVIEW / IMPLEMENTING，next_action 交独立 A。B 只更新本轮 phase、status、next_action、blocker、workspace.current_* 和实施报告指针。A 管理历史、结论和轮次。

实施报告保存为 `iterations/005/implementation-report.md`，证据置于本轮 evidence/，采用以下完整骨架。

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
