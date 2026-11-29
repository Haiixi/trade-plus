Prompt status: READY

# 第 19 轮 · 修复 Java 基线的证据索引与回放判定

你是任务 `2026-11-24-001-java-to-python` 第 19 轮实施者 B。批次相对当前仓库为 `pir/2026-11-24-001-java-to-python/`，规划来源 PIR，技能版本 2.2.0。派工类型为缺陷修复。来源为第 18 轮 `iterations/018/review-report.md` 最后追加的正式结论 CHANGES_REQUESTED（0/3，76/100）。同文件开头的提前评审与旧版 GET 派工均为历史记录。

## 本轮目标与接手条件

原方案步骤 1 要为 Python 兼容接管 8080 冻结可核验的 Java 基线。当前有 100/100 个静态映射，11/100 个 Java 映射已有双克隆观测，31/100 已注册 Python 路由，2/100 有可复跑的双端记录，批次整项 0/7。本轮集中修复上述 11 项及 100 行索引的证据可信度。退出条件是正常回放通过、已发现的反例被拒绝、另一位置的接收方可以独立复跑。

从你的当前仓库根读适用的 AGENTS.md、`.cursor/rules/superpowers-docs.mdc`、`docs/superpowers/README.md`，以及本批次 `state.yaml`、`plan.md`、首轮派工、`iterations/018/repair-prompt-v2.md`、实施报告与评审。核验任务 ID、轮次 19、活动指针 `artifacts.repair_prompt: iterations/019/repair-prompt.md`、本提示词首行和内容、来源评审及 `ITERATING / CHANGES_REQUESTED` 后接手。同轮 `IMPLEMENTING / IMPLEMENTING` 按检查点和 next_action 接续。只有原阻塞指定 B 恢复且条件已验证时才解除 BLOCKED。过期来件、指针不符、已送审、正在评审或已批准时只读返回当前状态。若有效派工基线或归属冲突且无法解释，保留轮次和报告指针，记录原阶段的 BLOCKED、原因和恢复动作。所有开工核验通过后置 IMPLEMENTING / IMPLEMENTING。

原始干净基线为 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，预期分支 `codex/java-to-python-migration`、HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 18 轮 `evidence/review/workspace.json` 与实施报告记录了 58 份产物、9 个前序文件的核验、第 18 轮派工和两份 JAR 身份。核对 Git 四种差异，保留 state.yaml 中累计的部署、Python 等已有工作，另有 .zcode/ 和 runtime/python/tradepulse_runtime/quant/ 属其他工作。Java 与迁移在基线至送审之间一致。运行时先校验所用原料的摘要。缓存不可用时按基线构建。

## 修改范围与复现环境

在 `iterations/019/evidence/` 保存更正后的驱动、机器索引、文档和验证材料并明确其入口，可引用第 18 轮脚本与样本，保留原送审版本、历史记录和样本摘要。按需在原派工允许的 `runtime/python/tests/` 补公共驱动回归。批次索引中本轮进度按 B 的字段权限更新。业务源码、Java/POM、迁移、worker、部署、前端均用于对照。沿用零生产操作与现有提交/推送约束。使用 Java 25、Maven、PG16 隔离克隆、项目 Python 环境、回环端口和临时身份。仅保存脱敏样本和摘要，临时集群与进程正常及失败时均应清理。

先从仓库根用以下命令重现第 18 轮缺陷（r 相对当前工作区）。复现与修复都按版本引用。第 18 轮代码固定读取已归档的实现，验证第 19 轮时将相同的输入送入修复版公开入口或等价驱动。
    
```sh
r=pir/2026-11-24-001-java-to-python/iterations/018/evidence/review
runtime/python/.venv/bin/python -B "$r/check-samples.py"
runtime/python/.venv/bin/python -B "$r/check-replay.py" control
runtime/python/.venv/bin/python -B "$r/check-replay.py" changed-history
```

