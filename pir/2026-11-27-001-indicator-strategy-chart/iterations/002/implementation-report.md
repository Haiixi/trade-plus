# 实施报告

## 状态
COMPLETED

## 摘要

第 2 轮（交付优先级 P0，缺陷修复，来源第 1 轮 `CHANGES_REQUESTED`）的五项必达结果 E1–E5 全部由代理 B（主会话）自验 **PASS**。

- 实施全部委派 `implementer` 子智能体，串行派工，同一时刻只有一名写者；主会话逐项做执行验收，把发现的问题发回同一实施者在本轮内修复（E1 三轮、E4 三轮，E2、E3、E5 各一轮）。
- 最终状态由主会话亲自复跑修复提示词点名的全部验证命令，并亲自拉起本地后端跑了一遍完整的真实浏览器端到端（15/15 步、130 条行为断言通过）。
- 未做任何 git 提交、暂存、推送或回退；HEAD 仍为 `85dbcab`。未访问实盘。
- 需要评审者知悉的主要事项：E4 的渲染路线与评审建议的方向不同（研究折线由库内序列改为自绘图元），详见「关键决策」第 5 条与「相对于提示词的偏离」第 1 条。

## 工作区与基线

- 任务 ID 和相对批次路径：`2026-11-27-001-indicator-strategy-chart`，`pir/2026-11-27-001-indicator-strategy-chart`
- 本地任务根目录：`C:\Users\13673\Documents\WorkSpace\dilco\haiixi\trade-pulse`（仓库根；Windows 11，Git Bash）
- 提示词基线版本：原始 `ae7ce499c592692303375f4d938ceedac4f4977d`，原稿 `7e36ee3c9029866b49acc31df2250848ca367bb3`，本轮预期 HEAD `85dbcab0a9df1445bcd8bf5ffa6c318de4e3d568`
- 当前版本：HEAD `85dbcab0a9df1445bcd8bf5ffa6c318de4e3d568`，分支 `features/261127_indicator-strategy-optimization`，暂存区为空，本轮无新提交
- 已有未提交文件：首轮留下的 56 个产品/测试/API 文件（8 个修改、48 个新增）加批次文件。接手时与 `evidence/final/workspace-files.sha256` 逐项一致（107 项中 106 项一致，仅 `state.yaml` 因阶段变更不同）。该首轮清单保持原样未改，本轮修改了其中的文件，所以不再与当前工作区一致；当前工作区的完整摘要见 `evidence/iter-002/workspace-files.sha256`。
- 本任务负责的修改文件：见下表。工作区里其余未提交文件属于首轮成果，本轮未触碰。
- 生成的 PIR 文档：本报告；`state.yaml` 的本轮进度字段；`evidence/iter-002/` 下的 e1–e5 证据、`workspace-files.sha256`；`evidence/iter-002/checkpoint.md` 文首的更正说明。

## 修改文件

全部条目均为未提交的工作区字节。批次目录下的路径省略前缀 `pir/2026-11-27-001-indicator-strategy-chart/`。

