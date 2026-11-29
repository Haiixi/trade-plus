Prompt status: READY

# 第 18 轮实施计划 · 冻结 Java 基线的清单与首批可回放样本

你是任务 `2026-11-24-001-java-to-python` 的实施者 B，轮次仍为 18，批次为 `pir/2026-11-24-001-java-to-python/`。来源为 PIR 原方案、第 17 轮 `iterations/017/review-report.md` 的 ROUND_ACCEPTED，以及用户明确要求按 PIR 2.2.0 重新规划。第 18 轮对原派工的提前评审见 `iterations/018/review-report.md`，结论 INCOMPLETE，原 GET 尚未开工。本轮派工类型为原方案内的计划交付。

## 业务目标与阶段增量

最终目标是 Python 兼容接管公共 8080 并能切回 Java。当前优先执行原方案步骤 1“冻结基线”。本轮结束时，另一位评审者可从 100 个 Java 方法映射找到行为样本或明确缺口，并在新的隔离环境中重放认证和两套行情入口的 Java 行为，核对 HTTP、数据和事件。无须等到 Python 实现相同接口即可取证。

| 指标 | 本轮起点 | 送审时应能观察到 |
| --- | --- | --- |
| 静态方法/路径 | 19 个控制器、100 个唯一映射，已覆盖 100/100 | 总集仍是 100，且每一行均有处理方法、所属用例、适用场景和验收状态；已有证据可以定位，缺口可以计数和归组。 |
| 可回放 Java 行为 | 有历轮样本；全仓已满足统一标准的数量尚未知 | 先逐项盘点并记录本轮开始时能核实的数量、部分项和未知项；交付后至少确认认证 7 个及内部采集 4 个映射均能回放。报告实际起止值以及新建、补全和复用数。 |
| Python 路由、双端验收、发版 | 注册 31/100；已双端对照的完整汇总尚待盘点；整项发版 0/7 | 按各自证据记录。Java 单端样本只计入 Java 基线。分母为 100 个 HTTP 映射；Actuator 和 WS/SSE/MCP 协议另列。 |

## 接手条件与允许范围

以当前 TradePulse 仓库为根，先读适用 AGENTS.md、.cursor/rules/superpowers-docs.mdc、docs/superpowers/README.md，及本批次的 state.yaml、plan.md（“实施顺序与逐步验证”第 1 步）、implementation-prompt.md、第 17 轮评审、第 18 轮提前评审和 `evidence/review-before-replan.json`（位于本轮目录）。核对 ID、相对批次、轮次、版本化指针 `artifacts.repair_prompt: iterations/018/repair-prompt-v2.md`、此来件及 READY 首行。从 READY_FOR_IMPLEMENTATION / PLANNED 接手。不从已撤换的 `iterations/018/repair-prompt.md` 执行。送审、评审、已批准或收到过时来件时只读返回当前状态与产物。IMPLEMENTING / IMPLEMENTING 从本轮检查点接续。若状态为 BLOCKED，只在 B 是恢复方、派工 READY 且解除条件已实测时复验。基线/归属确有冲突且无法解释时记录原阶段 BLOCKED 及恢复动作。核验通过后置 IMPLEMENTING / IMPLEMENTING。

原始干净 Git 基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，当前分支 `codex/java-to-python-migration`、HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。原 Java 源码、POM 和 V1–V28 在这两个版本间及当前工作区一致。历史累计未提交改动及其归属见 state.yaml。原派工的 9 个实测摘要见本轮 `evidence/review-before-replan.json`，既有清单 `evidence/api-contract-inventory.json`（批次根相对）的 SHA-256 为 `09c6c5db3f633b06f1363ef9813e0b3877c867dda8fe5fd2a9dfca8d952f89e4`。

本轮交付物写在 `iterations/018/evidence/` 和本轮实施报告，按 B 角色更新 state.yaml 中本轮实施/工作区字段；如复用既有公共测试驱动确需补测试，只在原方案允许的 `runtime/python/tests/` 内工作并记录归属。原 Java、业务源码、历史 SQL/POM、既有 PIR 报告和提示词用作参照。留存已有其他工作，包括 .zcode/ 和 runtime/python/tradepulse_runtime/quant/。使用回环地址、一次性 PG16 和临时身份；可复演记录以固定别名引用令牌、nonce、凭据和随机 ID，实际值在每次运行时生成。沿用原批次的提交推送与生产操作约束。

## 本轮三项必达结果

