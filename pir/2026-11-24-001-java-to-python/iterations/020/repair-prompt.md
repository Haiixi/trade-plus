Prompt status: READY

# 第 20 轮 · 证据归属、接口顺序和回放收尾

你是代理 B。任务 ID 为 `2026-11-24-001-java-to-python`，批次为当前仓库下 `pir/2026-11-24-001-java-to-python/`，规划来源 PIR，版本 2.2.0。本轮为缺陷修复。来源评审 `iterations/019/review-report.md` 对第 19 轮作出 CHANGES_REQUESTED，0/3 项通过，执行质量 84/100。

## 背景与工作区

最终目标是让 Python 兼容接管 8080 并可切回 Java，保留数据库、客户端和 worker 契约。当前在原方案步骤 1 冻结 Java 基线。19 个控制器共 100 个静态映射，11 个已有双克隆观察。Python 已注册 31 个方法，索引登记了 2 个有双端回放的映射。发版整项为 0/7。第 18、19 轮都在修同一批验收工具。本轮沿请求证据归属、接口顺序和最终判定三个共同原因修复，复用已有通过的搬移、清理、变更冻结值、漏跑、旧 GET 重复条目、令牌克隆隔离等证据及回归。

编辑前从当前仓库根读取适用项目规则、`.cursor/rules/superpowers-docs.mdc`、`docs/superpowers/README.md`、本批次 `plan.md`、首轮提示词、第 19 轮活动派工/实施/评审报告、当前 state.yaml。核实任务 ID、批次、iteration 20、来源评审和活动指针 `artifacts.repair_prompt: iterations/020/repair-prompt.md`，本来件须与落盘内容一致，且首行 READY。新派工在 ITERATING / CHANGES_REQUESTED 接手。同轮 IMPLEMENTING / IMPLEMENTING 从已有检查点及 next_action 继续。BLOCKED 只在 B 是指定恢复方、条件已验证且提示词就绪时接续。已送审、评审、批准或旧派工重发时只读返回现有状态。若当前有效派工自身或基线存在无法解释的冲突，保持当前轮次、阶段及已有报告，记录 BLOCKED 与恢复动作。开工核验全部通过后置 IMPLEMENTING / IMPLEMENTING。

原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，分支 `codex/java-to-python-migration`、预期 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 19 轮快照 `iterations/019/evidence/review/workspace.json` 与其实施报告记录四类 Git 差异、103 份本轮产物及 58 份第 18 轮产物的核对。保护已有部署、Python 公共 API、角色与测试修改以及其他工作（含 .zcode/ 和 runtime/python/tradepulse_runtime/quant/）。回放基于固定 Java 25 制品、同种子隔离 PG16、回环端口及临时身份。记录实际制品来源与摘要。修复与持久证据放在 `iterations/020/evidence/`，可复用已有驱动；必要的测试可在 `runtime/python/tests/` 下补充。保留历史派工、评审、送审产物与摘要。Java、POM、历史 SQL、业务源码、前端和部署用于对照。原批次提交、推送及生产操作边界继续适用。

## 验证入口与本轮必达结果

先复现来源评审的错误行为。以下路径相对仓库根。复现历史版本后，以相同输入对第 20 轮入口执行正反例。第 19 轮探针固定加载归档版本，切换到修复版时明确记录入口、模块、参照及输入来源。实际服务测试顺序执行，向各轮独立的输出位置写入，保存退出码和前后成功指针、参照的摘要。样本中的口令和令牌使用别名。

```sh
r=pir/2026-11-24-001-java-to-python/iterations/019/evidence/review
py=runtime/python/.venv/bin/python
$py -B "$r/check-index.py"
$py -B "$r/check-auth.py"
$py -B "$r/check-replay.py" generic-order
$py -B "$r/check-replay.py" late-event
$py -B "$r/check-replay.py" frozen-value
$py -B "$r/check-replay.py" missing-assertions
```

| 必达结果 | 对应的批次 AC、输入与退出条件 |
| --- | --- |
| 1 · 逐映射核对索引 | AC-1/3/4。用 019 的四组索引输入复验。给仅调用 /crypto/candles 的第 8 轮证据加 /auth/me 标签、缺回放脚本、只用含 /candles 差异的第 16 轮结果，均须拒绝该项实测或双端声明，或明确降级。每个用来支持实测/双端声明的旧证据要能指出该动词、完整路径及所声称场景的支持结果。保留同一份记录中已通过的其他项、前后版本及其适用范围。核查两套 dto 的 items[].symbol，按同一原因核对已实测的嵌套字段和真实响应。正常索引重建、19 个控制器及 96+4 清单校验通过，状态及历史双端计数重新由证据推导。 |
| 2 · 响应顺序与身份场景 | AC-1/2/4。真实客户端查询通用 Crypto 检查点时，空库和写后均按请求顺序返回，BTC/ETH 倒序反例需失败，合法请求换序应跟随输入。旧 Binance GET 的跨 JVM 合法换序继续通过，重复、缺项、多项和业务值改变均失败。两克隆分别得到同值、异值及跨克隆异值时，实际签发值、查回与脱敏均正确。可复现地令必达情形缺失后，入口应给出非零与具体缺项，成功指针及参照保留。补齐 a38 对邮件归属、角色、签发时钟的脱敏期望/实际诊断。在正常回放与单个错误输入上分别验证。 |
| 3 · 最终通知和整组回归 | AC-1/3/4。使用完整的真实 LISTEN 结果验证每个克隆的通知数量及稳定业务载荷。复用上述 late-event，从独立 PG 连接再提交一条已知事件，等待真实监听器收下后返回驱动。正常各 2 条应通过，多发、遗漏、数量相同而载荷改变应失败。确保查询、写入、幂等重发及失败回滚的对照仍成立。每个失败都有可复查的原因、非零退出和未被推进的成功指针，所有运行清理正常。复跑冻结值、漏断言、搬移/无旧 target、索引、契约清单与受影响的纯函数测试；若冻结参照需迁移，记录合法差异、来源与验证，保留错误输入的辨别力。 |

阶段的下一项实测增量是 11 个已有映射接受正常回放，并能通过实际入口拒绝上述新增反例。其余 89 个映射、历史密文/回测等种子，以及 WS/SSE/MCP 和其余事件通道按原步骤 1 待办，验收后恢复旧 Binance GET 的 Python 实现及双端对照。本轮质量看上述三个可观察结果，既有修复和未来新端点分别计数。

## 自验与送审

B 核对实际文件、来源、差异，按上述三项逐一自验；可修复的失败在本轮继续。PARTIAL 或有实物的 BLOCKED 报告记录相关未提交文件相对路径、SHA-256 或 DELETED、归属和恢复步骤，更新 workspace.current_revision 与 current_dirty_files。仅余外部阻塞且等效验证也不可用时记 IMPLEMENTING / BLOCKED。全部通过后在 `iterations/020/implementation-report.md` 记录 COMPLETED，置 READY_FOR_REVIEW / IMPLEMENTING 并指向独立 A。委派子任务后的复验仍属 B 自验。B 更新本轮实施状态、blocker、next_action、workspace.current_* 和实施报告指针，A 负责评审、历史和下轮派工。报告列明未跑的检查及其影响，使用以下完整骨架。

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
说明本轮实际推进的步骤、实测增量及证据、仍待满足的退出条件。

## 相对于提示词的偏离
- 无，或逐项描述偏离及其原因。

## 未解决问题与风险
-

## 建议评审重点
-
```
