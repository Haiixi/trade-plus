Prompt status: READY

# 第 20 轮 · 修复基线验收，交付行情搜索、详情与 K 线回放

你是代理 B。任务 ID 为 `2026-11-24-001-java-to-python`，批次为当前仓库下 `pir/2026-11-24-001-java-to-python/`，规划来源为 PIR。本轮按 PIR 2.2.1 同轮改派，旧版派工使用 PIR 2.2.0。本轮派工类型为缺陷修复，同时交付原方案步骤 1 的一组行情查询实测。来源评审 `iterations/019/review-report.md` 对第 19 轮作出 CHANGES_REQUESTED，0/3 项通过，执行质量 84/100。

## 背景与工作区

最终目标是让 Python 兼容接管 8080 并可切回 Java，保留数据库、客户端和 worker 契约。当前在原方案步骤 1 冻结 Java 基线。19 个控制器共 100 个静态映射，11 个已有双克隆观察。Python 已注册 31 个方法，索引登记了 2 个有双端回放的映射。发版整项为 0/7。第 18、19 轮都在修同一批验收工具。本轮沿请求证据归属、接口顺序和最终判定三个共同原因修复，复用已有通过的搬移、清理、变更冻结值、漏跑、旧 GET 重复条目、令牌克隆隔离等证据及回归。

编辑前从当前仓库根读取适用项目规则、`.cursor/rules/superpowers-docs.mdc`、`docs/superpowers/README.md`、本批次 `plan.md`、首轮提示词、第 19 轮活动派工/实施/评审报告、当前 state.yaml。核实任务 ID、批次、iteration 20、来源评审和活动指针 `artifacts.repair_prompt: iterations/020/repair-prompt-v2.md`，本来件须与落盘内容一致，且首行 READY。A 原子切换活动指针后，B 从 ITERATING / CHANGES_REQUESTED 接手新版派工。原版 iterations/020/repair-prompt.md 归档供对照。同轮 IMPLEMENTING / IMPLEMENTING 从已有检查点及 next_action 继续。BLOCKED 只在 B 是指定恢复方、条件已验证且提示词就绪时接续。已送审、评审、批准或旧派工重发时只读返回现有状态。若当前有效派工自身或基线存在无法解释的冲突，保持当前轮次、阶段及已有报告，记录 BLOCKED 与恢复动作。开工核验全部通过后置 IMPLEMENTING / IMPLEMENTING。

原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，分支 `codex/java-to-python-migration`、预期 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 19 轮快照 `iterations/019/evidence/review/workspace.json` 与其实施报告记录四类 Git 差异、103 份本轮产物及 58 份第 18 轮产物的核对。保护已有部署、Python 公共 API、角色与测试修改以及其他工作（含 .zcode/ 和 runtime/python/tradepulse_runtime/quant/）。回放基于固定 Java 25 制品、同种子隔离 PG16、回环端口及临时身份。记录实际制品来源与摘要。修复与持久证据放在 `iterations/020/evidence/`，可复用已有驱动；必要的测试可在 `runtime/python/tests/` 下补充。保留历史派工、评审、送审产物与摘要。若 R4 实际双端对照发现 Python 已有两个品种 GET 偏离 Java，可在 runtime/python/tradepulse_runtime/public_api/ 内最小修复这两个入口直接使用的路由、服务或数据读取，并在 runtime/python/tests/ 下补对应回归。编辑前为涉及的已修改文件保存摘要和相关差异片段，报告明确先前与本轮的改动归属。公共 GET /api/v1/marketdata/candles 的 Python 实现留在后续迁移步骤。Java、POM、历史 SQL、其他业务源码、前端和部署用于参照。遵守原批次约束，仅操作隔离环境，不自动提交、推送、改动生产或读取敏感配置。

## 验证入口与本轮必达结果

