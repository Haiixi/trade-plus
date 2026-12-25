# 行情主图指标与信号策略 · 接手实施计划

**交付目标**　在现有行情页把已有指标、可验证的 Python 指标和只发信号的策略叠加到同一行情时间轴。先用超级趋势完成收盘、历史和自动导入，再用 SMC 验证状态对象、多周期和盘中，最后完成负载验收与灰度回退。接手者负责从下面的第一项工作一直推进到 12 项验收收齐。各项通过后直接进入下一项，按普通工程流程记录测试、差异和外部依赖。

本计划是接手者的执行入口。原设计规定产品语义，API 文档说明已实现的协议与草案，原实施计划保留 G0–G5 的条目和依赖。两份原稿在 `docs/references/`。证据目录和历史评审只供取样、复验及追溯。按仓库根定位文件。[产品设计](../specs/2026-11-27-indicator-strategy-chart-design.md) · [API 契约](../api/2026-11-27-indicator-strategy-chart-api.md) · [原始 G0–G6 清单](2026-11-27-indicator-strategy-chart.md)

## 启动与已实现的能力

- 使用分支 `features/261127_indicator-strategy-optimization`。检查交接包 manifest 的 Git 基准与当前分支祖先关系，运行 `git status --short`。按仓库约定读取项目指令；涉及接口变更时同步同主题设计和 API。
- 行情页已有指标选择和策略私有导入，Java 提供编译、会话、快照、释放和收盘 WS，Python 含手工超级趋势，浏览器已有叠加、填充、断线和标记。进入 `apps/web/src/features/markets/`、`tradepulse-bootstrap/src/main/java/com/tradepulse/chart/`、`runtime/python/tradepulse_runtime/chart_compute.py` 核对实际实现。
- 已有可复用证据包括修正后的 1,500 根 5m 样本、六种事件、空值断线和真实缩放、合批收盘窗口、预热退出、重复补丁以及三种运行模式下的零写入探针。第 2 轮的逐项结论、反例和适用范围见[独立评审](../../../pir/2026-11-27-001-indicator-strategy-chart/iterations/002/review-report.md)。
- 运行环境以仓库 pom、Python 项目文件和 Web lockfile 为准。已测组合为 JDK 25、Maven、Python 3.12、Node 22、PostgreSQL 16、Chrome 和 Lightweight Charts 5.2.0。Python 可用仓库虚拟环境；跨机需重新安装依赖，Windows 使用 UTF-8。Java 测试使用 Testcontainers 或新建的隔离 PostgreSQL，配置 SPRING_DATASOURCE_*。端到端使用独立本地库、可访问的后端、Chrome 与 Vite，源码/令牌不得进入证据。

## 1. 恢复正确性与隔离（AC-01、AC-02）

1. **图表内的既有指标计算。** 从 `ChartStudyService.materialiseV1Study` 和 `ChartIncrementService.foldV1Study` 跟到 `IndicatorRuntimeClient.compute`。本地子进程已有白名单；成功 HTTP 在 `runtime/python/tradepulse_runtime/main.py` 的 `/v1/indicators/compute` 仍在服务进程线程执行。优先让图表的 v1 适配和 v2 策略都走受控、可终止的图表计算边界，保持旧 CRUD/数值 API。若选远端方案，须在远端实际建立同等隔离。以真实服务、良性 SMA 和可信宿主探针验证成功 HTTP、服务不可用与本地计算；仅记录合成键是否存在。验证超时后 worker 已退出且后续正常任务可用，快照、改参、回放与收盘增量均覆盖。
2. **分段绘图。** 从 `chartStudyRender.ts` 到 `components/CandleChart.tsx` 保留 `segmentId`。分别喂入 `[10,10,null,null,null,12,12]` 与 `[10,10,10,12,12,12,12]`，后一组段号 A,A,A,B,B,B,B。真实主图应画两条独立的水平段，中间无斜线，单点可见。填充同时遵守两侧的缺值与段边界。追加同一时刻两侧边界从 (8,12) 改为 (9,11) 的重绘检查，纵坐标固定，填色边界应随各自数值更新。复跑实际缩放、平移、切换、开关与清屏，检查所有六种标记及同根顺序。
3. **因果计算回归。** 固定 OHLCV、起点、参数和时区。从手工源码的上/下轨、前根 50 根极值、120 根量、TD 及仓位算起，比较整段、步进与同版本 checkpoint。10 根相同正价 K 线的上轨须为 `[0,na×8,112]`。129 根及镜像分别在 10:25 开仓、10:40 平仓，顺序与仓位可复核。严格利润阈值、序列起点与兼容性边界按末尾的审查补充一起验收。参考证据和独立期望不能来自同一段业务实现。
4. **整体验收。** 正常页面同屏挂一项已有指标与手工策略，校验两条断线、隐藏 HL2、两组填充、两个形态及四个开平信号。实际消费 WS，比较 2+3、2,000+2,001、预热 120+1、正常 420+26、重复及重连后的固定起点终态。在 OFF、PAPER、模拟 LIVE 的隔离库中挂图、收盘、改参、回放、重连和退出，交易写入、通知和订单调用均为零，受控阳性对照必须能命中。完成以上条件分别关闭 AC-01、AC-02。

