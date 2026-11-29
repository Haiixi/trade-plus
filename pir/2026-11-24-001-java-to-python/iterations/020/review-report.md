# 第 20 轮提前评审 · 2026-11-27

**`INCOMPLETE`。第 20 轮原派工 0%（0/3），执行者暂不评分。批次 0%（0/7）。** 核验时活动派工为 `iterations/020/repair-prompt.md`，轮次目录只有该提示词，实施报告指针为空。三个待验证项分别为逐映射证据归属、响应顺序与身份场景、最终通知与回归。尚无本轮实施或自验产物；后续按届时生效的派工在本报告追加正式送审结果。[评审前状态与工作区核对](evidence/review-before-replan.json) · [原派工](repair-prompt.md)

| 验收口径 | 核验结果 |
| --- | --- |
| 步骤 1 的 Java 行为 | 第 18、19 轮均实际观察到 11/100。原回放在顺序颠倒、迟到事件等负例上误判，当前有 89 个映射待取得 Java 回放。 |
| 可复跑的双端对照 | 第 19 轮登记 2/100。某份历史记录的检查点成功掩盖了同行情写入的响应差异。本轮须按方法、路径和场景重算旧数及新增数。 |
| Python 注册 | 本次读取实际 OpenAPI，契约范围内 31/100。标的列表和详情已有 GET，公共 K 线 GET 待实现。两个契约清单测试通过。 |
| 整批交付 | HTTP 与前端兼容、历史身份和密文、数据库与 worker、行情和重算、交易与计算、实时协议、独立启动与回切，七项各有待验证条件。 |

核对了原方案、首轮提示词、第 19 轮的派工、实施与评审，以及第 20 轮原派工。分支为 `codex/java-to-python-migration`。原始基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb` 至当前 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba` 涉及 69 个文件，暂存区为空，23 个跟踪文件有累计未暂存修改。评审前另有 568 个未跟踪文件。第 19 轮登记的 103 份非状态文件和第 18 轮的 58 份均与送审摘要吻合。沿用前轮已归档的运行和反例，本次未重跑 Java/PG16 全套服务。[原方案](../../plan.md) · [首轮提示词](../../implementation-prompt.md) · [来源评审](../019/review-report.md) · [送审材料](../019/implementation-report.md)

## 同轮改派的依据