以下路径相对仓库根。第 19 轮已有独立的失败样本和运行记录，历史驱动与输入摘要一致时可直接引用。对第 20 轮修复后的入口运行同组正反例；来源或表现有变化时，才针对差异复跑旧版。第 19 轮探针固定加载归档版本，切换到修复版时明确记录入口、模块、参照及输入来源。R1 索引核对、R2/R3 各自的反例准备、R4 种子与只读场景设计可以并行推进。R4 采样无需等待 R1–R3 修完。使用同一输出目录、成功指针、参照、服务或数据库的运行须串行，或使用各自隔离的运行资源。不同任务可用隔离副本工作，B 统一回写共享工作区，避免覆盖。每组验证保存命令、退出码及适用的前后成功指针和参照摘要。样本中的口令和令牌使用别名。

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
| R1 · 逐映射核对索引 | AC-1/3/4。用 019 的四组索引输入复验。给仅调用 /crypto/candles 的第 8 轮证据加 /auth/me 标签、缺回放脚本、只用含 /candles 差异的第 16 轮结果，均须拒绝该项实测或双端声明，或明确降级。每个用来支持实测/双端声明的旧证据要能指出该动词、完整路径及所声称场景的支持结果。保留同一份记录中已通过的其他项、前后版本及其适用范围。核查两套 dto 的 items[].symbol，按同一原因核对已实测的嵌套字段和真实响应。正常索引重建、19 个控制器及 96+4 清单校验通过，状态及历史双端计数重新由证据推导。 |
| R2 · 响应顺序与身份场景 | AC-1/2/4。真实客户端查询通用 Crypto 检查点时，空库和写后均按请求顺序返回，BTC/ETH 倒序反例需失败，合法请求换序应跟随输入。旧 Binance GET 的跨 JVM 合法换序继续通过，重复、缺项、多项和业务值改变均失败。两克隆分别得到同值、异值及跨克隆异值时，实际签发值、查回与脱敏均正确。可复现地令必达情形缺失后，入口应给出非零与具体缺项，成功指针及参照保留。补齐 a38 对邮件归属、角色、签发时钟的脱敏期望/实际诊断。在正常回放与单个错误输入上分别验证。 |
| R3 · 最终通知和整组回归 | AC-1/3/4。使用完整的真实 LISTEN 结果验证每个克隆的通知数量及稳定业务载荷。复用上述 late-event，从独立 PG 连接再提交一条已知事件，等待真实监听器收下后返回驱动。正常各 2 条应通过，多发、遗漏、数量相同而载荷改变应失败。确保查询、写入、幂等重发及失败回滚的对照仍成立。每个失败都有可复查的原因、非零退出和未被推进的成功指针，所有运行清理正常。复跑冻结值、漏断言、搬移/无旧 target、索引、契约清单与受影响的纯函数测试；若冻结参照需迁移，记录合法差异、来源与验证，保留错误输入的辨别力。 |
| R4 · 行情搜索、详情与 K 线回放 | AC-1/3/4。用下表三条真实 Java GET 贯通搜索、选中品种和读取行情，同种子比对前两个已注册的 Python GET。Java 3/3 个新映射及其中双端 2/2 个映射均有通过记录，且整个查询流程零写入、零通知。 |

## R4 的复跑入口与断言

使用现有 Java 25 制品、V28 固定种子与一次性 PG16 克隆。以真实 HTTP 连接 Java 和 Python 公共 API，每个后端连接独立的同种子克隆，查询前准备好临时 Bearer 身份。在第 20 轮证据目录保存一条从仓库根可执行的入口、种子与清理步骤、逐路由断言和脱敏运行记录。复用第 19 轮驱动和种子生成方式。可在既有双克隆 Java 套件中扩展观察，另用一份同种子克隆启动 Python。由 A 在新的可丢弃环境独立复跑。

