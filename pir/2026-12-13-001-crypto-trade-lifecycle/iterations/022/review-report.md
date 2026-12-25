# PIR 2026-12-13-001 第 22 轮独立评审报告

- 结论：**CHANGES_REQUESTED**，执行者 **80/100**
- 评审：A（独立）；2026-12-21；PIR 2.3.0
- 仓库/分支：`trade-pulse` / `features/261213-trend-smc-full-chain`
- 送审实施报告：`69d510b66f2071d066f1fd76da43ab9fd766ca35`
- 送审源码：`d9543760720dea51150e557558f281e76dc7656d`（父 `ef0c4517040d1d7d018231c96e32a27ef3055d98`）
- 范围：仅 A 评审与交付物；不修改产品源码、不进入 AC-7、不使用真实凭据、不发送真实订单。

## 验收结论

| 项 | 优先级 | 结论 | 摘要 |
|---|---|---|---|
| AC-1 | P0 | PASS | 保持第 21 轮已通过证据，本轮未发现回归 |
| AC-2 | P0 | PASS | 同上 |
| AC-3 | P0 | PASS | 同上 |
| AC-4 | P0 | PASS | 同上 |
| AC-5 | P1 | **FAIL**（R22-1） | 两阶段许可与行情截止已有实质进展；回退层未全部受锁，NULL 分仓仍漏计预算 |
| AC-6 | P1 | **FAIL**（R22-2） | consume 超时原子性主项已修；已受理标记与外部提交之间仍有永久 UNKNOWN 缺口 |
| AC-7 | P1 | UNVERIFIED | 按用户决定暂不真实下单 |

整体 **4/7（57.1%）**；P0 4/4；P1 0/3。本轮 R22-1、R22-2 均未通过。

## 核验范围与方法

- 先 fetch 并核对仓库/远端同为 `69d510b66f2071d066f1fd76da43ab9fd766ca35`，送审源码为其父链上的 `d954376...`。实施改动 33 文件 `+5435/-495`，文档提交 17 文件 `+12206/-5`。
- 阅读第 22 轮修复提示词、实施报告、22 轮新增/相关测试与设计/API 文档，逐项复核 R22-1/R22-2。
- **A 独立可复跑事实**：Python focused 套件在本机隔离虚拟环境运行，最终 **139 passed in 31.84s**（另有前一次 139 passed in 22.95s）；原始输出保存于 `iterations/022/evidence/review-r22-independent-python.txt`。该结果只证明本次 focused 集合通过，不覆盖 B 报告的全部 1486 Java、36 集成、1153 Python 全量或 215 离线全链。
- **限制**：本机无 Docker/PG/Testcontainers，A 未独立重跑 Java 交错、真实隔离 PostgreSQL 集成或离线全链；后者的通过数字是 B 自验陈述，不冒充 A 独立实跑。A 的阻断结论来自实际代码路径与状态机分析，不依赖缺失的真库结果。
- B 报告陈述 Java focused 189、全量 1486 全绿，Python focused 198、集成 36、全量 1153 pass/3 skip，Web 464 pass/1 skip，离线 215/215；新测试在旧实现上 Java 25 中 20 失败、Python 14 中 9 失败。**这些自验结果未被否定，但不能填补下方代码级缺口。**

## 已关闭与保留项

- **F-30 关闭**：`position_allocations` 已进入 gate 版本/比较路径，相应配置更新可使旧许可失效；CLOSE 路径不被新配置误杀（B 测试与代码映射，不独立认证真库）。
- **F-31 关闭**：gate 含行情明确截止时刻；Python 发送前也以真实时间复核许可到期，补足旧的 `now` 捕获问题。
- **F-32 主项关闭**：`real_execution.py:188-216` 先做 PENDING→REJECTED 的 CAS，影响一行才拒绝订单并入同一事务；`219-285` 对“permit 已消费但本地尚未标记 SENDING”的意图只在确认无 venue 绑定后原子收敛为 REJECTED，不再发送；`1101-1123` 对 consume 不可用先原子拒绝，CAS 失败重读后只有已消费且 SENDING 的同 token 才继续，其余回滚。B 的 PostgreSQL 交错测试覆盖超时后 Java 晚提交、丢响应、未执行、迟到 Java、重试、极限并发、许可过期等场景；A 独立 focused 通过。
- **F-33 部分交付、保留 P2 残余**：改为持久游标、单轮页预算、退避与 fills 时间窗口二分，主方向正确；但页计数错误可能把“大历史仍可恢复”变成永久失败，见 F-35。
- **F-26 关闭**：本轮原有矩阵的新增测试与修复覆盖有效；仍发现的具体子路径缺口单列为 F-29 残余与 F-34，不重复挂旧编号。
- **O-3/O-4/O-5/O-6**：报告已纠正缓存目录、Web 计数及 Playwright 非主证说明；许可码映射多数补齐，但新增 Python 返回码的契约说明仍缺，记为 O-7（非阻断）。