三个返修项影响原回放的验收和覆盖计数。新行情链路与它们共用 Java 制品、隔离 PostgreSQL 及身份准备，可以先独立采集原始结果。前端实际调用和第 19 轮逐行索引给出了以下起点。[前端行情查询](../../../../apps/web/src/features/markets/api.ts#L37) · [逐映射索引](../019/evidence/index/evidence-index.json)

| 行情查询 GET | 第 19 轮状态 | 第 20 轮新增验收 |
| --- | --- | --- |
| `/api/v1/marketdata/instruments` | 部分证据，已注册 Python | 在相同种子上查询列表，核验 Java 并与真实 Python HTTP 结果及数据库观察对照。 |
| `/api/v1/marketdata/instruments/{instrumentId}` | 待采，已注册 Python | 用列表中的标的查详情，对照两端字段及未知标的错误。 |
| `/api/v1/marketdata/candles` | 部分证据，Python 待实现 | 用同一标的和固定时间窗口查询 Java K 线，核验顺序、时间边界和只读性。 |

依用户要求，在第 20 轮增加第四项必达。三个 Java 映射、两个双端对照各自实测通过后才登记。若旧基数经复核仍成立，累计目标分别为 14/100 和 4/100。若旧登记需降级，实施报告应列出原数、降级原因、新增明细和重算后的实际总数。四项分别验收，任一缺口保留在对应项。[新版派工](repair-prompt-v2.md)

提前评审按评审前快照恢复 `ITERATING / CHANGES_REQUESTED`。改派沿用第 19 轮来源评审和第 20 轮编号，旧、新派工的摘要及活动指针见批次状态。待 B 实施送审后，A 按新版四项给出本轮最终进度与评分。[批次状态](../../state.yaml)

## 第 20 轮正式评审 · 2026-11-27

**CHANGES_REQUESTED。** 两份实际行情回放支持本轮新增的三个 Java 映射和两个双端映射。验收索引仍会把单端样本及其他接口的场景判为双端通过。

- **整体批次进度 0%（0/7）**。剩余交付为完整 HTTP 与前端、历史身份与密文、数据库与 worker、行情与重算、交易与计算、实时协议与 Agent、独立启动与回切。
- **第 20 轮进度 75%（3/4）**。R2 响应顺序与身份、R3 最终通知与回归、R4 行情回放均通过。R1 逐映射证据归属未通过。
- **本轮执行者评分 89/100**。R1 在缺少所需后端时仍认定双端通过，扣 6 分。将同一脚本另一接口的矩阵结论计入当前场景，扣 5 分。两项分别复现，仅各计一次。[反例及回放结果](evidence/review/verification.json)

### 必达项、复验和缺陷

| 第 20 轮活动派工 | A 的独立判定 | 输入、观察及通过依据 |
|---|---|---|
| R1 · AC-1/3/4 | FAIL | 正常清单重建无漂移，校验两份快照，重扫 100 个映射。019 的四组错误输入均返回 1，两个 DTO 的响应字段已改为 symbol。以下两个新输入仍暴露错误归属。 |
| R2 · AC-1/2/4 | PASS | 新 PG16 双克隆的 11 个 Java 映射通过，645 条断言通过。m01/m09 与 m33/m34 的正常、换序请求各自得到请求顺序。仅交换 clone-a 写后 m09 的两行响应后退出 1，保留成功指针和参照。核对提交的原始身份观察、a38 两端诊断及隔离运行的 16 个正反例，覆盖旧 GET 合法换序和重复、少项、多项、改值，三项身份条件及其缺失。 |
| R3 · AC-1/3/4 | PASS | 新库正常监听各收到 2 条符合预期的事件。在独立连接补发已知事件并等待接收后，实际 3/2 条，入口退出 1，参照与成功指针均保留。核对送审记录中的漏发、等量改载荷、冻结值、漏断言、搬移到新目录且无旧 target 的运行。定向回归 39 项通过。 |
| R4 · AC-1/3/4 | PASS | 新的同种子 Java/Python 克隆上运行真实 HTTP。Java 31 步 163 条断言，Python 22 步 113 条断言，双端差异 0。逐项检查原始 17 个搜索、5 个详情与 9 个 Java K 线场景。选出的品种与编码后的详情 ID、K 线输入一致。四张行情表前后指纹相同，两库各 34 张表行数相同，通知为 0。React 页面仍待批次验收。 |

**缺陷严重性 P1 · 缺少 Python 实例仍可获得双端结论。** 在临时副本移除行情结果的 Python 后端、步骤、断言和逐映射覆盖，只留下 Java。构建和校验均退出 0，结果同时包含 clones_ok=false、两项品种 GET 的 dual_verified=true，汇总仍为 4。所需后端集合不全时应拒绝该声明或降级，仅保留实际合格端的观察。位置为 evidence/index/build_evidence_index.py 的 pointer_gate_for 和 check_evidence_index.py 的 recompute_pointer_gate。[复现入口](evidence/review/index-counterexamples.py)

**缺陷严重性 P1 · 同一脚本中其他路由的场景可被误认。** 在原始 016 记录、脚本和两份输出不变的情况下，将检查点专属的 50 项 input-matrix-parity 同时登记给 POST /internal/v1/marketdata/crypto/candles。工具发现脚本另有 candles 请求、矩阵也分别通过，便给拼接后的声明 supported=true、dual=true，两条命令均退出 0。应把方法、完整路径、场景及两端结果关联到同一次可定位的观察，旧文本无法细分的场景据实降级。位置为 build_evidence_index.py 的 entry_support_state 和 check_evidence_index.py 的 recompute_support_state。[复现输入与输出](evidence/review/verification.json)

### 阶段进度与批次退出条件

本轮原修复结果 **2/3**，原目标增量 **1/1 组**。步骤 1 首次取得三条 Java 路由的可回放观察，**11→14/100**，尚缺 86 个。新增双端观察为品种搜索和详情 **2/2**，累计 **2→4/100**。原两项通用 Crypto 写入与检查点沿用第 17 轮实际双端样本。Python 已注册 **31→31/100**。同一映射的不同场景只计一次，登记缺陷不抹去下层原始记录。原 100 项静态清单已齐。冻结其余 HTTP、协议帧、历史种子与其他三类提交事件仍是步骤 1 的退出条件。[第 17 轮评审](../017/review-report.md) · [签名链路](../008/review-report.md) · [行情逐项结果](evidence/marketdata-read/latest.json)

| 批次整项 | 状态 | 尚需观察 |
|---|---|---|
| AC-1 HTTP/前端 | 未通过整项 | 余下 HTTP 差分、health/info 和 React 五条流程 |
| AC-2 身份/密文 | 未通过整项 | 双向历史会话、口令与撤销、两个用户、交易所及 Agent 密文 |
| AC-3 数据库/worker | 未通过整项 | 历史升级、角色工作流与四通道提交/回滚/载荷的完整覆盖 |
| AC-4 行情/重算 | 未通过整项 | 两套摄取协议、聚合时间与精度、重算作业完整生命周期 |
| AC-5 交易/计算 | 未通过整项 | 策略至 PAPER 成交持仓、回测与 Book、自定义指标和 LIVE 本地拒单 |
| AC-6 实时/Agent | 未通过整项 | WS、POST SSE、两类 MCP 的真实传输、权限、断线与终态 |
| AC-7 启动/回切 | 未通过整项 | 隔离 8080 单写交接、8091 与 worker 存活、旧令牌和新旧记录回读、队列与重连 |

第 18–20 轮先后解决搬移、顺序、通知及身份验证。仍反复影响交付的是索引把分散的证据组合成一项行为。下轮用同一套真实材料收口这两个误判，保持业务增量独立可验。至第 20 轮已执行计划内交付 3 轮（1、15、18），缺陷修复 17 轮（含修复与增量合派），提前评审及同轮换版各计 0 次。首轮派工日期 11 月 24 日，首次独立观察签名请求→已提交行情→独立策略进程生成一条信号在 11 月 25 日第 8 轮，当时累计计划内 1 轮、修复 7 轮。该业务行为的通过早于整轮通过。首轮生效精确时刻与可归属的累计返工工时未知。[第 8 轮原始记录](../008/evidence/review-chain.txt) · [批次历史](../../state.yaml)

### 评审范围与复跑

评审输入为本批次原方案、首轮派工、019 正式评审、020 活动 v2 提示词及 COMPLETED 实施报告。送审阶段 READY_FOR_REVIEW / IMPLEMENTING，现按 v2 的四项验收，早前按旧版评审的 INCOMPLETE 保留在本文件开头。原始干净提交 8e84954aba4c6ad494aefc87c6c8448e21fc0dfb，当前分支 codex/java-to-python-migration，HEAD 5b55a52d94e4196ab6a0e2b4eeef5d395458dbba。基线至 HEAD 共 69 个文件，暂存 0，累计未暂存跟踪文件 24，评审证据落盘前未跟踪 833。B 开工时的 22 个已修改、31 个未跟踪源码区文件摘要相符。送审登记的 324 个文件及历史 018/019 的 78/119 个文件摘要均匹配。清单中本报告对应的是追加前字节，原前缀保留。检查了本轮共享错误体和两份新增测试，UTC 毫秒加 Z 的变化直接服务于两个品种 GET 的错误体对照。[工作区与摘要](evidence/review/workspace.json) · [实施报告](implementation-report.md)

从仓库根运行下列只读索引检查与反例。实际服务复跑使用 020 的 java-baseline/run_java_baseline.py、marketdata-read/run_marketdata_read.py，在调用 main 前使用其 redirect() 将 runs、latest、reference 指向私有临时目录，并复制原指针及参照。Java 入口与 checks/check-replay.py 的 generic-order、late-event 两例按批次约定套服务锁，行情入口自持锁。B 的受控参照及历史输出保留。A 未重跑全量 Maven、全部 Python 测试或切流。B 的全量记录有 1 项既有 OKX 失败与 2 项跳过。R4 驱动固定了本机 JAR 缓存路径，跨机复用须定位同一制品。以上均未影响本机本轮四项的判断。[本次独立输出](evidence/review/verification.json) · [实施方全量记录](evidence/b-acceptance/pytest-full-output.txt)

```sh
e=pir/2026-11-24-001-java-to-python/iterations/020/evidence
py=runtime/python/.venv/bin/python
"$py" -B "$e/index/build_evidence_index.py" --check
"$py" -B "$e/index/check_evidence_index.py"
"$py" -B "$e/checks/check-index.py"
"$py" -B "$e/review/index-counterexamples.py"
```

### 第 21 轮交接

按 PIR 2.3.0 将索引两处 P1 缺陷与同级可独立验收的一个 P0 业务增量合派。新业务交付让现有行情客户端从搜索结果选中品种并读到 Python 返回的日线，复用本轮已冻结的 9 个 Java 样本。后续分级计划和活动派工均在原批次。[重规划](../021/plan-v2.3.md) · [第 21 轮派工](../021/repair-prompt.md)
