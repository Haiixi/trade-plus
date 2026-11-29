# 第 19 轮正式评审 · 2026-11-27

**CHANGES_REQUESTED。** 两个隔离 PG16 克隆跑通了 11 个 Java 接口，工具已能拒绝上轮的部分错误样本。独立评审中，通用行情检查点的响应被倒序、数据库在收尾时多发一条通知，这两个反例分别运行，均被判成功。

- **整体批次进度 0%（0/7）**。剩余交付包括完整 HTTP 与前端兼容、历史身份和密文、数据库与 worker、行情和重算、交易与计算、实时协议、独立启动与回切。
- **第 19 轮进度 0%（0/3）**。索引仍误认旁路证据，身份场景的必达观察未进入判定，行情顺序及最终通知差异仍可推进成功指针。
- **本轮执行者评分 84/100**。索引证据错配及嵌套字段错误扣 5 分，通用检查点顺序漏检扣 4 分，完整通知流漏检扣 4 分，身份必达条件和 JWT 诊断扣 3 分。下表列出每项的输入与结果。

## 评审发现

| 严重性 | 位置与实测 | 修复后应有的行为 |
| --- | --- | --- |
| P1 | 索引校验按登记的 covers 和整份结果的通过标记归属证据。在临时副本中，仅给第 8 轮行情写入的成功记录加上 GET /auth/me 的关联，这个虚增的双端声明便通过。把脚本设为空也通过。真实登记 ev-016-probe-checkpoints 将检查点矩阵的通过用于写入映射，而同份 UTC 文本中写入的 Java/Python 错误体有差异。两套检查点的 expected 把返回的 symbol 写成 apiSymbol。见 index/check_evidence_index.py 第 665 行和 index/annotations/mappings.json 第 1159、1294 行。 | 判断每个方法、路径和所声称场景是否有相应运行及成功观察。跨接口的整份通过标记不能证明该项。没有可复跑脚本或仅有部分证据时据实降级。以 DTO 和实际响应修正嵌套字段。 |
| P1 | 通用 Crypto 查询在 Java 中通过 LinkedHashMap 保持请求顺序。A 只把 clone-a 写后查询 m09 的真实返回从 BTC、ETH 调换为 ETH、BTC，保留数量和字段。两个克隆共 621 条断言零失败，冻结参照比较相同，进程退出 0 并推进成功指针。java-baseline/run_java_baseline.py 第 535 行对所有 items 排序，scenario_ingest.py 第 451 行对 m09 按集合校验。 | 按各接口的顺序契约比较。通用检查点空查和写后查均保留请求顺序。旧 Binance GET 继续接受合法换序，拒绝重复、缺项或业务值变化。 |
| P1 | A 在两个克隆的另一次回放中，于 clone-a 场景结束、监听器仍活动时，经真实 PG 连接再提交一条已观察过的 candle_updated。等待监听器确认第三条消息后交回原驱动。收尾产物实录分别为 3 条和 2 条，仍有 11/11 映射通过、进程退出 0、成功指针更新。java-baseline/run_java_baseline.py 第 925、935 行将最终消息交给清理函数，后续判定未比对完整事件流。 | 核对各克隆实际收到的最终事件和载荷，允许稳定归一的时刻。末尾多发、少发或载荷变化须给出可定位差异并保留成功指针。 |
| P1（必达情形）、P2（诊断） | 真实送审样本确有令牌同值、异值和跨克隆异值。以临时签发替身令三个条件全部未出现，原令牌探针记下三个 false，失败断言仍为 0。run_java_baseline.py 第 311、327、341、990 行只记录这些事实。scenario_auth.py 第 1077 行的 a38 对错误邮箱、角色或超界签发时间能拒绝，但三组诊断均显示 expected == actual。 | 缺少本轮必达观察时，运行应明确标记未验证并返回非零。将参与 a38 判定的条件写入脱敏诊断，负例应能显示失败原因。 |