## 阻断发现

### F-29 残余（P1，AC-5）：回退执行模式变更仍未获同层保护，许可可跨回退层变化

- **位置**：`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/ExecutionModeService.java:36-61`；`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/ExecutionModeGuard.java:109-123`；`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/RealExecutionPermitService.java:551-660,884-886,1338-1353`。
- **机制**：模式解析优先 exact（策略维度），无则回退到 account+instrument 或 account 默认。`ExecutionModeGuard` 的写／签发互斥只覆盖后两层，`RealExecutionPermitService` 仅锁 exact 策略行；`compareGate` 又只比较快照里的 `executionMode`。因此签发/消费时改变的是回退层模式而该快照未包含对应回退层版本时，旧许可仍可能通过。
- **影响/触发**：先有一个合法的 REAL 许可，随后把实际生效的 account/instrument 或 account 默认执行模式切到关闭/非 REAL，旧 token 仍被消费；违反“停用/模式变化零新开仓发送”。与 F-30 的已修路径不同，这是执行模式本身。
- **关闭条件**：把 exact 与全部实际参与解析的回退层纳入同一锁域和 gate 版本/值比较（或让任一层写入原子失效所有受影响令牌）；补“策略无覆盖→变更 instrument/account 默认→旧 token 必须拒绝、重新签发按新模式、CLOSE 合法路径仍可用”的确定性交错/真库测试，外部写次数为 0。同步说明设计/API。

### F-34（P1，AC-5）：NULL 分仓意图/持仓不进回退桶比较，可重复超额

- **位置**：`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/RealExecutionAdmissionService.java:1006-1096,1104-1154`；`tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PaperService.java:526-531,628,700-706`；`runtime/python/tradepulse_runtime/execution_engine/db.py:1902,1966-1984`。
- **机制**：`checkBucket` 对回退桶只把局部 `bucketId` 替换为任务/策略键再按 `allocation_id=:bucketId` 比较；锁定版本同样如此。若 intent/order 的 `allocation_id` 为 NULL（任务非空时 PaperService 合法可产生，真实成交复制 NULL 意图），持仓分仓也为 NULL，它不命中任何按 allocation_id 统计的桶行，故不占额。多个不同合约/工具落到同一任务回退桶时，各自只看到不含 NULL 意图/持仓的预算并都能过。`position_allocations` 入 gate（F-30）不能补这个 NULL 键缺口。
- **影响/触发**：新开 REAL 意图或已有 NULL 归属持仓占用回退桶保证金后，另一笔仍被放行；并发/顺序多次可反复突破限额，存在真金超额风险。
- **关闭条件**：回退桶统计必须包含 NULL allocation 的归属意图/持仓（按 account/task/strategy 等与解析键一致的口径），且必须在与签发/消费相同锁域中生效；签发/消费行为一致。补 NULL allocation 单据占额、两不同合约共享同一回退桶、已成交持仓占额、非本任务/非本桶不误伤、CLOSE 合法通过的测试；更新设计/API 与迁移说明（如需）。

### F-37（P1，AC-6）：已提交标记先于外部发送，崩溃/网络失败后永久 UNKNOWN 且无收敛