**源码、测试与协议**

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `apps/web/tests/browser/evidenceRedact.mjs` | 第 2 轮 E1 新建。URL 清洗、自由文本清洗、凭据计数、落盘前守卫、WS 连接记录；只用 Node 内置模块 | `1ca0251ca1b4885557999e2539bf5d9bce0ff4d26fe1c156bd09701be536ca56` |
| `apps/web/tests/browser/evidenceRedact.test.mjs` | 第 2 轮 E1 新建。21 个单测，全部使用合成令牌 | `9b88fb491651d99015eaa726175d66ebb4df3155d14cda8f6a600c2f2a331fcf` |
| `apps/web/tests/browser/chart-studies.e2e.mjs` | 首轮新增；第 2 轮 E1（采集清洗、标准输出清洗、落盘守卫）、E3（`REFERENCE_CSV` 指向修正样本）、E4（S4 强制缩放与对齐、S11a 受控缺口、S11b 预热退出）修改 | `a8db8395f731921c37b13a2f6ca62849d502af1954f784d70f74aec0577bcb5c` |
| `runtime/python/tradepulse_runtime/chart_scripts/supertrend_special_patterns.py` | 首轮新增；第 2 轮 E3 修改。上下轨各按两支析取独立求值；新增状态键 `prev_new_high` / `prev_new_low`，按原稿求波段终结 | `2d2f5217685556e1c05b6ab1dc8baddaa5b3b23e7744ba88d0f8647f4ca74d5e` |
| `runtime/python/tests/test_chart_supertrend_reference.py` | 首轮新增；第 2 轮 E3 修改。两处跟随旧实现的断言按原稿重新推导后更新 | `c011099988fd9d4e13edb08fb4e4baf4a5d34af21219e2912145d1d8ee31a647` |
| `runtime/python/tests/test_chart_supertrend_counterexamples.py` | 第 2 轮 E3 新增。9 个用例：预热例、129 根反例、空头侧镜像反例、缺值与 checkpoint 恢复 | `2196c68e8e9018d09db48da3b7ea5d3d8620263507b7ee14ffe46d15ead58dde` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/config/PythonWorkerEnvironments.java` | 第 2 轮 E2 新建。两条 Python worker 通道共用的环境白名单单一来源 | `1f38dfe6be9878526414813ace657bca08e874a064440bdfedd1e295d0708adc` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/service/ChartPythonClient.java` | 首轮新增；第 2 轮 E2 修改。白名单与 PYTHONPATH 解析改为委托共享类，保留 `ENV_ALLOWLIST_UPPER` 引用 | `be890cdfefa78170091905910ea332c3796ee6b1f6981c605f0caba01d9c24c4` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/indicator/service/IndicatorRuntimeClient.java` | 已跟踪文件（首轮未改）；第 2 轮 E2 修改。`runProcess` 先清空环境再灌白名单；进程超时改为可配置（生产默认 30 秒不变）；标准输出改为并发排干，使超时终止生效 | `e02651b9372bca93563d9ff7c35d2429c08aa6c6c7606d576ece88865432806d` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/ChartPackageIsolationTest.java` | 首轮新增；第 2 轮 E2 修改。新增 1 条守卫：两侧客户端共用单一白名单来源、既有指标 worker 不再继承环境 | `cc707ac521f322ab76b1db2b33e233e749d4cb4d0cd0cdf2bdb0d983f3a86d67` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/service/ChartWorkerEnvProbeMain.java` | 第 2 轮 E2 新增。受控子 JVM 的探针入口（仅测试使用） | `7c6b0e08a283e7bead6d4dbbc33acec9754bbc61c3950a53e9bfb54a2a96879d` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/service/ChartComputeWorkerIsolationProbeTest.java` | 第 2 轮 E2 新增。3 个用例：两个 worker 隔离加阳性对照、HTTP 配置与两种回退、挂起 worker 被强制结束 | `432f44ff57ae4b2fac55c2b887118f568be361f95eb9acc4cd532f16c923b4df` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/service/ChartV1IndicatorNumericContractTest.java` | 第 2 轮 E2 新增。1 个用例：隔离前后 v1 计算输出逐值相同 | `8e76e71d5f315495ff2625f1baff267ae906243b47d4c9741bfedb8250386700` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/service/ChartIncrementService.java` | 首轮新增；第 2 轮 E5 修改。`fold` 只对最终发布窗口内的 bar 发 `candle.upsert`；study 状态变化时产出 `study.status` op | `58fbe459c58373744dcadc93fb5c657b55f5170ad8d6852d2082d41a3d43bbfd` |
| `tradepulse-bootstrap/src/main/java/com/tradepulse/chart/ws/ChartWsFrames.java` | 首轮新增；第 2 轮 E5 修改。新增 `studyStatus(...)` 装配器 | `0cb267642a745ba7dc5bd54523f47c0ea84e77e776f8109be4087c56e752f788` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/ChartWsTestSupport.java` | 首轮新增；第 2 轮 E5 修改。测试客户端模型支持 `study.status` | `c2edfa974631b0abbdd27f6783dda5b96445c218f72cea20de40793c324f0d30` |
| `tradepulse-bootstrap/src/test/java/com/tradepulse/chart/ChartIncrementFoldEndStateTest.java` | 第 2 轮 E5 新增。4 个用例：上限 2 加 3 根、上限 2000 加 2001 根、预热 125/120 加 1 根、归档 420 加 26 | `cb2776aaad3d28d47d839eaa96e2c0a06a3cb4d0d12a67abefe00b711054f309` |
| `apps/web/src/features/markets/chartStudiesApi.ts` | 首轮新增；第 2 轮 E5 修改。补丁 op 类型加入 `study.status` | `67348f8065588ea0e0c6ecff06d8e0d6a4c7342a3f1100d9bf384946a2f21c93` |
| `apps/web/src/features/markets/chartStudyState.ts` | 首轮新增；第 2 轮 E5 修改。`applyPatch` 处理 `study.status` | `22e95076e61c1930401f84be8033f0cefb306d39fce6c22e6ffcf8a5081dcd0f` |
| `apps/web/tests/chartStudyState.test.ts` | 首轮新增；第 2 轮 E5 修改。新增 2 个 `study.status` 用例 | `1a0144c1350e52723eef27fd05f008b623fb3adcc2ef6f807854c796d498cfa7` |
| `apps/web/tests/chartIncrementFold.test.ts` | 第 2 轮 E5 新增。用真实的 `applySnapshot` / `applyPatch` 回放 Java 侧写出的夹具 | `bb62f6df4efa5c4de01da0f9cfa942a9be2d4e8050419b2f3c3a431f5ef264a2` |
| `docs/superpowers/api/2026-11-27-indicator-strategy-chart-api.md` | 首轮修改；第 2 轮 E5 再修改。补丁 op 清单与 `study.status` 的发送时机、补发语义 | `16e295cc9c255ef8a5e450d2b24a534f9fdbfb1e0925380e5fe3e06bb4a6bd32` |
| `apps/web/src/features/markets/chartStudyRender.ts` | 首轮新增；第 2 轮 E4 修改。序列视图增加 `values`（时间到有限值的表） | `56c8ecae1a8fec9919d4b909986ff6507ab623c6252488498dd7b17809862a0b` |
| `apps/web/src/features/markets/components/CandleChart.tsx` | 已跟踪文件（首轮修改）；第 2 轮 E4 再修改。研究折线改由图元绘制；不画线的量程载体序列（可见性跟随图层开关）；全量内容签名守卫；用 `requestUpdate()` 触发重绘 | `d0f605ef0f6eddfc4e00b22d81fcbaf086cfc5ebadd1615ba0bb25ed859ae651` |
| `apps/web/tests/chartStudyRender.test.ts` | 首轮新增；第 2 轮 E4 修改。增加 `values` 表的断言 | `8f0fb04b895b8e5464be3a8c3a151c5483f6848ac51c0e92e7681552e4d76fff` |

**就地清理的首轮证据（第 2 轮 E1）**

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 |
|---|---|---|
| `evidence/r2/final-run/evidence.json` | 第 2 轮 E1 就地脱敏。每份 13 条 WS 连接 URL 去掉查询串并补 `queryKeys`；登录令牌 11 处与 HMR token 2 处清零；其余验收事实逐值不变（每份少 2640 字节、多 13 行） | `31267c2893ad3a5261f53156bb4e3b9761875c4273244b78bc5d20f060be6966` |
| `evidence/r2/implementer-final-runs/out-final-1.evidence.json` | 同上 | `fbe8ed317072b44ed8b7a838f303eb4a78a6cfea6044709100c7fe951eeabdbc` |
| `evidence/r2/implementer-final-runs/out-final-2.evidence.json` | 同上 | `8d6780c15646272703537ea3bac4800112958b0b1c2a2749e1e88a9267a5b506` |

**本轮证据（第 2 轮新建）**

截图与探针原始报告数量较多，逐个摘要见 `evidence/iter-002/workspace-files.sha256`。

| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 |
|---|---|---|
| `evidence/iter-002/e1/redact-evidence.mjs` | E1。可复跑的定点清理脚本，写回前做值等价与行级 diff 断言 | `89bc39d6c37c4a0979850c3aa2e4c04c0be1d01365fc79ff4072c7d27c95cfd2` |
| `evidence/iter-002/e1/scan-batch.mjs` | E1。批次目录与 `apps/web/tests` 的凭据扫描，只输出计数 | `b2e20fbfccfe1525c7df426d6794e3519ddc44cc0e2ce1b0b3400a42e269858f` |
| `evidence/iter-002/e1/redaction-log.txt` | E1。清理前后摘要与计数、等价性校验、验证命令、两轮验收修复记录 | `0582b6e74a42d7ec537c85925b31b2faec4f59c2139d32a1d504ffe7df20bb10` |
| `evidence/iter-002/e2/probe-result.txt` | E2。探针结果表（隔离后与阳性对照）、HTTP 配置、可终止性 | `2560193fe8a13a2ecc52218898ff48e23659f8b299b099ea991895ee5850d1dd` |
| `evidence/iter-002/e2/mvn-summary.txt` | E2 | `6cfdfce7dc92ced8f22a14fbdf34635994f42e51fbe15941ecbc6c6e0315596f` |
| `evidence/iter-002/e2/change-notes.txt` | E2 | `09d52bb87f803d902e5a5b972b15e01d6501dab96a5e4d07039c0ef8f5a17bb9` |
| `evidence/iter-002/e2/probe-raw/`（13 个文件） | E2。探针的机器输出，只含键是否存在的布尔值 | 见清单 |
| `evidence/iter-002/e3/pytest-summary.txt` | E3 | `1d9f7063ac52443101e46f5532aadab1a37804dc4bf6053ed35a242d2d5c77e2` |
| `evidence/iter-002/e3/expected-vs-actual.txt` | E3。预热例、129 根反例、空头侧镜像反例的逐根期望与实测对照 | `5e11f510d492fbd8ef089250a0869e56e6b0c6d3ab48a3c01ecce5b056a2dd2f` |
| `evidence/iter-002/e3/reference_run.csv` | E3。修正后的固定 1,500 根逐根序列 | `316e80dd5448f20be70314d52e592fd83be6e2978f908ccc31c6bc216db6526c` |
| `evidence/iter-002/e3/reference_summary.json` | E3。修正后的摘要 | `4623ad6f55809190c61a220aa929653eb8797e05ee848c77f122d3f77b6e0b8e` |
| `evidence/iter-002/e3/diff-vs-r1.py` | E3。可复跑的首轮对照脚本 | `b414d9198a6ea253759a685cc560da615249cd2a7fa396f4735c25eb781fa143` |
| `evidence/iter-002/e3/diff-vs-r1.txt` | E3。相对首轮的差异 | `8b689b4a84cf372d6c155a3d2d76d2ec76e80662b8f828811195d1b532e18add` |
| `evidence/iter-002/e5/fold-result.txt` | E5。四个场景的预期与实测对照 | `52aa61c43904a36d66031e9e5316f071fc05881b5ca952e0c51a0267447c9644` |
| `evidence/iter-002/e5/mvn-summary.txt`、`node-summary.txt`、`web-build-lint.txt` | E5 | 见清单 |
| `evidence/iter-002/e5/change-notes.txt` | E5 | `3b3eddf00e06974c5ee9f54d02c0b1d89fd04eeb7475a1fd8e05bf597ddc578d` |
| `evidence/iter-002/e4/gap-probe.txt` | E4。受控缺口与单点的逐列像素数、真实策略的缺口、图层开关与量程 | `66709d68e11f9e97a9da1c64a28b2bf70a41e38a41ee2a609ac90ed5a81572ad` |
| `evidence/iter-002/e4/zoom-alignment.txt` | E4。缩放前后跨度与对齐 | `d6911ae94e53a42f82eb1ac9e8e86d09e7c93a8bf4474537e470f776e332d51a` |
| `evidence/iter-002/e4/warmup-exit.txt` | E4。预热退出前后的面板文本与补丁 op | `998ffc5305cdd54de3fe726e4a66525111026c8b245cc20cef53d733e6b93b12` |
| `evidence/iter-002/e4/run-summary.txt` | E4。运行汇总 | `22007162635bdf16e453d821910a3445c50727d3c4e2baa8ba59cec9f36fb478` |
| `evidence/iter-002/e4/change-notes.txt` | E4。路线、改动与新增断言 | `482505d2eaf721af7b49642116ea2a82013d2460b957a6ad0874d43868eebc84` |
| `evidence/iter-002/e4/lwc-repro/`（5 个文件） | E4。不含产品代码的独立最小复现：库本身在多段 LineSeries 与重复 `setData` 下的行为 | 见清单 |
| `evidence/iter-002/e4/final-run/`（36 个文件） | E4。收尾前的两遍运行，保留作历史 | 见清单 |
| `evidence/iter-002/e4/final-run-v2/`（38 个文件） | E4。实施者在收尾后的两遍最终运行 | 见清单 |
| `evidence/iter-002/e4/acceptance-run/`（19 个文件） | E4。**主会话**在最终工作区状态上亲自运行的一遍 | 见清单 |
| `evidence/iter-002/workspace-files.sha256` | 本轮结束时全部未提交文件的摘要清单 | 清单不包含自身 |
| `evidence/iter-002/checkpoint.md` | 接手初期的检查点；本轮只在文首加了更正说明 | 见清单 |
| `state.yaml` | 本轮进度字段；随后置为 `READY_FOR_REVIEW / IMPLEMENTING` | 见清单 |
| `iterations/002/implementation-report.md` | 本报告 | 清单不包含本报告 |
| `result.txt`（仓库根） | DELETED。实施者从错误目录执行复现脚本时留下的 790 字节报错输出，主会话删除 | DELETED |
| `evidence/iter-002/e4/lwc-repro/serve.log` | DELETED。实施者起静态服务时留下的 13 字节日志，主会话删除 | DELETED |

## 关键决策

- **派工顺序 E1 → E3 → E2 → E5 → E4。** E3 的修正输出是 E5 期望值的依据；E4 的真实浏览器复验要在其余修复落位后最后跑。
- **E3 的独立期望由主会话重算。** 接手检查点里的 129 根手算表，`upperBand` 一列在第 123–126 根是笔误（写 100.71，应为 100.9891、100.98019、100.972171、100.972171）。主会话对照 Pine 原稿逐格重算，并用修复前的实现只读实跑确认「非缺陷部分」。另构造了一个空头侧镜像反例（每根价格按 200 − p 镜像），用来覆盖对称的前低分支：修复前漏发 10:40 的 closeShort，修复后发出且仓位归零。
- **E2 的隔离落在 `IndicatorRuntimeClient.runProcess`。** 它是既有指标本地子进程的唯一启动点，`compute` / `validate` / `transpile` 都经过这里，图表的快照、增量、改参、回放自动全覆盖，不依赖各调用点记得隔离。白名单只有一个来源 `com.tradepulse.config.PythonWorkerEnvironments`，`chart` 与 `indicator` 都可以依赖 `config`，反向不成立。
- **E5 的 `study.status` 只在状态变化时发出。** 补丁语义是最小差量；重放缓冲保存补丁原文，补发后按序归并与不重连一致，快照仍是权威状态。验证链路要求接真实前端归并函数：Java 侧经真实服务与真实 WS 帧产出补丁并写成夹具，Node 侧用真实的 `applySnapshot` / `applyPatch` 逐值对照。
- **E4 的研究折线改由自绘图元绘制。** 每条折线是挂在蜡烛序列上的图元，按蜡烛时间查值表：有值连线，空值断开，孤立单点画圆点；另配一个不画线的库内 `LineSeries` 只承担价格量程，其可见性跟随图层开关。理由：仓库实际安装的 lightweight-charts 5.2.0 没有 `LineType.WithSegments`，单个 `LineSeries` 会跨空白点连线；图元让每条折线保持单一绘制路径，不随段数增长库内序列。**多段 `LineSeries`（每段一个序列）是可行的备选**，本次未采用。
- **E4 中一次错误诊断的纠正。** 实施者最初以「库对重复 `setData` 存在渲染损坏」为由放弃多段方案，并保留了一份最小复现。主会话审阅发现该复现把除第一个序列外的所有段都刷成了同一种颜色，所谓的「段丢失」其实是变色；只改这一行后 5 轮重复 `setData` 各段全部还在、位置稳定。已要求并确认实施者修正复现、改写注释与批次文本。产品代码与证据里不再有「库存在渲染损坏」的表述。
- **E1 的清洗规则。** 查询密钥的值字符集覆盖 base64、base64url、百分号编码，键名大小写不敏感，值最短 4 个字符（避免散文与模板误报）；驱动的标准输出与 HTTP 请求采集在源头清洗；一切落盘文本经 fail-closed 守卫写出。

## 本轮必达结果自验

下表的「实测」均为主会话在最终工作区状态上亲自复跑或亲自核对的结果；实施者的原始输出见各证据目录。

| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| E1 证据脱敏 / 首轮交接要求 | 驱动采集点与守卫；清理脚本 `evidence/iter-002/e1/redact-evidence.mjs`；仓库根 `node --test apps/web/tests/browser/evidenceRedact.test.mjs`、`node --check apps/web/tests/browser/chart-studies.e2e.mjs`；批次目录下 `node evidence/iter-002/e1/scan-batch.mjs` | 预期：采集时不记录查询串的值；三份原件登录令牌与 HMR token 清零且其余验收事实逐值不变；新旧证据无凭据。实测：三份各 11 + 2 → 0 + 0，每份少 2640 字节、多 13 行，值等价与行级 diff 断言通过；单测 21/21；`node --check` 退出码 0；批次目录与 `apps/web/tests` 扫描 `unexpectedHits=0`（117 个文本文件），主会话另做的严格 JWT 扫描 0 命中；真实浏览器验收运行记录的 24 条 WS 连接均不含查询串。eslint 配置不覆盖 `.mjs`，对这三个文件是空通过，已如实记录 | PASS | `evidence/iter-002/e1/`；`evidence/iter-002/e4/acceptance-run/evidence.json` 的 `wsConnections` |
| E3 Pine 逐根计算 / AC-01 | `runtime/python` 下 `PYTHONUTF8=1 ../../.venv/Scripts/python.exe -m pytest -q` 点名 7 个文件加 `tests/test_chart_supertrend_counterexamples.py`；对照 `evidence/iter-002/e3/reference_run.csv` 与 `diff-vs-r1.txt` | 预期：预热例上轨 `[0, na×8, 112]`；129 根反例 10:25 发 reversalUp 与 openLong、10:40 发 closeLong 且 `long_count=0`；对称的前低分支；缺值与 checkpoint 恢复；整段与逐根一致；修正后的固定 1,500 根。实测：全部一致，主会话以独立期望复算零差异；pytest 181/181（新增 9 个用例）；修正后的样本相对首轮只有第 1–8 根的 `upperBand` 与 `bear` 由 0.0 变为空值，六类事件共 183 个、锚点不变 | PASS | `evidence/iter-002/e3/` |
| E2 全部图表计算入口隔离 / AC-02 | 仓库根 `mvn -pl tradepulse-bootstrap "-Dtest=Chart*Test,CandleNotifyListenerApiTest,MarketdataWsHandshakeInterceptorTest,CustomIndicatorApiTest,StrategyApiTest" test`；`ChartComputeWorkerIsolationProbeTest`（受控子 JVM、真实进程探针、阳性对照、HTTP 桩）；`ChartV1IndicatorNumericContractTest`；`ChartPackageIsolationTest`；`ChartStudiesNoTradeSideEffectsApiTest` | 预期：`PG_DSN`、`SPRING_DATASOURCE_PASSWORD`、`PGPASSWORD` 与交易命名空间变量不进入两个 worker；HTTP 请求不携带标志值，两种回退后仍隔离；挂起的 worker 被强制结束；v1 数值契约不变；既有回归通过。实测：五个合成标志在策略 worker 与既有指标 worker 均不存在，阳性对照全部可检出；本地桩服务捕获 2 条请求，不含任何标志值；桩返回 500 与不可达两种回退后探针仍全为不存在；挂起的假模块 2 秒超时后被结束并以 pid 验证；隔离前后 40 根 SMA 逐值相同；该类回归 77 → 86（E2 新增 5、E5 新增 4），BUILD SUCCESS | PASS | `evidence/iter-002/e2/` |
| E5 收盘增量与重算同终态 / AC-01 | `ChartIncrementFoldEndStateTest`（真实服务、真实 WS 帧、正常通知路径，夹具写入 `tradepulse-bootstrap/target/chart-fold-fixtures/`）；仓库根 `node --experimental-strip-types apps/web/tests/chartIncrementFold.test.ts <夹具目录>`；前端单测六个文件 | 预期：已有 2 根、上限 2、同批新增 3 根 → 恰好 2 根；已有 2,000 根、上限 2,000、同批新增 2,001 根 → 恰好 2,000 根；都与固定起点重算逐值一致；预热用例（上限 125、120 根再收 1 根）补丁后、补发后、快照均为 ready；420 根起步逐根收 26 根与固定起点一致并对照修正后的样本；重复补丁被忽略。实测：四个场景全部通过，主会话用自己跑 Maven 产出的夹具回放四个场景均通过；Node 单测 34 通过、1 个为未带夹具参数时的设计内跳过；真实浏览器中 120 根时面板「预热中」，补 1 根后收到 `study.status` 为 ready 的补丁，面板变「就绪」 | PASS | `evidence/iter-002/e5/`；`evidence/iter-002/e4/acceptance-run/warmup-exit.txt` |
| E4 真实主图断线及缩放 / AC-01 | 仓库根先启动后端（`SPRING_DATASOURCE_URL="jdbc:postgresql://127.0.0.1:25432/tradepulse_e2e" mvn -q -pl tradepulse-bootstrap spring-boot:run`），健康检查 UP 后 `node apps/web/tests/browser/chart-studies.e2e.mjs --out pir/2026-11-27-001-indicator-strategy-chart/evidence/iter-002/e4/acceptance-run`；`apps/web/tests/chartStudyRender.test.ts` | 预期：受控七根值两段可见、中间三列 0 像素；同类取值分段检查；真实组件与产品入口下断线、两组填色、隐藏 HL2、两种形态与四种开平、同根顺序；强制有效缩放且线与标记仍对齐；移除、切换标的、切换周期无残留；仅脱敏证据。实测（主会话亲自运行）：15/15 步、130 条行为断言通过、退出码 0；探针墨迹只在第 13、14、18、19 根（56、42、46、59 像素），三根缺口列为 0，两段之间整段为 0；孤立单点圆点各 23 像素；真实策略 11 处缺口内 0 像素、两侧段端有墨迹；真实滚轮 8 格，可见根数 300 → 140；缩放后与平移后采样列与事件锚点对齐；取消勾选两层后蜡烛纵向跨度占比由 0.048 升到 0.699，重新勾选恢复；`npm run build` 通过。实施者的 `final-run-v2` 两遍同为 15/15 步、130 条断言 | PASS | `evidence/iter-002/e4/` |

**补充复验（最终状态，主会话 18:12–18:18 亲自运行）**

- `pytest` 点名 8 个文件：181 passed，退出码 0。
- Maven 点名回归：86/86，BUILD SUCCESS。
- `node --experimental-strip-types --test` 六个前端单测文件：35 个用例，34 通过、1 跳过（设计内）、0 失败。
- `node --test apps/web/tests/browser/evidenceRedact.test.mjs`：21/21。
- `npm run lint`（`apps/web`）：退出码 1，2 error 与 3 warning 全在本轮未触碰的文件（`assistantContent.ts`、`IntradayTrendChart.tsx`、`AuthContext.tsx`、`IndicatorsPage.tsx`、`StrategiesPage.tsx`），与首轮记录一致。
- `npm run build`（`apps/web`）：退出码 0。
- 批次目录凭据扫描 `unexpectedHits=0`；运行结束后后端、Vite、Chrome 均已停止，8080 与 5173 不再监听。

**未运行的检查及原因**

- 全量 Python 套件与全模块 Java 套件：修复提示词只点名具体文件；首轮已记录全量的既有失败，本轮未复跑。
- 有界面浏览器、像素比 2 及以上：本轮只在无界面 Chrome、像素比 1 下验证。

**外部阻塞**：无。

## 阶段进度

- 本轮交付优先级 P0，类型缺陷修复，分母 5。B 自验首次实测通过 5/5：E3、E2、E5 一次通过；E1 在两轮同轮返修后通过；E4 在两轮同轮返修后通过。
- 批次整项：AC-01 与 AC-02 对应的 R1–R4 缺陷均已修复并自验。是否满足两条验收标准的全部退出条件，待 A 独立核验；B 不自行计入批次通过数。AC-03、AC-04 待派，AC-05 至 AC-12 待后续交付。
- 用时（均有记录的起止时间，UTC+8）：

| 项 | 派工 | 首次返回 | 同轮返修 | B 验收通过 |
|---|---|---|---|---|
| E1 | 11:25 | 11:34 | 两轮，约 11:40–11:46 | 11:49 |
| E3 | 11:52 | 12:07 | 无 | 12:10 |
| E2 | 12:14 | 12:29 | 无 | 12:33 |
| E5 | 12:35 | 12:56 | 无 | 13:00 |
| E4 | 13:01 | 17:06 | 两轮，17:10–17:59 与 18:00–18:05 | 18:18（含主会话亲自运行端到端） |

- E4 的用时远长于其他项，主要花在渲染路线的探索与一次错误诊断上（见「关键决策」最后一条）。

## 相对于提示词的偏离

1. **E4 的渲染路线。** 评审与检查点的方向是「按连续段拆成多个 `LineSeries`，单点段画圆点」。实际采用自绘图元加量程载体，理由见「关键决策」第 5 条。多段 `LineSeries` 经独立最小复现证实可行，本次未采用。
2. **E2 的覆盖面比提示词的字面范围大。** 提示词要求修复「图表内两种来源」的计算边界；实际隔离落在 `runProcess`，指标管理入口的 `validate` / `transpile` 的本地子进程也被一并隔离。这些入口的公开 API 与结果未变，数值契约有专门测试。另外为满足「计算可终止」，把该客户端的进程超时改为可配置（生产默认值不变），并把标准输出改为并发排干。
3. **E3 调整了浏览器驱动的参考样本指向。** `REFERENCE_CSV` 改为指向修正后的 `evidence/iter-002/e3/reference_run.csv`，首轮样本保持原样供对照。
4. **E4 新增了两个端到端步骤和一份独立复现。** S11a（受控缺口与图层开关）、S11b（预热退出）；`lwc-repro/` 含一份 821 KB 的库副本，用于让复现自包含。
5. **主会话直接做的改动，未经 implementer。** `state.yaml` 的进度字段；`checkpoint.md` 文首的更正说明；本报告与 `workspace-files.sha256`；删除两个杂散文件（见修改文件表末两行）。
6. **接手方式的更正。** 交接包记录的状态是 `IMPLEMENTING / BLOCKED`，实际工作区已被 11:05 的会话改为 `IMPLEMENTING / IMPLEMENTING`，但该会话派出的实施者在 11:11:26 因额度失败且未处理结果。主会话核对工作区未被改动后接续，并把过期的状态记录改正。

## 未解决问题与风险

- **E4 渲染路线的外观与性能未做对照。** 自绘折线与库内序列（例如均线）在抗锯齿与高像素比下的外观没有做像素级对照；对后续 AC-03 渲染预算的影响未测。
- **E4 证据与最终代码的对应关系。** `final-run-v2` 两遍运行时 `CandleChart.tsx` 的摘要以 `8a03a643` 开头，最终摘要以 `d0f605ef` 开头，差异仅为注释（实施者声明，主会话阅读确认）。主会话的 `acceptance-run` 是在最终状态上运行的。`final-run/` 是收尾前的运行，保留作历史。
- **既有问题未处理。** `npm run lint` 的 2 error 与 3 warning 位于本轮未触碰的文件；全量 Python 套件的既有失败；eslint 配置不覆盖 `.mjs`。
- **E1 规则的边界。** 长度小于 4 的查询密钥值不会被匹配；HTTP 请求体里非查询串形态的凭据依赖落盘守卫拦截，而不是清洗。首轮在系统临时目录留下的含登录令牌的副本（`tp-e2e-*`、`tp-r2-*` 等）位于任务根目录之外，未处置，待用户决定。
- **E2 的远程服务边界。** 配置通用 Runtime 时，远端服务自身的环境不在本仓库代码路径内；本轮验证了请求不携带标志值，以及两种回退后的本地隔离。
- **E5 的状态 op 语义。** `study.status` 只在变化时发出。客户端若错过该帧，依赖重连补发或快照纠正；补发路径已验证。
- **真实策略第 0–9 根的缺口不会发布到图表。** 后端只发布计算下标不小于预热根数的点，所以这一处缺口无法在真实会话上逐像素复验，由受控探针等价覆盖。

## 建议评审重点

- E4 的路线取舍：自绘图元加量程载体，还是改用多段 `LineSeries`。两条路线都能通过当前的像素断言；前者绘制路径单一，后者使用库内渲染、代码更少。请结合 AC-03 的渲染预算工作判断。
- E2 把 `validate` / `transpile` 的本地子进程一并隔离是否可接受。
- E5 的 `study.status` 语义与重放。
- E3 的两处期望来源：检查点笔误的更正，以及新增的空头侧镜像反例。
- 复跑入口：`ChartIncrementFoldEndStateTest` 的夹具在 `tradepulse-bootstrap/target/chart-fold-fixtures/`；端到端的启动命令见自验表 E4 一行。所有证据均已脱敏，可用批次目录下的 `node evidence/iter-002/e1/scan-batch.mjs` 复扫。