[索引反例](evidence/review/index-probes.txt) · [历史 Java 观测](../016/evidence/probe-acceptance-utc.txt#L105) · [历史 Python 观测](../016/evidence/probe-acceptance-utc.txt#L196) · [通用顺序负例](evidence/review/generic-order.txt) · [独立数据库通知负例](evidence/review/late-event.txt) · [认证负例](evidence/review/auth.txt)

## 原派工逐项验收与阶段进度

| 必达项 | 结果 | 修复已生效的部分及缺口 |
| --- | --- | --- |
| 1 · 索引与归属，AC-1/3/4 | FAIL | 源码重扫仍为 19 个控制器、96+4 个唯一映射。起点与末态重建校验通过。原 6 个反例被拒绝，Agent 顶层 items、兄弟路由误引和第 15 轮运行号已纠正。控制映射与成功记录之间的对应失真仍影响状态。 |
| 2 · 11 项真实行为，AC-1/2/3/4 | FAIL | 旧 GET 忽略合法排列、保留重复数与业务值的修复有效。按克隆与步骤查令牌的旧反例已修复，正常 a38 的 header 一致。通用查询的顺序、缺失的身份情形及 a38 诊断仍有上述缺口。 |
| 3 · 独立执行、退出码与交接，AC-1/3/4 | FAIL | 换一个绝对目录，用该处的工具校验 JAR、索引并真实回放，正常 11/11、克隆差异 0、收尾两端各 2 条事件，4 个端口全部关闭。去掉旧 target 的制品核验也通过。改变冻结值、漏掉一克隆的映射断言均能触发失败，两个已复现的语义差异仍被判成功。 |

Java 的已观察映射连续两轮均为 11/100，本轮新增映射 0 个。按第 19 轮登记规则，起点为 2 个实测、88 个部分、10 个待采，末态为 11/79/10；这是索引的统计，证据错配需修复后重算。静态映射 100/100，Python OpenAPI 注册 31/100，登记有可复跑双端对照的 2/100，余下 89 个映射仍待取得 Java 回放。已登记的行情对照仍有具体输入差异。完整的 HTTP/前端、身份密文、数据库与工作进程、行情重算、交易计算、协议和回切等分别对应 AC-1 到 AC-7，七项均待整项验证。[原方案](../../plan.md) · [原登记与分组](evidence/step1-status.md)

## 核验范围和复现

批次为 pir/2026-11-24-001-java-to-python，PIR 2.2.0，自行规划。核对首轮派工、第 18 轮正式评审、本轮活动派工及 COMPLETED 实施报告。分支 codex/java-to-python-migration，原始干净基线 8e84954aba4c6ad494aefc87c6c8448e21fc0dfb，HEAD 5b55a52d94e4196ab6a0e2b4eeef5d395458dbba。基线至 HEAD 差异涉及 69 个文件，暂存区为空，23 个跟踪文件有累计未暂存改动。结合未跟踪清单、内容与实施报告，103 份本轮非状态产物及 58 份前轮非状态产物摘要均相符，含本轮新增的公共驱动测试。Java、POM 和迁移资源与基线一致。受控参照的来源结果摘要匹配。本次评审只写入批次材料。[工作区快照](evidence/review/workspace.json) · [首轮派工](../../implementation-prompt.md) · [来源评审](../018/review-report.md#第-18-轮正式评审--2026-11-27) · [活动派工](repair-prompt.md) · [实施报告](implementation-report.md)

从任务根目录执行下列命令。四个真实服务用例分别创建新的集群，顺序执行。输出写入临时目录，评审驱动打印实际退出码、参照及指针变化、原始事件数和清理状态。改变冻结值及漏断言两例预期退出 1，其余两个反例在送审版本上错误退出 0。独立搬移使用已缓存且 SHA-256 核对一致的 Java 25 制品。本次未重跑 Maven 全量构建、全量 Python 或 Java 测试。

```sh
e=pir/2026-11-24-001-java-to-python/iterations/019/evidence
py=runtime/python/.venv/bin/python
$py -B "$e/checks/relocation-check.py"
$py -B "$e/checks/check_index.py"
$py -B "$e/review/check-index.py"
$py -B "$e/review/check-auth.py"
$py -B "$e/review/check-replay.py" generic-order
$py -B "$e/review/check-replay.py" late-event
$py -B "$e/review/check-replay.py" frozen-value
$py -B "$e/review/check-replay.py" missing-assertions
(cd runtime/python && .venv/bin/python -B -m pytest -q -s tests/compat tests/test_pir19_java_baseline_functions.py -p no:cacheprovider)
```

[索引与原反例](evidence/review/index.txt) · [搬移复跑](evidence/review/relocation.txt) · [冻结业务值负例](evidence/review/frozen-value.txt) · [缺少断言负例](evidence/review/missing-assertions.txt)

25 项定向回归在回放结束后串行复跑全部通过。首跑时 A 同时启动了真实 Java 回放，进程清理测试把仍在运行的同一制品计入，出现 1 项失败。已单独复跑确认，本次不据此扣分。[首跑结果](evidence/review/pytest.txt) · [串行复验](evidence/review/pytest-serial.txt)

## 连续返修复盘与交接

第 18、19 轮均在步骤 1。两个克隆能正常回放、参照及漏跑检查能正确失败、工作区可搬移，这些已有结果可以复用。剩余问题集中在三个判断上，包括证据究竟覆盖哪一项请求，哪些输入差异允许归一化，最终成功是否采纳了所有必达观察。第 20 轮按这三个原因合并修复，现成正反例同轮运行。以能拒绝错误归属、倒序、多余通知和未达成的身份情形作为下一次阶段增量。收口后按 36、26、15、12 的原分组扩展余下 89 项，在步骤 1 退出后接续旧 Binance GET 的 Python 实现。[第 20 轮修复派工](../020/repair-prompt.md)

## 补充评审 · 派工调整 · 2026-11-27

**第 19 轮结论为 `CHANGES_REQUESTED`。批次 0/7，本轮 0/3，执行者 84/100。** 第 18 轮把有 Java 实测记录的映射从 2 项增至 11 项。第 19 轮在相同的 11 项上修复了搬移复跑、冻结值变化和漏跑断言等检查，新增 Java 映射为 0。第 19 轮的必达项全部围绕原样本，B 的评分按当时派工和上文已复现的缺陷计算。把独立可做的下一组行情查询排到所有工具修复之后，是评审方 A 的派工问题。[第 18 轮结果](../018/review-report.md#第-18-轮正式评审--2026-11-27) · [第 19 轮派工](repair-prompt.md)

证据错配会影响最终覆盖数，通用检查点顺序、身份观察和收尾通知会影响原 11 项的验收。这些缺陷都需要修复。行情页的标的搜索、详情和 K 线读取已有 Java 路由，前两项也有已注册的 Python 路由。准备固定行情种子、发起真实只读请求并留存逐项 HTTP、SQL 和事件记录，可以与三个返修项并行。等逐映射证据核验通过，再合并计数。提前取得的失败对照也能定位具体的端点差异。[行情前端调用](../../../../apps/web/src/features/markets/api.ts#L37) · [逐映射索引](evidence/index/evidence-index.json)

第 20 轮同轮改派。前三项承接原返修，第四项验收上述行情链路的三个 Java 映射及其中两个双端对照。按方法、完整路径和代表性场景分别给出通过证据或差异，四项都通过才接受本轮。旧派工保留用于追溯，实际接单以批次活动指针为准。[第 20 轮提前评审](../020/review-report.md) · [新版派工](../020/repair-prompt-v2.md) · [批次状态](../../state.yaml)