- **位置**：`runtime/python/tradepulse_runtime/execution_engine/real_execution.py:1146-1167,822-844,2363-2423,1864-2069`；`runtime/python/tradepulse_runtime/execution_engine/db.py:837-848`；`iterations/022/implementation-report.md:244`。
- **机制**：`process_real_order` 本地用尽许可后就 `db.mark_submitted` 把订单 NEW→SUBMITTED 并先 `conn.commit()`，之后才 `_place_once` 发 POST，再 `_persist_place_result`。若在两者之间进程崩溃/被杀，或 POST 超时/连接异常且交易所实际未收到，持久状态就是 `orders=SUBMITTED`、`intent=SENDING`（后转 `UNKNOWN`）。恢复对 UNKNOWN 只扫描（pending/fills/history），`_finish_unknown_scan_no_match` 只安排下一次重试，永远保持 UNKNOWN，不清算；也无任何恢复阶段把该订单标记为本地拒绝或重试。
- **影响/触发**：B 报告第 244 行承认的 crash window。结果是交易所无此单、界面/账务却显示已提交，意图永久 UNKNOWN；不重复提交的保守选择避免了双重下单，但没有满足“失败恢复后状态一致、无永久 UNKNOWN”。R22-2 明示要求对超时/故障交错断言这一约束，故为阻断项。
- **关闭条件**：分离“订单已对外提交”与“本地打算提交”的持久状态；在无法证明是否发送时，不能停在无限 UNKNOWN。给出不重复真实下单的闭环协议：若依赖同 `clOrdId` 幂等重发，须有交易所契约/离线测试证明同号只成交一笔并覆盖查询最终一致；否则进入明确的待人工处置终态并提供确定性修复动作，而不是无限自动扫描。用故障注入覆盖 `mark_submitted` 提交后、POST 前、POST 中、收到受理后各崩溃点，断言最终无永久 UNKNOWN、无重复外部提交、订单与意图一致；同步状态机文档与测试。

## 非阻断发现与改进

- **F-35（P2，AC-6）：F-33 二分 fills 的行数预算重复计页，可误报永久 PAGINATION_INCOMPLETE。** `execution_engine/real_execution.py:1959-1961` 每页都做 `scanned += len(rows)` 并持久化 `rows_scanned`，父页被切成两个时间窗口后同一批成交会被再次计入；`deepcoin.py:73-76` 的 `MAX_FILL_ROWS=100000` 因此不是实际唯一成交上限。几段活跃行情里记录量远低于 100k 时，重复计数的累计已可越限；失败会持久化 `read_failures` 且保留同一 scan，后续每轮立即命中阈值，退避不解除，目标订单可能永远 UNKNOWN。建议按唯一 tradeId 计实际覆盖行/预先预算并显式扣除已覆盖，新增重复窗口与大成交数测试，验证有界查询后仍可收敛。历史提前停止依赖非零且单调的 `cTime`（`:2029-2038`），未在真实响应证明，建议保留明确边界测试/文档。
- **F-36（P2，AC-5）：许可消费用锁前捕获的时间。** `RealExecutionPermitService.java:568` 取 `now`，`:600-660` 才取行锁，`:696` 用旧时间判 stale。虽 Python 发送前真实时间复核避免实际过期发送，但 Java 返回可与当前时间不一致。建议锁后重取时钟并覆盖临界过期测试。
- **O-7（非阻断）：Python 新返回码未全入契约文档。** 设计/API 已有 `ADMISSION_CONSUME_BUSY`、`ISSUE_BUSY`，缺本轮 `ADMISSION_CONSUME_UNAVAILABLE`、`PERMIT_CONSUMED_NOT_SENT` 的语义/重试建议；Web 映射若已覆盖，应同步说明。
- **F-33 优化仍不足**：UNKNOWN 页预算和退避已实现，但单 worker 串行机制未变；应给出较大历史/持续 ReadFailed 时领单、强平的最大延迟实测，避免“有预算”但生产长期饥饿。

## 结论与下一步

**CHANGES_REQUESTED。** R22-1/P1 仍然 FAIL；R22-2/P1 因 F-37 的恢复闭环缺口仍 FAIL。A 已写第 23 轮修复提示词 `iterations/023/repair-prompt.md`；由 B 在现有 PIR 迭代、同一工作分支修复后重新送审，不新增协议版本。F-30/F-31/F-32 的进展保留，不能回退。真实下单与 AC-7 继续暂停，须用户单独授权。
