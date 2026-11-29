# 第 18 轮提前评审 · 原派工

**INCOMPLETE，暂不评分。** 2026-11-27，A 按 PIR 2.2.0 评估第 18 轮旧版 Binance Futures 检查点 GET 的执行结果。评审前为 READY_FOR_IMPLEMENTATION / PLANNED，实施报告指针为空。目录中仅有原派工，原派工固定的 9 个文件摘要全部匹配，实际 Python OpenAPI 中该 GET 尚未注册。本轮处于待实施状态。[原派工](repair-prompt.md) · [核验快照](evidence/review-before-replan.json)

| 口径 | 上次 → 本次 | 证据与剩余工作 |
| --- | --- | --- |
| 原派工本轮验收 | 待实施 → 0/3 有通过证据 | 旧 GET 的空查与写后读取、历史读取与只读性、签名与回归都需要实施者交付。 |
| 步骤 1 的静态盘点 | 100/100 → 100/100 | 按 Java 源码重扫，19 个控制器、96 个公共映射、4 个内部映射；100 个唯一方法/路径与已保存的清单逐条相等。 |
| 步骤 1 的 Java 可回放行为 | 未逐项盘点 → 仍待逐项核实 | 现存清单只记方法、路径、控制器、文件和行号。历史双端、身份和数据库样本可复用，尚缺可由第三方逐行复核的完整索引。 |
| Python HTTP 注册 | 31/100 → 31/100 | 实际应用 OpenAPI 和两个契约清单测试吻合，待办 69 项，含旧 GET。 |
| 批次整项发版验收 | 0/7 → 0/7 | 第 17 轮已解决通用检查点的重复字段问题。本次没有新增业务交付或整项发版证据。 |