## 2. 验证绘图预算与转译语义（AC-03、AC-04）

- **AC-03，G1.5/G5.3。** 在真实行情组件复用现有基准输入。每个图层一个绘图扩展，可见区裁剪，按样式批绘，预渲染标签，用实线段绘制虚线、点线按设计降级，十字线移动不重绘对象层。DPR 1 和 2 各跑 58、176、275、900、1,500 个同屏对象，加测 200/201/900/901。L0（≤200）全量目标 60 FPS，L1（201–900）交互 ≥30 FPS，交互中隐藏标签并简化线型，结束恢复；两档帧时间 p95 ≤33 ms。L2 显示提示、可关图层，隐藏标签、矩形留边并限制可见线数。事件仍完整计数，2,000 根末根更新并重绘 p95 ≤16 ms。保存机器、加速设置、DPR、负载、逐档计数和测量原始数据。旧基准 900 个对象仅 13.5/11.2 FPS，作为比较基线。
- **AC-04，G0.1/G2.1–2.2。** 核对 `tradepulse_runtime/transpile/pine_subset.py`、`indicator_transpile.py` 和原有调用方。只接受可证等价的模板、方向、过滤及条件分支；未知关键表达式返回含源行列的诊断。沿用 16 个语料，说明相对 12/16 生成基线的变化。上穿、下穿、增加价格条件三种探针逐根输出须体现差异，超出能力时明确拒绝。此项可在绘图基准运行期间独立推进。

## 3. 补齐兼容、自动导入和历史恢复（AC-05–AC-07）

| 验收 | 实施入口与工作 | 退出条件 |
|---|---|---|
| AC-05 · G1.2–1.4 | 指标/策略管理、chart REST/WS、私有产物与计算进程。接入只读用户源引用，策略取固定版本原文；按用户、源版本/摘要、参数固定运行身份。补齐设计的 compile、建会话、snapshot、history、release，与既有列表兼容。限制 CPU/内存、墙钟、并发及输出并回收 worker。 | 老记录、两个用户、同源不同参、编辑、撤权、缓存、超时与退出实测。v1 数值、主副图、管理 CRUD、交易订阅回归；不可适配的旧 Python/AISCRIPT 有源码诊断。 |
| AC-06 · G0.2/G2 | 支持完整超级趋势 Pine 原稿使用的类型、var、赋值、历史、分支、na/nz、ATR/RMA、滑窗和绘图调用。转为 Python，开平/告警输出为图表事件。对同根多事件保序。 | 正常导入完整原稿；锁定合约、场地、量价单位、复权、日历、参数、历史起点和源码摘要。手工与自动实现逐根核对数值、缺值、六类事件、触发根及顺序；预先按最小跳动/导出精度定容差。另列有权 TradingView 导出与截点标注，写明外部证据缺口和恢复输入。 |
| AC-07 · G1.3/G3.3/G4.1 | 对齐蜡烛与所有实例的原子快照，固定 asOf/token/epoch/revision，分页、重连补发、旧帧、墓碑、跨左边界范围及未来锚点使用同一身份规则。历史更正从有效检查点重算，撤除失效事件/对象。 | 快照与首帧并发、不同时序、重复/缺号/乱序、切品种与旧 action/新 type 共存都复验；分别以全量、逐根、检查点和客户端归并对同终点做结构比较。 |

## 4. 完成 SMC 图层（AC-08、AC-09）

- **AC-08，G3 和 G4 默认视图。** 按有权参考源码移植 swing/internal BOS、CHoCH、创建/延伸/缓解/删除的订单块，再覆盖强弱高低、EQH/EQL。事件与对象区分锚点、首次可见、确认/失效时间，标注稳定 ID 和价格边界。对逐步截短的同源历史与历史/当前两种模式逐项比较，重连后应重建相同对象集合。
- **AC-09，G4。** 按选项覆盖 FVG、前日/周/月高低、蜡烛着色、摆动标签、可选订单块、溢价/折价/均衡区及 16 类分析事件。高周期先算原表达式和各分量的偏移再对齐，覆盖两处 lookahead 语义、休市、交易时区、边界、缺数据和行情修订。确认图层不能使用尚未知的信息；如提供前视历史外观，用独立有标识的显示层。逐个开关保存几何、标签样式、首次可见与失效证据。未来横坐标不插入假蜡烛。

## 5. 盘中、发布与产品声明（AC-10–AC-12）

