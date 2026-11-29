# 第 21 轮正式评审 · 2026-11-28

**CHANGES_REQUESTED。** Python 日线读取已通过真实客户端验收。第 20 轮点名的两个索引反例已修正，本轮在同一验收入口仍能把缺测或属于另一接口的样本判为通过。

- **整体批次进度 0%（0/7）**。待完成完整 HTTP/React、历史身份和密文、数据库与 worker、行情与重算、交易计算、实时协议与 Agent、接管与回切。
- **第 21 轮进度 33.3%（1/3）**。两项证据归属修复均未达到退出条件（0/2）。搜索→详情→公共日线的业务增量通过（1/1 组）。
- **本轮执行者评分 82/100**。缺少所需后端的实际观察仍可放行扣 6 分，场景仍可错配或把不一致响应判为双端通过扣 7 分，客户端验收漏查调用者返回值扣 3 分，同字节 JAR 换位置后无法回放扣 1 分，历史客户端构建被覆盖扣 1 分。原始 9 个日线样本和本轮未派的 P1 工作均无扣分。[独立复验记录](evidence/review/verification.json)

## 本轮逐项结果

| 派工与批次 AC | 判定 | 独立输入、实际观察及缺口 |
|---|---|---|
| 修复 1，步骤 1，AC-1/3/4 | FAIL | 在 020 与 021 各自的行情结果中同时删除 Python 实例，两个品种 GET 的双端声明已正确撤销，累计从 5 降至 2。此时 021 客户端链仍被标为通过，参与者只有 Java。另从 021 日线结果删除全部 9 份 Python 请求和响应，将该端覆盖记为缺 9 项，仅保留原汇总断言。对旧索引校验、重建、再次校验均退出 0，日线仍计双端、累计仍为 5。 |
| 修复 2，步骤 1，AC-1/3/4 | FAIL | 检查点专属 50 项矩阵误登记给 candles 的原反例已能降级，原矩阵保留。在未修改的 016 UTC/纽约两份日志中，candles-leading-zero 两端返回 400，同一输入的 checkpoints-leading-zero 两端返回 200。仅改登记，将前者作为后者的场景，构建、校验均退出 0 并发布 dual=true。另一条 candles 的两端错误文本明确不同，也被登记为相符。 |
| 业务增量，步骤 1–3，AC-1/3/4 | PASS | 两次独立运行采用同种子的一次性 PG16 克隆和固定 Java 25 制品。每端每次 34 步、180 条断言通过，17 个搜索、5 个详情、9 个日线样本均对齐，冻结 Java 差异为 0。4 张行情表指纹与 34 张表行数稳定，通知为 0。第二次直接取原前端三个函数的返回值，两端选中相同的 BINANCE:SPOT:BTCUSDT，取得同样的 5 根日线、末价 109.35、末根开盘时刻与 asOf。额外的独立观察覆盖了 B 的客户端断言缺口。 |

[原派工](repair-prompt.md) · [缺端实测](evidence/review/backend-observations.txt) · [跨路由实测](evidence/review/route-attribution.txt) · [实际消费端入口](evidence/review/read-client-returns.py)

## 必修缺陷

