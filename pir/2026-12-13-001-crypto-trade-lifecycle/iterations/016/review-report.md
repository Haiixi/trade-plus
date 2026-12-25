# 第 16 轮独立评审报告

- 任务：`2026-12-13-001-crypto-trade-lifecycle`
- 分支：`features/261213-trend-smc-full-chain`
- 送审源码：`b8dedbf1f92b709780b2c3159d10f4484a6e656a`
- 评审时间：2026-12-18 22:12–23:15 CST（实链路复核 14:18–15:10 UTC）
- **结论：ROUND_ACCEPTED。本轮 R16-1、R16-2 全部通过，F-15 关闭；批次尚未完成，AC-4 仍待 D3 产品口径确认。**

## 一、结论与进度

| 项 | 结果 | 依据 |
|---|---|---|
| R16-1 / F-15：恢复动作后报错 K 线诊断 | 通过 | 代码、单元/API 测试、真实调度链路及 r16b 交叉验证 |
| R16-2 / R13-2 路径 C：删除指标并同名重建 | 通过 | `--with-delete` 路径 A、B、C 全通过 |
| R15-1、R14-1 回归 | 通过 | 隔离实例复跑，无新增缺陷 |
| 本轮阻断缺陷（P0/P1） | 0 | 已检查本轮改动、调用链、测试及证据 |
| 历史开放缺陷 | F-15 已关闭，无其他开放项 | 第 15 轮状态与本轮证据 |

- 执行者评分：**100/100**（本轮两项目标完整交付，声明与独立复核一致）。
- 验收标准：AC-1、AC-2、AC-3 继续 **PASS**；AC-4 仍 **FAIL**（剩余 D3：多订阅/多资金桶下反向授权的产品口径未对齐）；AC-5、AC-6、AC-7 **UNVERIFIED**。当前 **3/7 = 42.9%**，P0 为 **3/4 = 75%**。
- 本轮通过不等于批次完成。后续 P0 的下一项实施提示词当前不具备生成条件，批次停在 `REVIEWING / BLOCKED`，等待用户确认 D3，不维持空转评审。

## 二、评审范围与方法

1. 远端与本轮评审前本地 HEAD 同为 `876cd77ab353ee8df9ce3d894893fd7e5ce8ffe0`；送审提交 `b8dedbf` 是其祖先。`b8dedbf^..b8dedbf` 共 11 个文件、+564/−34，全部位于允许路径：runtime Python（`db.py`、`engine.py`、2 个测试）、Java（领域实体、诊断服务、2 个测试）、Flyway `V65__strategy_evaluation_result.sql`、2 份规格说明。`b8dedbf..876cd77` 仅第 16 轮 PIR 文档，无源码变化。
2. 独立运行 Java 聚焦测试、Python 聚焦与全量测试；对 V65 后的真实表结构单独执行事实写入语义检查并回滚。
3. 使用独立数据库/端口和正式业务 API 搭建隔离实例，真实启动 runner 与调度链路，按真实时钟投递 5m K 线并检查 API、SQL、订单与账务。证据文件在 `iterations/016/evidence/`。

## 三、R16-1：报错 K 线恢复后的诊断

### 1. 实现复核

- `runtime/python/tradepulse_runtime/strategy_runner/db.py`：评估事实写入增加 `last_result`（`SUCCESS`/`ERROR`），只允许真实评估结果；同一根 K 线覆盖为最近一次结果，乱序旧 K 线不改新事实，写入保持 best-effort。V65 只增加带默认 `UNKNOWN` 的列，既有事实行按未知走原过渡期提示。
- `runtime/python/tradepulse_runtime/strategy_runner/engine.py`：仅 ACTIVE 且真正执行 `on_bar` 后写结果；FLAT 视为成功，处理抛出导致信号未产出的错误记为 ERROR，不把未运行或异常捕获路径写成成功。
- `TradeTaskDiagnosisService.java`：只有事实时间等于最新已收盘 K 线且结果为 `ERROR` 时才进入新判断；`ACTIVE` 且错误状态已清空（可以是 resume，也可以是 addVersion 等动作）时，改为“报错时已处理、已恢复、等待下一根、不补单”的 INFO 提示；仍保留报错状态则维持原 WARN “已处理：策略报错，未产生信号”；未到该 K 线时继续按过渡期处理。诊断只读，不补开旧 K 线订单。

