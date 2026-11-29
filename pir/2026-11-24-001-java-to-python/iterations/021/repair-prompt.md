Prompt status: READY

# 第 21 轮 · 修复逐场景证据归属，让行情客户端读到 Python 日线

你是实施者 B。任务 ID 为 2026-11-24-001-java-to-python，根目录为你当前会话的 trade-pulse 仓库，批次为 pir/2026-11-24-001-java-to-python/。这是 PIR 2.3.0 自行规划的缺陷修复轮，同时交付一组 P0 业务增量。来源为第 20 轮 iterations/020/review-report.md 末尾的正式 CHANGES_REQUESTED（3/4、89/100）。原方案 plan.md 及七项 AC 继续有效，交付次序见 iterations/021/plan-v2.3.md。本文中的 iterations/ 路径均相对批次根。目标是让现有客户端、会话、V28 数据和 worker 在 Python 独立接管 8080 后可继续工作并可切回 Java。

## 接单、基线与允许范围

1. 检查本地适用的 AGENTS.md、.cursor/rules/superpowers-docs.mdc、docs/superpowers/README.md 以及与行情域对应的 spec/API、Java 参照。读取 state.yaml，核对任务 ID、批次、iteration=21、来源评审和活动指针 artifacts.repair_prompt=iterations/021/repair-prompt.md。按指针读取落盘全文，与收到的派工一致且首行 READY 才接手。首轮 artifacts.implementation_prompt 仅用于追溯。旧轮、被替换或未生效的提示词、身份不符的来件，以及已送审、正在评审或已批准时，只读返回当前状态与已有报告。
2. 本轮从 ITERATING / CHANGES_REQUESTED 接手。同轮 IMPLEMENTING / IMPLEMENTING 按检查点和 next_action 继续。有 BLOCKED 时先核对原阻塞，仅当活动派工已就绪、恢复属 B 且实测解除才复验。基线或活动派工自身不一致时保留现状、轮次与报告指针，记录原阶段的 BLOCKED、原因和恢复动作。未开工不生成实施报告。完成核验后进入 IMPLEMENTING / IMPLEMENTING。
3. 运行 git rev-parse --show-toplevel、git branch --show-current、git rev-parse HEAD、git status --short --untracked-files=all。原始基线 8e84954aba4c6ad494aefc87c6c8448e21fc0dfb 干净，当前分支 codex/java-to-python-migration，预期 HEAD 5b55a52d94e4196ab6a0e2b4eeef5d395458dbba。iterations/020/evidence/b-acceptance/workspace-start.json、iterations/020/evidence/b-acceptance/modified-files.sha256及 iterations/020/evidence/review/workspace.json 记录已有内容与归属。020 清单中的 review-report.md 包含追加前的原报告摘要，可用 review/workspace.json 的 review_input 与该文件正式评审标题前的原字节核对。编辑前为实际涉及的脏文件记录差异片段和 SHA-256。保留先前 Python 实现、部署、测试与无关的 .zcode/、quant/ 工作。
4. 本轮允许修改 runtime/python/tradepulse_runtime/public_api/ 中实现、接入该 GET 直接涉及的路由、服务和存储，runtime/python/tests/ 中对应测试、OpenAPI 契约与 backlog，以及 iterations/021/ 的报告与证据和规定的 state.yaml 字段。索引/回放需要修改时基于 020 工具在 021/evidence/ 建立入口，保留所有历史运行、参照、源码快照和报告。Java、POM、历史 SQL、前端、部署、8091、采集器与其他 worker 为只读参照。不得读写敏感配置，所有运行使用临时测试身份、回环、独立的同种子 PG16 克隆；只清理本次取得的资源。无需提交、推送或生产操作。

## 本轮三项必达结果

交付优先级 P0，修复 **2 项**，原目标增量 **1 组**，合计 **3 项**。两项缺陷的严重性均为 P1。修复与日线采样可独立推进。合并阶段计数以前先检查各自原始证据。以前三轮的返修主要集中在成功标记能否证明具名观察。使用实际运行结果消除以下两类误判即可。

| 项目 | 对应原步骤与批次 AC | 输入、验证入口与退出条件 |
|---|---|---|
| 修复 1 · 缺失所需后端 | 步骤 1，AC-1/3/4 | 先运行 iterations/020/evidence/review/index-counterexamples.py 的第一个样本，在临时副本删除行情结果中全部 Python 后端、步骤、断言和覆盖。修复版的构建和独立校验均不得再接受两个品种 GET 的双端声明；可明确拒绝无效输入，或仅保留真实存在的 Java 观察并给出降级原因。在原始 020 输入上两个品种 GET 均有双端，公共 K 线只有 Java。正常原件应继续通过，其他路由的有效证据保留。 |
| 修复 2 · 场景与映射关联 | 步骤 1，AC-1/3/4 | 同一反例入口的第二个样本。保留 016 的原始日志和脚本，只将 checkpoints 的 input-matrix-parity 也关联到 candles。两条修复版工具都应拒绝或降级这条具体声明，保留 checkpoints 的 50 项矩阵和 candles 由其他运行支持的有效观察。输出可定位所用方法、完整路径、场景及各端的实际记录。对旧文本仅认可可以归属的部分。重跑 019 原四组输入、020 正常起止快照、100 映射契约及两种负例；不凭修改单一条登记或硬编码排除路由通过。 |
| 业务增量 · 搜索→详情→公共日线 GET | 步骤 1–3，AC-1/3/4 | 以 020 已冻结的 9 个 Java K 线样本为基线，在 Python 公共 HTTP 实现 GET /api/v1/marketdata/candles 的此次日线交付。在独立同种子库对照两端，另实际调用原客户端 fetchInstruments→fetchInstrument→fetchCandles，从列表响应取得 ID 并传给后两个函数。验证返回期望的日线，记录两个后端、请求、完整响应与数据库/通知观察。以下九个用例及消费链都通过，才计为该组 1/1。 |

