Prompt status: READY

# 第 4 轮缺陷修复 · 补扫进度和隔离资源归属

你是批次 `2026-12-13-001-crypto-trade-lifecycle` 第 4 轮实施者 B。任务根为当前仓库 `.`，批次路径 `pir/2026-12-13-001-crypto-trade-lifecycle/`。来源为 PIR 自行规划，按 2.3.0 人工核验，来源评审为 `iterations/003/review-report.md`，第 3 轮 CHANGES_REQUESTED。批次目标是通过正常入口配置、启停数字货币交易，取得可归因的模拟成交，再接通经对账验证的实盘。已通过 AC-1 和 AC-3，进度 2/7。

## 接手与基线

编辑前读适用项目规则、批次 state.yaml、plan.md、首次实施提示词和历轮实施与评审报告。核对任务、路径、轮次、活动指针 `artifacts.repair_prompt: iterations/004/repair-prompt.md`、首行 READY、正文和来源评审。原始和本轮派工 HEAD 均为 `be198625602b82572dfd27949afd4f08a233f338`，分支 `features/261213-trend-smc-full-chain`。对照第 3 轮实施报告文件表复核 15 份既有未提交文件 SHA-256，保留先前改动，记录续改归属。批次文档单列。

活动派工从 ITERATING / CHANGES_REQUESTED 开始。核验通过后先写 IMPLEMENTING / IMPLEMENTING，再动手。同轮实施中按 next_action 与检查点恢复。错批、已替换或已归档派工、已送审、评审中或批准时只读返回当前进度。有效派工存在无法解释的差异时保留阶段、轮次与指针，记 BLOCKED、原因和恢复条件，未动工时报告指针保持 null。仅当指定 B 恢复且条件已解除时接续。

业务修改限 `runtime/python/`、`scripts/e2e/` 和必要的 `tradepulse-bootstrap/`、`apps/web/`、`docs/superpowers/specs/`、`docs/superpowers/api/` 内本轮行为与直接回归。三个原有 gui-test-screenshots、gui-test-screenshots-r2、gui-test-screenshots-r11 目录、其他批次和外部改动排除。外部 `runtime/python/tradepulse_runtime/chart_compute.py` 与仓库 target jar 对应 deploy 克隆，保留现场。使用隔离构建、隔离库、签名行情、正式业务 API、默认 plan、真实 runner 和 PAPER worker。保护在用服务、既有栈、数据与账户，清理负例仅用替身。保留现行风控、角色最小授权、人工流程与实盘影子语义，凭据从环境注入，证据脱敏。

## 本轮必达项

交付优先级 P0，步骤 2 和步骤 3 隔离约束。本轮两组修复，三个原编号均须关闭。计划内新交付 0 项。两轮返修已证明窗口截止、前驱重建、状态置脏能修复旧反例。当前剩余问题发生在选取待处理事件和实际执行清理的入口。先从仓库根运行以下脚本，保存结果。

```bash
runtime/python/.venv/bin/python -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/003/evidence/review-sweep.py
bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/003/evidence/review-container.sh
```

| 必达项 | 复现与定位 | 关闭条件 |
|---|---|---|
| R4-1 / F-02、F-05 / AC-2 | 五根 5m 均已入库。13、13、13、9、9 按 1、2、3、5 通知，4 交补扫。另以 13、13、13、9、14 在第 4 根提交前抛错。先补扫可恢复，先收到 5 再补扫两次均为空。 | 经 RunnerApp 通知与实际补扫入口，三组均恰一条第 4 根 SELL。记录每步已入库时间、接收顺序、查询下界和返回值、写入结果、游标与实际持久化行。覆盖重送、双策略、首次重建和增量失败、第 6 根决策，保持已处理历史幂等，正常及时事件可继续推进。 |
| R4-2 / F-06 / AC-3 隔离约束 | 核验 owned-id 后同名容器已换成 replacement-id，down 仍按名称删除后者。核查创建后按名查 ID 的同类风险。 | 以本次创建返回的不可变 ID 确认所有权，清理目标锁定已核对 ID。创建后替换、删除前替换、原 ID 消失均不得触达替换者。回归借用、无记录、静态 ID 不符、PID 复用、正常启停、重复清理。旧替身第 4 例期待按名称删，另建当轮测试按实际身份核对，保留历史证据。 |

R4-1 若补扫未选到缺口，优先检查连续完成进度及未完成事件的重试。若已选到仍缺信号，检查缓存、去重、提交失败和重复通知。区分预热与正式事件，避免执行订阅前的全量预热副作用。用隔离 PG 验证实际查询、唯一约束和最终行。R4-2 记录替身收到的创建 ID、检查 ID、实际删除目标，分别判断错误归属发生在登记或删除阶段。复现未命中时先对齐版本、输入、时序和替身，再按结果调整方法。

## 回归与交接

复跑首轮和第 2 轮复现、策略时点、角色、游标与受影响的执行测试。SMA 第 3/5 根为 11/13，保留迟到正例和无未来数据。复核 AC-1 的正常创建与启用、F-04 列权限、AC-3 的旧行情零单、复位后首次新鲜上穿唯一成交、复投同桶与现金数量不变。用同一业务入口验证受影响链路，说明可复用证据及其适用性。AC-4 的停用恢复、断线诊断和多桶隔离依赖补扫基线，待本轮通过后推进。AC-5 至 AC-7 在 P0 全部独立通过后另派。

逐项保存修复前后输入、命令、实测和未运行检查。遇到可修复问题同轮继续，连续两次调整无改善先做区分原因的最小检查。检查点 PARTIAL 或有修改的 BLOCKED 及送审时记录文件相对路径、归属、字节摘要和 workspace.current_*。仅余外部阻塞时写明解除条件、恢复动作和角色。全部必达项及受影响回归有 PASS 证据才写 COMPLETED，切至 READY_FOR_REVIEW / IMPLEMENTING，next_action 指向独立 A。B 维护本轮 phase、status、next_action、blocker、workspace.current_* 与实施报告指针。A 负责结论、历史和派工。

保存为 `iterations/004/implementation-report.md`，证据放同轮 evidence/。使用以下完整格式。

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