### 2. 关闭条件逐项核对

| 事实/状态 | 独立验证 |
|---|---|
| 无事实、事实落后或 `UNKNOWN` | 单测保留过渡期；r15a/r14a 在未评估或未知期间均未出现“已评估/无触发”或补单 |
| 到 T 的事实为 `SUCCESS` 且无信号 | 正常“行情正常…未触发信号（无触发）”文案未变；参数化矩阵与既有测试通过 |
| 到 T 的事实为 `ERROR`，策略仍 ACTIVE 且 `error_count>0`、`last_error` 非空 | 保持“已处理：策略报错，未产生信号”及 STRATEGY_ERROR WARN；r16a K1–K4、r16b 路径 B K4、r16a K5 自动暂停前均有真实证据 |
| 到 T 的事实为 `ERROR`，恢复动作已清空报错状态 | r16a 在 K5 收盘后 3.8 秒、下一根 K 线收盘前约 296 秒恢复；立即诊断即返回新 INFO 文案、HEALTHY、STRATEGY OK、无 STRATEGY_ERROR，精确满足“AT=T、不补单”的全部断言 |

入口覆盖：

- **a. 同周期 resume**：r16a 真实链路的 K5 报错事实在恢复后仍保留，诊断切换为新文案，hint 为“无需重复恢复策略；旧 K 线不会补开订单”；实际提示为：
  > 最新 K 线 2026-12-18T14:45:00Z 在策略报错时处理，未产生信号；策略已恢复运行，等待下一根 K 线收盘后才会重新评估，这根 K 线不会补单
  全部 checks 的 message 不含“行情正常”“已评估”“无触发”“策略未在运行”，`at` 为 K5 开盘 `2026-12-18T14:45:00Z`。
- **b. ACTIVE 且 `error_count>0` 时 addVersion 清空 lastError**：Java 单测与 r16b 路径 B 指标修复后 API 复核通过。
- **c. addVersion 将 ERROR 置回 ACTIVE 并清零**：Java 单测覆盖。
- **d. 报错期间已有较新 K 线收盘，恢复后仍应过渡**：单测覆盖；r14a K8 在 ERROR/暂停期间收盘，恢复后正确提示尚未评估、下一根才会评估。
- **e. 指标已修复但没有执行恢复动作/仍有报错状态**：ACTIVE 且 `error_count=2`、`last_error` 非空时仍返回报错已处理文案，单测覆盖。

### 3. 真实链路结果

- r16a：**102 PASS / 0 FAIL**，14:18:59–14:55:36 UTC，`RESULT: PASS`、`WRAPPER_EXIT=0`、证据密钥扫描 clean。
- K1–K5 连续写入 ERROR 事实，错误计数递增；K5 收盘后策略自动暂停（SQL `ERROR / error_count=5 / last_error 非空`，没有信号或订单）。K5 同周期恢复后诊断立即 HEALTHY，但事实仍为 K5/ERROR；K6 收盘（14:55:02）后 14:55:05 才产生 1 条 BUY、1 张 FILLED（signals=plans=orders=fills=positions=1，K1–K5 零成交），事实更新为 K6/SUCCESS，诊断显示已触发信号（BUY）。
- r16b 交叉验证：路径 A 的改名报错与恢复成交、路径 B 的指标修复及复位、路径 C 的删除与同名重建，均在真实调度下各自产生预期恢复/成交，无陈旧订单。
- 说明：r16a 原始日志首行保留了一次因独立副本缺 PIR 脚本导致的启动失败；复制脚本后的成功重跑段为上述 102 PASS，不是产品缺陷。

## 四、R16-2 与回归