按客户端 apps/web/src/features/markets/api.ts 的调用顺序，复用带一个分类和数条固定日线的活跃标的，再准备无行情和已退市标的。用不同 symbol 确认排序，用精确的十进制字符串核对 OHLCV。R4 的三个请求均须在 Java 上实测，其中前两个还须在 Python 上用相同输入核对。复用项目的 InstrumentCandleApiTest、test_public_api_marketdata.py 及已有样本建立预期，实际请求前后从独立数据库连接核对相关品种、分类关系、K 线的数据和行数，监听 candle_updated，三条查询均应零写入、零通知。

| GET 路由 | 代表性输入与可核验的输出 |
| --- | --- |
| /api/v1/marketdata/instruments | Java/Python 都用 assetClass、q、categoryId 和 page/size 搜索。核对按 symbol 升序的 items、过滤 DELISTED、分页的 page/size/total 和默认值 0/50、最新 1d 的 lastPrice/changePct/volume/asOf、无行情时的空值及列表项的 categories。覆盖空搜索结果、缺少 assetClass 返回 400、无凭据返回 401。 |
| /api/v1/marketdata/instruments/{instrumentId} | 两端按列表返回的 ID 查询同一品种，核对成员分类、最近日线、状态与价格字段。以无行情品种检查空值，已退市 ID 仍能查到，未知 ID 返回 404。 |
| /api/v1/marketdata/candles | Java 用同一 instrumentId 和 interval，核对固定 1d 数据、最新 limit 条按 openTime 升序、金额字符串与末条 source/asOf。用等于种子 bar 时间的边界分别验证仅 to 时严格小于、同时 from/to 时包括两端。已知无行情标的返回空 items 和 null 元信息，错误周期返回 400、未知标的返回 404。 |

同一路由记录成功与适用拒绝的状态码、媒体类型、完整响应字段、类型、空值和顺序，保留差异可定位的证据和退出码。列表和详情保存两端样本与差异结果，K 线保存 Java 期望和实测样本。业务样本可以独立采集。最终把新样本写入可信索引、合并累计数时，使用 R1 的逐映射归属规则和 R4 的通过证据。

## 验收与阶段计数

R1、R2、R3、R4 是四个独立必达结果，每项列自己的 PASS、FAIL 或未验证状态、证据和待办。质量评分和是否送审均对照四项。R1–R3 修复 11 个已有映射使用的验收工具。R4 的新增结果为 Java 3 个映射及其中 2 个既有 Python 路由的真实双端对照。成功后，从 11 个已观察且复核有效的 Java 映射起算，可达 14/100，余 86 个。若原有 2 个双端映射均保有适用的通过证据，加上两个品种 GET 可达 4/100。凡 R1 复核导致既有项目重分类，在报告中列出各自 method/path、保留或降级的证据、实际起点与终点，按集合去重。只计通过的映射。用 OpenAPI 登记和契约测试另行复核 Python 已注册 31/100，当前批次整项为 0/7。

步骤 1 后续继续补其余 HTTP 映射、历史密文/回测种子、WS/SSE/MCP 与其余事件通道。达到原方案步骤 1 的退出条件后，接续旧 Binance GET 的 Python 实现及双端对照。

## 自验与送审

B 核对实际文件、来源、差异，按上述四项逐一自验；可修复的失败在本轮继续。PARTIAL 或有实物的 BLOCKED 报告记录相关未提交文件相对路径、SHA-256 或 DELETED、归属和恢复步骤，更新 workspace.current_revision 与 current_dirty_files。仅余外部阻塞且等效验证也不可用时记 IMPLEMENTING / BLOCKED。全部通过后在 `iterations/020/implementation-report.md` 记录 COMPLETED，置 READY_FOR_REVIEW / IMPLEMENTING 并指向独立 A。收到本提示词的会话承担 B。委派子任务后的复验仍属 B 自验。执行完成后手工交给独立 A 的会话正式评审。B 更新本轮实施状态、blocker、next_action、workspace.current_* 和实施报告指针，A 负责评审、历史和下轮派工。报告列明未跑的检查及其影响，使用以下完整骨架。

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