1. **缺陷严重性 P1 · 汇总断言可代替不存在的后端观察。** 构建器 build_evidence_index.py 的具名场景判定和客户端链判定，以及 check_evidence_index.py 对应的独立实现，允许场景缺失和实例集合缩减。批次的双端进度由此可能虚增。按所需后端种类、方法、完整路径和步骤关联实际请求、响应及通过断言。缺少任一端时拒绝或明确降级，两端均齐全的其他证据照常计入。[构建器](evidence/index/build_evidence_index.py#L1797) · [校验器](evidence/index/check_evidence_index.py#L1287) · [最小输入](evidence/review/backend-observations.py)
2. **缺陷严重性 P1 · 两端均出现标记仍不足以证明该请求相符。** 两端确有 candles 的 400 观察，索引却把它作为实际返回 200 的 checkpoints 行为。即使路径正确，Java 的 Invalid crypto marketdata JSON 与 Python 的 venue must be BINANCE or OKX 也被判为双端相符。构建器与校验器应从同一场景的实际请求确定方法和路径，比较该场景所声称的响应字段。历史材料无法定位时据实降级，保留可定位的检查点矩阵和写入样本。[构建器](evidence/index/build_evidence_index.py#L1363) · [校验器](evidence/index/check_evidence_index.py#L953) · [复现入口](evidence/review/route-attribution.py)

## 业务证据与复跑限制

- **缺陷严重性 P2 · 消费端自验记录的是网络响应。** B 的前端入口确实执行三个原函数，但丢弃详情与日线函数的返回值。在临时副本仅把函数返回给调用者的末价改为 0，网络响应仍为 109.35，两次验收输出逐字相同。A 用独立入口在两个真实服务上读取返回对象，确认当前代码给调用者 109.35，故业务项通过。后续保护此链路时直接核对返回对象，可复用本次入口。[B 的客户端入口](evidence/marketdata-candles/client/entry.mjs#L132) · [对照输入](evidence/review/client-return-fixture.py)
- **缺陷严重性 P2 · 本机路径影响回放。** 临时目录中的 JAR 与原件 SHA-256 均为 be57b060336843e895c6f69f099247bbb8c9260cfb96a4f61b1c6eb0ddf6b017。向实际入口传入该位置的制品记录，启动数据库前即退出 1。后续可从本机制品记录解析位置，继续核验字节及来源身份。[制品加载](evidence/marketdata-candles/run_marketdata_candles.py#L322)
- **缺陷严重性 P2 · 历史运行引用同一个前端构建文件。** 8 次历史运行留下 16 条构建摘要，仅最终的 2 条与各自引用的文件相符。即使通过 redirect 隔离运行目录，B 的构建步骤仍覆盖共享的两份 bundle。A 首次复跑触发覆盖，核对差异仅为本次端口后已恢复至两份送审摘要，299 项送审清单复核通过。第二次复跑把构建目录也隔离。后续按运行保存 bundle 即可复核每次构建。[构建位置](evidence/marketdata-candles/run_marketdata_candles.py#L762) · [逐次摘要核对](evidence/review/verification.json)

下列命令从仓库根执行。缺端探针打印各入口退出码及双端声明，跨路由探针在确认误判时退出 1。真实回放在独立临时目录保存结果，按原约定自持服务锁。

```sh
r=pir/2026-11-24-001-java-to-python/iterations/021/evidence/review
py=runtime/python/.venv/bin/python
"$py" -B "$r/backend-observations.py"
"$py" -B "$r/route-attribution.py"
"$py" -B "$r/client-return-fixture.py"
"$py" -B "$r/read-client-returns.py"
```

## 阶段进度与批次验收

Python 注册从 31 增至 **32/100**（新增 1）。有具名双端样本的 HTTP 映射从 4 增至 **5/100**（新增公共日线 GET，按独立原始观察去重）。Java 已观察 **14/100**（新增 0，尚缺 86）。静态清单 **100/100**。新版计划的 5 组 P0 中，独立验过当前全部业务条件的有 **1/5 组**，即本轮日线。另 4 组分别为证据归属、旧采集端、真实 worker 到 PAPER 成交、单写交接与回切。历史签名请求到策略信号可继续复用。[交付计划](plan-v2.3.md) · [前轮评审](../020/review-report.md)

| 原始标准 | 整项 | 剩余退出条件 |
|---|---|---|
| AC-1 HTTP/前端 | 待验 | 100 映射完整成功与拒绝行为、health/info 和 React 五条用户流程 |
| AC-2 身份/密文 | 待验 | 历史账户、撤销、两个用户及交易所/Agent 密文双向互通 |
| AC-3 数据库/worker | 待验 | 升级/重跑、实际角色及四通道的提交和回滚 |
| AC-4 行情/重算 | 待验 | 两套采集接口、其他原生及派生周期、时间边界、重算生命周期 |
| AC-5 交易/计算 | 待验 | 信号到成交持仓、回测、Book、自定义指标与 LIVE 替身 |
| AC-6 实时/Agent | 待验 | WS、POST SSE、两种 MCP 的真实协议与权限 |
| AC-7 启动/回切 | 待验 | 同库单写、8091/worker、令牌及历史数据、积压、重连与回切观测 |

连续返修集中在用标记和摘要推断实际请求。第 22 轮将原始请求和返回值作为判据，保留两类缺陷的正反例。已通过的日线无需再开发。旧版 Binance Futures 检查点 GET 有独立的 Java 样本，依计划同轮交付该 GET，验收索引修复后再计入覆盖数。[第 22 轮派工](../022/repair-prompt.md)

实际已执行计划内 3 轮（1、15、18）、缺陷修复 18 轮，共 21 轮。首轮生效日为 11 月 24 日，首条签名行情→策略信号由 A 于 11 月 25 日第 8 轮首次独立验过。精确历时未知。B 记录本轮索引首版 127 分钟、二次返修 101 分钟及后续登记重建 54 分钟。与并行业务轨道有时间重叠，批次累计实际返工用时未知。[本轮用时记录](implementation-report.md#阶段进度)

## 评审输入与范围

任务 2026-11-24-001-java-to-python，第 21 轮，PIR 2.3.0。核验原方案、分级计划、020 来源评审、活动派工和 COMPLETED 报告。原始干净基线 8e84954aba4c6ad494aefc87c6c8448e21fc0dfb，当前分支 codex/java-to-python-migration，HEAD 5b55a52d94e4196ab6a0e2b4eeef5d395458dbba。核对基线至 HEAD 的 69 个文件、空暂存区、累计 24 个跟踪改动及评审产物落盘前的 1096 个未跟踪文件。本轮 9 个源码/测试路径与 B 的编辑前快照、收尾源码清单和实际字节相符，299 个送审文件、668 个历史文件、78 个当前源码清单条目摘要一致。正常索引重建无漂移，校验两份快照及 100 个映射，019 原四例均返回 1。定向 pytest 共 65 项通过。Java/Python 完整测试套件和浏览器页面本次未重跑。B 全量离线结果为 540 通过、20 跳过、1 个已在改动前复现的 OKX 失败。小写 t/z 的时间绑定和派生周期聚合保留在 P1。[业务与工作区证据](evidence/review/verification.json) · [B 实施报告](implementation-report.md)