- **AC-10，G5.1–5.2。** 选择能取得有序未收盘数据的市场，保留同一 bar 的输入修订。普通 var 从上次收盘回滚，明确支持的 varip 可同根延续，暂态信号可撤回，收盘只提交一次。复播真实有序记录及同终点不同路径的合成样本，覆盖重发、断流、改参及收盘一致。只提供收盘行情的市场须明示能力。
- **AC-11，G5.3–5.4。** 固定每会话 2,000 根、1 指标+1 策略、10 活动会话，测冷/热首屏、收盘摄入→计算→推送→绘制各段 P50/P95、慢客户端背压、真实 SMC 对象分布和长时间内存。首屏 p95 ≤2 s、收盘至绘制 p95 ≤1 s；如依设计校准，保存基线、依据和实测。按环境/用户启用，先收盘后盘中，演练单脚本、预览模式和整体图表入口回退；记录回退耗时、错误、超时、补快照率及交易副作用指标。
- **AC-12，G0.2/G2.3/G4.4/G5.4。** 建立原稿×选项×市场×模式的证据/兼容表。曲线使用同源导出，无法导出的几何与首次可见时间使用获准调试或逐截点标注。区分本地语义、原平台比对、盘中实录、可分发权限。SMC 原稿标注 CC BY-NC-SA 4.0，超级趋势分发权未核实。记录来源、署名和用途，只在已有权利范围内预置/分发。缺有权样本、平台数据或盘中实录时记录具体输入、负责人和恢复方法，继续其余独立工作。
- **可选 G6。** 通用 SMC 自动转译涉及 UDT、集合、循环、对象引用和跨周期表达式，单独决策。原计划保留 3–5 人日的可选初探。LLM 辅助转译的成本与启用方式也待产品决策，当前默认用确定性转译完成承诺的功能。

## 验证、记录与完成条件

1. 在 `runtime/python` 用项目解释器运行 `python -m pytest -q tests/test_chart_compute.py tests/test_chart_supertrend_reference.py tests/test_chart_supertrend_counterexamples.py tests/test_chart_studies_no_trade_side_effects.py tests/test_indicator_compute.py tests/test_indicator_transpile.py tests/test_indicator_transpile_corpus.py tests/test_transpile.py`，随新增能力补对应的独立输入。
2. 在仓库根运行 `mvn -pl tradepulse-bootstrap "-Dtest=Chart*Test,CandleNotifyListenerApiTest,MarketdataWsHandshakeInterceptorTest,CustomIndicatorApiTest,StrategyApiTest" test`。用生成的 `tradepulse-bootstrap/target/chart-fold-fixtures` 运行 `node --experimental-strip-types apps/web/tests/chartIncrementFold.test.ts tradepulse-bootstrap/target/chart-fold-fixtures`。在 `apps/web` 使用 `npm ci`、`npm run lint`、`npm run build`。
3. 在仓库根运行 `node --test apps/web/tests/browser/evidenceRedact.test.mjs` 以及 `node --experimental-strip-types --test apps/web/tests/chartStudyRender.test.ts apps/web/tests/chartStudyState.test.ts apps/web/tests/wsSubscriptionTracker.test.ts apps/web/tests/trendMacd.test.ts apps/web/tests/crosshairSync.test.ts`。在已准备的独立后端、PostgreSQL 和 Chrome 上运行 `node apps/web/tests/browser/chart-studies.e2e.mjs --out <本次输出目录>`。固定行情、修正参考 CSV 与样例原稿均可从仓库读取。
4. 在这份计划或同目录的交付记录中逐项维护 AC-01 至 AC-12 的状态、代码版本、输入、命令、预期、实测、证据位置及未达条件。发现回归就修复并复跑相关链路。完成目标为 G0–G5 和 12 个必达项全部达到各自退出条件，兼容回归与回退均可演示；纯外部缺口单列，并在获得输入后恢复验收。原人日估算基于多人并行，不作为单个接手者的新工期承诺。

## 审查补充 · 首批验收的精确输入

- **严格利润**。复用 `test_chart_supertrend_counterexamples.py` 的 129 根输入，设 factor=0.6，开多价 100.7。末根分别为 101.9083、101.9084、101.9085，预期持仓 [1,1,0]，迁出时实际 [1,0,0]。另以持仓价 100、持续 TD 的状态覆盖空侧 98.8001、98.8、98.7999 和相应多侧。明确比较精度与适用位置，用独立十进制期望检验。
- **图形**。显式换段的七根样本中，A→B 的中带实有 36 个错误像素。填充 [9,13]→[10,12] 的实测更新仍有 96,231 个像素，同一终态新挂载为 45,381。受控测试固定视口、价格轴与样式，判断断线中带没有墨迹，更新/新挂载两幅图一致；实际像素总数依机器与画布而变。
- **隔离**。生产 FastAPI 路由上的良性 SMA 对输入 1..5 返回 3.0，当前计算线程与服务同 PID，三个合成标志全部存在。修复应验证真正接受图表计算的生产实例及其可终止边界；可用合成键和可信宿主观测点。原管理链路、现有订阅及 v1 数值分别回归。