核验使用原方案、初始派工、第 17 轮来源评审和第 18 轮原提示词。分支为 `codex/java-to-python-migration`，原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，当前 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。对照基线至 HEAD、暂存区、未暂存改动及本轮相关未跟踪文件：69 个已提交变更文件、暂存区为空、23 个累积未暂存跟踪文件。Java 源码、历史迁移和 POM 与原始基线一致。两项契约清单测试独立复跑通过。第 18 轮原 GET 尚无可供双端复验的 Python 实现。[方案退出条件](../../plan.md#实施顺序与逐步验证) · [初始派工](../../implementation-prompt.md) · [第 17 轮结论](../017/review-report.md) · [契约清单](../../evidence/api-contract-inventory.json)

## 用户授权的重新规划

第 7–17 轮 HTTP 注册数从 29 增至 31。通用行情写入和查询已产出真实 HTTP、SQL 和事件样本，原方案第一步所需的逐接口证据关联仍未收口。第 18 轮原派工来自步骤 3，即使交付旧 GET，步骤 1 的可回放覆盖数仍然未知。根据用户对重新规划的授权，本轮转回步骤 1，先把全部 100 个映射和已有证据逐项对应，再对认证与两套行情采集共 11 个映射建立可重复运行的 Java 基线，包含原 GET 的 Java 样本。原 GET 的 Python 实现保留为步骤 1 验收后的首项候选。

本次提前评审恢复第 18 轮就绪状态。原派工按原文留存，同轮版本化派工通过 state.yaml 指针生效。实施完成后 A 对届时生效的派工正式评审，将结论追加在本报告内。[第 18 轮新版实施计划](repair-prompt-v2.md)

## 第 18 轮正式评审 · 2026-11-27

**CHANGES_REQUESTED。本轮 0/3 项整体验收通过，执行质量 76/100。** 两个全新的 PG16 克隆成功回放了 7 个认证和 4 个采集映射。关键缺陷在验收工具本身。将历史响应中两支合约的缺失 K 线数由 864 改成 863 后，程序列出了两个克隆各自的差异，仍返回 0 并写入新的成功指针。此次更改只作用于临时历史样本副本。[正常回放](evidence/review/control.txt) · [带差异的回放](evidence/review/changed-history.txt)

### 评审输入与基线

批次为 `pir/2026-11-24-001-java-to-python`，规划来源 PIR，版本 2.2.0。A 从第 18 轮 `READY_FOR_REVIEW / IMPLEMENTING` 和 B 的 COMPLETED 报告接手。验收使用版本化活动派工，SHA-256 为 `6f67ebafec4d36ede2a0f4d2ebbeb85e4c790ccf68ba6d734d7c3168d383d83f`。上文的提前评审对应已撤换的旧 GET 派工。[原方案](../../plan.md) · [首轮派工](../../implementation-prompt.md) · [来源评审](../017/review-report.md) · [活动派工](repair-prompt-v2.md) · [送审报告](implementation-report.md)

分支 `codex/java-to-python-migration`。从干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb` 至 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba` 的差异涉及 69 个文件。暂存区 0 项，23 个已跟踪文件有累计未暂存改动（含状态文件）。核对未跟踪清单和本轮交付文件，送审报告中 58 份非状态产物与原派工冻结的 9 个文件摘要全部吻合。Java 源码、POM、迁移资源与基线一致。既有部署、Python 迁移和其他工作的归属见批次状态。本次写入限于 PIR 评审、证据与派工。[工作区及制品核验](evidence/review/workspace.json)

### 活动派工的三项验收

| 派工项 | 判定 | 实测与缺口 |
| --- | --- | --- |
| 1 · 100 个映射的证据索引 | FAIL | 重扫得 19 个控制器、96 个公共和 4 个内部映射，起点与末态索引均通过现有校验，重建无漂移。实际响应字段及测试归属有错。仅有失败记录也被承认为已实测。见 F1。 |
| 2 · 共用种子和 11 个真实 Java 接口 | FAIL | 制品与种子可核验，28 次迁移成功，两个克隆各执行 72 步和 308 条断言。正常运行零差异，每个克隆收到 2 条行情通知，4 个端口清理后均无监听。旧 GET 的重复记录被吞掉，第二个克隆可能拿错令牌。见 F2。 |
| 3 · 可独立复跑并盘点缺口 | FAIL | 从根目录成功复跑。跨运行的业务差异无法使进程失败，整项缺失也能通过最终覆盖判定。移到另一个目录仍会读取发送方工作区，且一份历史记录被错记为失败。见 F3、F4。 |

### 必修发现

**F1 · P1 · 证据索引会给出错误的契约与通过依据。** `annotations/mappings.json:264` 将 Agent 工具列表的顶层字段写成 `tools`，Java 的 `ToolListResponse.java:5` 和 `AgentApiTest.java:39` 均为 `items`。标注文件第 700 行给回测详情引用的唯一 Java 测试，实际 GET 的是带 `/result` 后缀的另一条路由。校验器第 278–286 行在整个测试类搜索路径前缀。负控中给通用检查点只留一份含 5 次 FAIL 的历史结果，校验仍退出 0。另把 `GET /auth/me` 标为有双端对照并同步改汇总，校验也退出 0。按处理方法、响应 DTO、测试方法中的实际 HTTP 请求以及每份运行记录的结果纠正索引，再从有效证据推导状态与计数。[标注](evidence/index/annotations/mappings.json) · [校验器](evidence/index/check_evidence_index.py) · [负控](evidence/review/samples.txt)

**F2 · P1 · 归一化丢失了条目数和令牌身份。** `scenario_ingest.py:469,1133` 先把旧 GET 的数组转成 symbol 字典，再数键。给正常的 BTC、ETH 样本追加一条相同的 ETH，3 条被计为 2，业务断言返回真，与原样本的比较也显示无差异。应保留原始项数、唯一性和各项业务值，只豁免跨 JVM 的合法顺序变化。另在 `baseline_common.py:80` 及 `scenario_auth.py:1069`，若首个克隆 a04、a10 同值，第二个克隆两次签发得到不同值，实际查 a10 会取回第二个克隆的 a04。需让各克隆每步使用本次实际签发值，并保留历史值的脱敏能力。认证样本 a38 的机读预期含 `typ`，实际仅有 `alg` 仍记录 PASS，应使展示的期望与断言一致。[样本负控](evidence/review/check-samples.py) · [实测输出](evidence/review/samples.txt)

**F3 · P1 · 冻结样本有差异或漏跑映射时仍可成功。** `run_java_baseline.py:523–547,623` 记录跨次差异，退出码和成功指针只采纳了其中部分检查。实际两次运行使用相同的 Java 和两个新克隆。正常对照退出 0。仅改临时历史样本后，输出 `cross_run_identical=false` 和两条 m01 差异，仍退出 0 并写成功指针。另取送审数据，从两个克隆同时去掉 logout-all 步骤和断言，聚合表含一行 FAIL，但最终映射判定仍为真，因为表始终按固定清单生成 11 行。需要按克隆和映射核对实际步骤与断言，让任何必验业务或事件差异、遗漏和失败决定退出码，并只在成功时推进指针。[判定代码](evidence/java-baseline/run_java_baseline.py) · [真实负控](evidence/review/changed-history.txt) · [覆盖负控](evidence/review/samples.txt)

**F4 · P1 · 搬移工作区后回放仍指向原机。** `baseline_common.py:23`、`build_java_artifact.py:29`、行情场景和复用的第 9 轮驱动引用固定绝对路径。在第二个临时根目录导入交付的构建和回放模块，两者解析出的根目录都指回原工作区。CLI 接收 `--artifact`，第 342 行却没有把它交给加载函数。构建脚本还无条件读取旧 `target/` 制品。应使用接收方根目录和选定制品，新构建的身份按基线重新核验，接收方缺旧制品时单列历史比对的限制。[位置探针](evidence/review/relocation.txt) · [构建入口](evidence/java-baseline/build_java_artifact.py) · [回放入口](evidence/java-baseline/run_java_baseline.py)

**历史盘点勘误 · P2。** `step1-status.md:31` 把第 15 轮 `144359Z-02652c` 记为 5 个失败，其明细以 `ALL PARITY CHECKS PASSED` 结束。`142416Z-e20094` 也通过，实际 5 个失败属于 `142047Z-dd9383`。另两份 summary 的 SUCCESS 记录对应其他运行，不能据此为 checkpoints parity 计数。第 5 轮 V22→V28 的历史账号、策略、订阅、PAPER 订单与跨端会话有评审文本。第 6 轮另有分类的双端人工对照记录。双端 2/100 的口径限于已登记可重复执行的完整对照。[第 15 轮运行记录](../015/evidence) · [第 5 轮评审](../005/review-report.md) · [第 6 轮双端记录](../006/evidence/review-category-pg16.txt)

### 阶段进度、评分与核验限制

| 口径 | 上次 → 本次 | 剩余退出条件 |
| --- | --- | --- |
| 本轮必达项 | B 自报 3/3 → A 验收 0/3 | 三项分别受 F1、F2、F3/F4 影响。 |
| 步骤 1 静态映射 | 100/100 → 100/100 | 数目已核实，逐项契约和证据归属需纠正。 |
| 有回放记录的 Java 映射 | 2/100 → 11/100（增加 9） | 首批 11 项确有双克隆观测，现有判定对反例漏报。其余 89 项按 36、26、15、12 分组。partial/pending 的 86/3 为工具登记值，纠正测试归属后需重算。 |
| Python 注册与双端对照 | 注册 31/100 → 31/100；可复跑双端记录 2/100 → 2/100 | 两项注册清单测试通过。双端记录为通用行情写入与检查点；其他历史局部观测另列。 |
| 批次整项 AC | 0/7 → 0/7 | 步骤 1 仍缺历史密文、策略/订阅、订单/回测种子与真实协议等。其余迁移和回切依原方案。 |

评分以 100 为起点。索引契约和虚假通过依据扣 7 分，响应及令牌归一化扣 5 分，跨运行及覆盖判定扣 8 分，路径依赖和历史证据错配扣 4 分，合计 **76/100**。本轮复用已构建制品，独立复算新旧 JAR 的 395 个应用资源条目摘要及 28 份 SQL，未重跑 Maven。复跑只将运行输出和成功指针重定向至临时目录，保存脱敏摘要。完整 Python 回归、其他 89 个映射和切流演练不在本轮验收范围。[索引校验](evidence/review/index.txt) · [重建校验](evidence/review/drift.txt) · [注册回归](evidence/review/contract.txt)

从仓库根复现此次评审。第二条命令对送审版本实际退出 0，修复后的预期为非零。第三条打印各反例的实际判定。

```sh
r=pir/2026-11-24-001-java-to-python/iterations/018/evidence/review
runtime/python/.venv/bin/python -B "$r/check-replay.py" control
runtime/python/.venv/bin/python -B "$r/check-replay.py" changed-history
runtime/python/.venv/bin/python -B "$r/check-samples.py"
```

第 19 轮在同一组 11 个接口上修复证据归属和回放判定。阶段增量以错误样本被拒绝、正常样本继续通过和异地可复跑衡量。之后按步骤 1 继续扩展覆盖，阶段退出后再接续原旧 GET 的 Python 实现。[第 19 轮修复派工](../019/repair-prompt.md)