**日线样本。** 以 iterations/020/evidence/marketdata-read/scenario_marketdata.py 的 ca01–ca09、其 latest.json 指向的原始响应及受控 reference.json 为输入。复用带已收盘 1d 数据、无行情、未知标的及 305 根日线的固定种子。依编号验普通查询、最近 3 根升序、仅 to 的严格上界、from/to 两端包含、空 items 与空 source/asOf、不支持的周期 400、未知品种 404、默认最近 300、显式 305。逐案比对状态、媒体类型、完整 JSON 字段/类型/空值、顺序、金额字符串精度及末条 source/asOf。用真实 Bearer、Java 25 和 Python 公共服务；先后从独立连接检查 instruments/categories/instrument_categories/candles 行数和内容、candle_updated 数，期望零写入零通知。保留既有的 17 个搜索和 5 个详情双端用例。表内这次通过的场景在索引中明确标出。原生其他周期、派生周期和其余边界继续在批次 P1 验收。

**客户端入口。** apps/web/src/features/markets/api.ts 的三个导出函数通过 shared/http 发真实 HTTP。可从只读的原模块用现有 apps/web/node_modules/.bin/esbuild 打包临时测试入口，显式注入本次回环基址并绑定临时身份；也可使用真实浏览器。捕获列表中本次选择的 ID、详情及 K 线查询中使用的同一 ID、显示/消费的已收盘 bar 和末条价格。纯手写三个 HTTP 请求只能支撑接口差分。整个 React 页面的验收保留在 AC-1。

## 复跑与计数

从仓库根以项目 venv 运行下列命令。前两项用于确认来源缺陷和真实基线；在 021/evidence/ 提供针对修改后入口的等效命令、被测文件与输入来源，分别保留原件正例及两个错误样本的退出码或明确的降级结果。Java 参照为 CandleController.list、CandleService.list 和 InstrumentCandleApiTest，Python 可复用 public_api 下 router_marketdata、marketdata_service、store 的现有读路径。B 自行决定实现细节。

```sh
e=pir/2026-11-24-001-java-to-python/iterations/020/evidence
py=runtime/python/.venv/bin/python
"$py" -B "$e/review/index-counterexamples.py"
"$py" -B "$e/index/build_evidence_index.py" --check
"$py" -B "$e/index/check_evidence_index.py"
"$py" -B "$e/checks/check-index.py"
(cd runtime/python && .venv/bin/python -B -m pytest -q -p no:cacheprovider tests/compat tests/test_public_api_marketdata.py tests/test_pir20_default_error_shape.py)
```

真实服务复用 iterations/020/evidence/marketdata-read/run_marketdata_read.py，将输出和成功指针指向新轮专属目录。原程序自持 /tmp/pir20-services.lock；依赖调用方持锁的 Java 引擎按 iterations/020/evidence/README.md 约定运行。固定 JAR SHA-256 为 be57b060336843e895c6f69f099247bbb8c9260cfb96a4f61b1c6eb0ddf6b017，iterations/020/evidence/java-baseline/java-artifact.json 记录来源。新位置从本机实际制品记录解析并核验身份；根据当前能力选择同等隔离的可复跑入口。记录真实运行的清理结果、定向测试、影响范围与未跑项。

本轮预期新增 1 个 Python 注册（31→32/100）、1 个有具名双端样本的映射（4→5/100），Java 已观察仍为 14/100（新增 0）。现有完整原件下的有效数与故意缺测的临时副本分别报告，不能用强行校准总数代替行级证据。若证据重分类则给出逐项依据和重算结果。本轮其余 P0（旧采集端检查点/投递、实际 worker 到 PAPER 成交、最小单写回切）待 A 按新计划派发。所有 P0 经 A 独立复核通过后才派 P1，七项原始发版标准继续按整项统计。

## 自验、检查点与送审

B 对三项分别给出 PASS/FAIL/SKIPPED/ENV_BLOCKED、预期与实测、命令、退出码和证据位置。同轮修复可修的问题并复验。PARTIAL 及有源码变更的 BLOCKED 检查点保存本轮已改文件、归属、SHA-256 或 DELETED，更新 workspace.current_revision、workspace.current_dirty_files 与具体 next_action。仅余外部依赖且等效途径均不可用时，保持 IMPLEMENTING / BLOCKED，写解除条件与恢复入口。全部 3 项有 PASS 证据才按以下完整骨架写入 iterations/021/implementation-report.md，置 READY_FOR_REVIEW / IMPLEMENTING，将 next_action 指向独立 A。B 的委派和复核仍属实施自验；B 只改本轮实施进度、阻塞、当前工作区及实施报告指针，评审/历史/下一轮指针归 A。报告及持久日志仅保留脱敏信息。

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