## 三项必达交付

| 对应批次 AC | 输入、步骤与验收结果 |
| --- | --- |
| **1 · 索引的契约与证据归属**（AC-1/3/4） | 从同一冻结清单重扫 19 个控制器，保留 96+4、协议及事件单列。纠正 F1，确认 Agent 工具列表顶层 `items`，回测详情与 `/result`、指标删除与 series/库内删除分别对应实际方法。按相同原因核对其他行。归属按请求动词、完整路由、测试方法或有依据的辅助调用区分直接与间接证据。脚本/结果/映射对应且该项实际通过，才可据其声称实测或双端通过。用失败的第 15 轮记录作为唯一依据、为 /me 虚加双端验证、错引兄弟路由等反例应拒绝或正确降级。正常文件校验/重建通过。逐项推导起止计数，纠正第 15 轮运行 ID，保留第 5、6、9、15、17 轮可复用的实际材料及其限制。 |
| **2 · 11 项真实行为的断言**（AC-1/2/3/4） | 两个同种子克隆各执行 7 项认证和 4 项采集。旧 GET 允许跨进程换序，重复、缺项、多项及关键值变化可被识别。对空查、写后读和历史查询复用同一规则。分别构造同一克隆两次令牌同值和异值，含先同值再跨克隆异值的情形，各步骤使用本次实际签发值，脱敏覆盖两份克隆。让 JWT a38 的期望、实际与判定相符。保留认证拒绝/撤销、行情幂等/回滚、查询零写入零通知、写后 SQL 与通知的正常验证。记录修复前后的同类反例和正例。 |
| **3 · 独立执行、退出码与交接**（AC-1/3/4） | 用同一基线制品和受控的成功参照复跑。两克隆齐备且正常时退出 0。更改已冻结的业务值、变更预期通知或漏掉任一映射的一个/两个克隆全部步骤或断言时，经实际入口验证非零、原因可定位，之前的成功指针和参照仍有效。合法时间和动态 ID 的归一化仍可重放。失败运行不得成为后续成功判断的参考。使构建、制品选择、场景及历轮公共驱动从当前工作区解析。使用另一绝对路径的同版检出或等效搬移副本，从其根目录按交接文档完成构建或核验、索引和双克隆回放，明确所用 JAR 的真实路径/摘要。文档支持的制品参数应实际生效。验证缺发送方旧 target 制品时的受支持路径。留存每次退出码、前后成功指针和清理结果，复跑 `(cd runtime/python && .venv/bin/python -B -m pytest -q -s tests/compat -p no:cacheprovider)`。 |

下一项可观测增量是当前 11 个接口的回放可以可靠指出错项、漏项，100 行索引可以区分有效证据和待采集项。其余 89 个映射按 36/26/15/12 的控制器分组及真实协议、密文、历史回测等种子优先在原方案步骤 1 后续轮次交付。步骤 1 的退出条件见 plan.md；满足后恢复原 Binance Futures GET 的 Python 实现与双端验收。

## 自验、检查点与送审

同一会话承担 B，即使委派子任务，复核和返工仍属 B 的自验。对三个必达项逐一提供通过证据，同轮修复可复现的问题。报告保存到 `iterations/019/implementation-report.md`。PARTIAL 或已有修改的 BLOCKED 检查点以及送审报告均记录相关文件相对路径、归属、SHA-256 或 DELETED、当前 revision/dirty_files 与真实验证结果。未运行或仅可选的检查分别注明。仅余外部阻塞时记 IMPLEMENTING / BLOCKED，记录解除条件及接续动作。全部通过后保存 COMPLETED，置 READY_FOR_REVIEW / IMPLEMENTING，next_action 指向独立 A。仅更新本轮实施状态、blocker、next_action、workspace.current_* 和实施报告指针；归档、增轮、评审和进一步派工由 A 完成。

实施报告使用以下完整骨架。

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