1. **100 个映射的证据索引（AC-1/3/4，支撑其余步骤）。** 读取 `evidence/api-contract-inventory.json`，用同目录 collect_api_contract.py 的解析逻辑在内存重扫 Java 源树，验证 96 个公共和 4 个内部映射一一对应。生成本轮可机读索引，按 method/path 去重，每行列控制器方法和源位置、主要输入与身份、预期可观察结果、适用错误或副作用、可复用的测试/记录，以及“已实测 / 部分 / 待采集”的依据。有测试源码但尚无可重放运行记录时，标明差哪一份证据。给新评审者一个可执行的索引校验命令，校验总集、重复、悬空引用及声称已验证却缺少证据的条目。单列 health/info、WS、SSE、MCP、四类事件通道的现有证据与缺口。
2. **共用种子与首批 11 个真实 Java 接口（AC-1/2/3/4）。** 使用可追溯到基线的 Java 25 制品（记录源码身份、构建或核验方法及制品 SHA-256）和两份相同种子克隆的隔离 PG16。按七条认证映射运行注册、登录、取当前用户、refresh 轮换、单次注销、全端注销和改密；以临时的两个用户覆盖成功、适用的拒绝以及旧会话/令牌失效。按真实方法和路径运行通用 Crypto 的两个 POST、旧 Binance Futures 的 GET 检查点与 POST 写入。观察空查、已收盘行情写后读取、成功与适用拒绝、幂等或失败回滚，以及查询期间零写入/零通知。旧 GET 的数据与签名定义可读同轮原派工。使用断言核对关键业务值与每项适用的状态、媒体类型、错误体、SQL 或事件。按行为等价复用已有证据和脚本，补齐实际缺口。固定业务时间/行情或记录可校验时钟界限与合法规范化；处理两次运行的动态 ID、时间、临时身份，同时验证稳定字段、响应顺序规则及副作用。
3. **可由 A 独立复跑且能看见阶段缺口（AC-1/3/4）。** 提供可以从仓库根执行的实际命令、环境条件、种子生成和清理入口。在两个克隆上各回放一次同一组 11 个映射，保存逐映射结果、可机读断言和脱敏样本。命令应能以失败退出反映业务字段/事件差异。核对存量 `iterations/005/review-report.md` 的 V22→V28 账号、策略、订阅、PAPER 订单和跨端会话样本，以及 `iterations/009/`、`015/`、`017/` 的行情 HTTP/SQL/通知证据。列出完整步骤 1 仍需的密文、回测等固定样本，按真实材料登记已经可重放的部分。列清下一批待办和实际分母。本轮可复用的原清单回归命令为 `(cd runtime/python && .venv/bin/python -B -m pytest -q -s tests/compat -p no:cacheprovider)`；它只核对注册清单。为本轮新增的索引和真实 Java 行为，送审时另给具体可执行入口与实测退出码。

## 后续实施顺序与退出条件

本轮通过后，优先用同一基线工具补齐其余方法。剩余范围按 Java 控制器分组为行情/分类/自选/指标及自定义指标 36 项、策略/订阅/Book/回测 26 项、PAPER/交易所 15 项、Agent 12 项（合计 89，已验证部分可直接复用）。按共享种子与业务入口成组派工，跟踪累计可回放数。真实 WS 帧、SSE 事件和 MCP 两种传输单列；区分模拟会话与真实传输。阶段 1 按原方案退出：100 个映射可追溯到源方法、输入、预期、测试与可复核行为，最小统一种子及适用的 HTTP/帧/事件/SQL 证据齐备。完成后恢复旧 Binance Futures GET 的 **Python 实现**及双端验收，复用本轮的 Java 样本和旧派工；后续迁移继续按完整业务流程安排。原步骤或交付顺序若遇真实依赖，写明具体原因与回到该步骤的条件。

## 证据、报告与送审

已有的第 18 轮提前评审属于 A。B 的实施报告保存为 `iterations/018/implementation-report.md`。同轮可修复的问题先修复再复验。需要检查点时记录 PARTIAL 或有实物的 BLOCKED、源码和产物相对路径、归属、SHA-256 或 DELETED，并刷新工作区进度和报告指针。仅剩外部阻塞且等效验证也不可用时，记录实测原因、解除条件和 next_action，保持本轮。三项结果均有 PASS 证据后写 COMPLETED，置 READY_FOR_REVIEW / IMPLEMENTING 并交独立 A；本轮既有提前评审指针和历史保持可追溯。A 在同轮报告追加最终结论。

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