| 独立检查 | 结果 | 证据 |
|---|---|---|
| Java 聚焦测试（105 + 13 + 36，含新增诊断矩阵/API） | **154 通过，0 失败**，BUILD SUCCESS | `review-016-java-python-tests.txt` |
| Python 聚焦测试 | **99 passed，2 skipped** | 同上 |
| Python 全量测试 | **830 passed，20 skipped**，35 warnings，145.08 秒 | 同上 |
| V65 后真实表语义检查 | **PASS**：SUCCESS/ERROR 同根覆盖、旧 K 线不改新事实、新 K 线覆盖、非法结果拒绝、异常回滚无残留 | `review-016-db-semantics.txt/.py` |
| R16-2 全路径 A/B/C（`run --with-delete`） | **81 PASS / 0 FAIL**，15:10:06 UTC，`RESULT: PASS`、`WRAPPER_EXIT=0`、密钥扫描 clean | `review-016-r16-2-independent.txt` |
| R15-1 回归（PAUSED 期间收盘后恢复） | **62 PASS / 0 FAIL**，14:40:35 UTC，无 K2 陈旧单，K3 恰好 1 张成交 | `review-016-r15-1-regression.txt` |
| R14-1 回归（连续报错自动暂停后恢复） | **128 PASS / 0 FAIL**，15:10:37 UTC，K8 过渡期无成交，K9 新成交 1 张，账务恒等式成立 | `review-016-r14-1-regression.txt` |

R16-2 路径 C 关键事实：DELETE 指标返回 204，K7 评估报错、策略为 ACTIVE 且 `error_count=1`、`last_error` 为指标不存在（已删除或已改名），无新单，诊断 WARNING 并显示“已处理：策略报错，未产生信号”；同名 POST 重建返回 201（新 `publicId`），K8 成功后 `error_count` 回到 0、`last_error` 清空；K9 恰好新增 1 张 FILLED。三轮成交累计 signals=plans=orders=fills=3，资金桶统计归属及 `cash + 持仓 margin == 10000` 均通过。

R14-1 恢复期实际提示为：
> 最新 K 线 2026-12-18T15:00:00Z 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单

该情形是“报错期间行情已前进到下一根、恢复时该根尚未评估”，与新提示“该根已按报错处理”不冲突；两条分支均无补单。

## 五、发现、关闭与部署提示

- **F-15 关闭**：原问题是恢复后仍将报错 K 线描述成“行情正常/已评估/无触发”。本轮实现与独立证据已覆盖四种事实/状态组合及五种入口，且回归未破坏原过渡期行为。
- **未发现本轮阻断缺陷**，无新增开放 F 编号。
- **非阻断部署提示（不改变本轮验收）**：V65 迁移后旧 runner 的 upsert 不会写 `last_result`；若已有新 runner 写入的 SUCCESS/ERROR 事实行又被旧 runner 推进 K 线，结果列会保留旧值而事实时间前进，造成错配。本批次验收是单实例真实链路，未要求覆盖混跑写入。生产实施时应按“V65 → Java → 替换 runner”推进，并确保同一策略事实行的新旧 runner 不同时写入；新版本写入后不要直接回滚 runner，如需回滚应先停止 runner 或把事实处置为 `UNKNOWN`，避免旧版本误读。该部署约束需写入上线步骤。

## 六、限制与未验证范围

- 本报告只对送审源码提交 `b8dedbf` 及本轮范围负责；未在真实交易所 Testnet/Demo 下单，AC-5–AC-7 仍待后续轮次。
- AC-4 的 D3 多订阅/多资金桶反向授权未实现，不能以本轮诊断修复推断已通过。
- 未演练多 runner 并发写入、生产滚动回滚、进程崩溃瞬间等混跑/故障组合；上节是静态复核的部署提示，不是已演练结论。
- 隔离探针使用真实调度时钟与正式业务 API，但为独立测试库、测试行情数据，不能替代真实交易所对账。

## 七、下一步

1. 本轮结论为 `ROUND_ACCEPTED`，提交评审证据、报告与状态；不生成新一轮修复提示词。
2. 需用户确认产品口径：**多订阅或多资金桶下，反向平仓信号可作用到哪些持仓、以哪层归属（本交易/本策略/本桶/同标的）作为授权边界**。缺失该口径时不能安全派工。
3. 确认后由 A 以最新代码和当前基线恢复该批次，修订对应方案内容并生成下一轮实施提示词；在此之前状态保持 `REVIEWING / BLOCKED`，不将未澄清规则写成实现假设。
