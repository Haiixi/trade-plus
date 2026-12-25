# PIR 2026-12-13-001 第 23 轮独立评审报告

- 结论：**CHANGES_REQUESTED**，执行者 **86/100**
- 评审：A（独立）；2026-12-21；PIR 2.3.0
- 仓库/分支：`trade-pulse` / `features/261213-trend-smc-full-chain`
- 送审实施报告：`73e8c8ddcd76989e8e48b68ac3e372f434330080`
- 送审源码：`c43528f1002ea0f11b16b4eb4c2e3a1b00a5ccdd`（父 `f42ae45`），源码改动 28 文件 `+4966/-316`
- 范围：仅 A 评审与交付物；不修改产品源码、不进入 AC-7、不使用真实凭据、不发送真实订单。

## 验收结论

| 项 | 优先级 | 结论 | 摘要 |
|---|---|---|---|
| AC-1 | P0 | PASS | 保持第 22 轮已通过结论，本轮未发现回归 |
| AC-2 | P0 | PASS | 同上 |
| AC-3 | P0 | PASS | 同上 |
| AC-4 | P0 | PASS | 同上 |
| AC-5 | P1 | **PASS**（R23-1） | 执行模式全解析链同锁域、NULL 回退桶占额、锁后时钟与 O-7 均达到关闭条件；F-34 仅余非阻断尾窗 |
| AC-6 | P1 | **FAIL**（R23-2） | F-37 两阶段与人工闭环主项成立；F-38 使已受理订单可能被 history 早停反复跳过，约 1 小时后误转人工 |
| AC-7 | P1 | UNVERIFIED | 按用户 2026-12-20 决定继续暂停真实下单 |

整体 **5/7（71.4%）**；P0 4/4；P1 1/3。本轮 R23-1 通过、R23-2 未通过。

评分：从 100 分扣 F-38（P1，恢复误判且新测试固化错误假设）−10；F-34 残余（P2）−2；F-39（P2）−2。同一根因只计一次，B 报告把早停视为已安全不另重复扣分。

## 核验范围与方法

- 已 fetch 并核对本地/远端 `HEAD` 同为 `73e8c8d`，送审源码 `c43528f` 在其父链上。阅读 023 修复提示词、实施报告、A 022 报告、相关设计/API 文档以及本轮新增/调整测试。
- **A 独立复跑**：在 Python 隔离环境运行 R23 focused，**237 passed in 35.43s**；运行 Web Node 测试，**465 tests / 464 pass / 0 fail / 1 skip**。原始输出保存于 `iterations/023/evidence/review-r23-independent-python.txt` 与 `review-r23-independent-web.txt`。这些只覆盖相应的 focused/Web 集合。
- **限制**：本机无 Docker/隔离 PostgreSQL，A 未独立重跑 Java、Python 集成/全量、延迟和离线全链。B 报告自验为 Java focused 70 / 全量 1509 全绿、Python focused 237 / 集成 55 / 全量 1202 pass 3 skip、离线全链 215/215；这些数字未被否定，但不替代独立源码核验，也不足以放行 F-38。
- A 直接读取关键源码和测试行，并分别以 JAVA/Python 只读复核交叉核对；F-38、F-39 与 F-34 残余最终由 A 依据实际代码路径定级。

## 已关闭与保留项

- **F-29 关闭（R23-1）**：账户级执行模式咨询锁统一覆盖 exact 与所有实际参与解析的回退层；issue/consume 重新读取解析链，gate 比较完整链，CLOSE 保持合法。B 的 Java 交错测试声称覆盖回退层变更拒绝、无影响层放行与锁等待，A 的源码核验未见静态缺口。
- **F-34 主项关闭，保留 P2 残余**：NULL allocation 的归属意图与 REAL 持仓已按 task/account/strategy 口径进入回退桶，跨合约、混合与持仓占额均已覆盖。原 P1“NULL 完全不占额”已不再成立；锁后新增贡献者的窄窗口见非阻断 F-34。
- **F-36 关闭**：consume 在取得全部门禁锁后才取 `Instant now`，过期、行情新鲜期、日界与 CAS 使用同一时刻。
- **O-7 关闭**：设计与 API 已说明 `ADMISSION_CONSUME_UNAVAILABLE`、`PERMIT_CONSUMED_NOT_SENT` 的语义、客户端动作，Web 映射与说明同步。
- **F-37 关闭**：prepared SENDING 与已经可能外发的 UNKNOWN 分离；60 秒未启动本地原子拒绝、零 POST；UNKNOWN 期限检查优先于退避与扫描，到期 CAS 为 `MANUAL_REVIEW`，`resolve_manual_review_intent` 给出不重发的确定性人工动作。B 的故障注入测试与 A 读到的状态路径一致。
- **F-33、F-35 主项关闭**：fills 只在叶子窗口按唯一 tradeId 计量，满页父窗不再重复计数，旧 scan 的虚高计数清零；持久游标与退避保留。F-35 的 history 早停安全部分不成立，按新根因记为 F-38，不重复保留旧账。
- **开放项**：F-38（P1，阻断）；F-34 残余（P2）；F-39（P2）。

## 阻断发现

### F-38（P1，AC-6 / R23-2）：history 按 ordId 翻页却以页内 cTime 提前停止，下一页的真实匹配订单会被跳过

- **位置**：`runtime/python/tradepulse_runtime/execution_engine/deepcoin.py:871-908`；`runtime/python/tradepulse_runtime/execution_engine/real_execution.py:1899-1948,2288-2341,1875-1886,2011-2016,2142-2154`；`runtime/python/tests/test_real_execution_state_machine.py:3757-3807`。
- **机制**：`history_page(inst_id, after)` 的 `after` 是上一页最后的 `ordId`，契约明确“按 ordId 倒序”。`real_execution.py:2316-2322` 却在满页时仅凭 `_history_can_stop_early(oldest, created_ms)` 结束扫描；该判断只用当页最老 `cTime < created_at - 300000ms`。`_history_oldest_c_time_ms` 只验证页内 `cTime` 非递增，无法推出下一页也不可能更晚或含有目标。接口顺序是 ordId，代码也没有跨页 `cTime` 单调的证据。
- **错误测试固化**：`test_unknown_history_safe_old_ordered_page_stops_early_and_never_requests_next`（3757-3807）第一页放满旧 `cTime` 的无关订单，第二页明确放有 `clOrdId` 匹配的 `later-target`，却断言只调用一次 history、意图保持 UNKNOWN、扫描被清空。这不是“安全提前停止”，而是把会漏掉真实订单的行为写成预期。
- **影响/触发**：真实已受理、已成交或已撤单的订单若在后续页，会被每轮从第一页重新扫描后重复早停。`_finish_unknown_scan_no_match` 清空游标并按退避重试；持续到默认 3600 秒后，`_recover_unknown` 将其误转 `MANUAL_REVIEW`。结果是至少一小时内无法自动绑定/入账，最终需要人工处理；直接违反 R23-2“无永久 UNKNOWN、恢复一致”和 F-35“避免错误提前停止”的验收条件。
- **关闭条件**：删除或严格限定 history 提前停止——仅在存在可验证的跨页排序契约时使用，不能以页内 `cTime` 推定下一页；否则沿 `after` 继续到非满、游标耗尽或页上限。把上述测试改为必须请求第二页并绑定 `later-target` 得到一致终态；保留坏 `cTime`/页内乱序继续翻页用例，并新增确定性测试证明当前代码漏目标。同步更新设计 §12/§18.5 与 API 中 history 排序/停止契约，修正 B 报告“安全有序页才早停”的表述。

## 非阻断发现与改进

- **F-34 残余（P2，AC-5）**：存在可复现的收回顾快照窗口。issue/consume 只锁定既有候选集合与持仓，`PaperService.createRealSubmitIntent` 插入新的 NULL allocation 意图或成交写入新的 REAL 持仓无需先取得这些行的锁；若在目标事务最后一次候选/持仓复核后提交，目标仍用旧快照放行。`f34-adversary` 与 A 进一步核验后确认：新意图必须另走 `issue`，而该 `issue` 会看到原意图或已落库持仓；成交写持仓也要等账户共享锁释放，因此**未发现两笔同时获许可或实际超桶外发**，不再维持 P1。建议为每个回退桶设置所有新意图/持仓写者与 issue/consume 共用的桶级串行化（或等价快照版本/CAS），并补“复核后插入并提交”的确定性交错测试。
- **F-39（P2，AC-6）**：`real_execution.py:1327-1354` 的 `_bind_venue_order` 正常路径用 `expected_state="UNKNOWN"`，但捕获 `UniqueViolation` 后回滚，再以 `db.update_submit_intent(...)` 无 expected_state 地写 `state="BOOKING_HELD"`。该更新只按 `id` 条件（`db.py:1681-1724`），若回滚与 fallback 之间意图已被并发推进为 `MANUAL_REVIEW` 或 `REJECTED`，会被覆盖，人工决定/终态可能丢失。应把 fallback 也做成仅 `UNKNOWN → BOOKING_HELD` 的 CAS，0 行则回滚不改；补该竞态的确定性测试。触发窗口窄且不自动重发，列为 P2，可随下一轮一并关闭。
- 非阻断改进不改变 R23-1 通过：F-34 原 P1 已完成其核心关闭条件，残余仅影响边界一致性与测试完整性。AC-5 已具备可验收结论；AC-6 的阻断仍是独立的 F-38。

## 结论与下一步

**CHANGES_REQUESTED。** R23-1（AC-5）通过，R23-2（AC-6）因 F-38 仍 FAIL；整体 5/7，P1 1/3。A 已写第 24 轮修复提示词 `iterations/024/repair-prompt.md`，由 B 在现有 PIR 迭代、同一工作分支修复后重新送审，不新增协议版本。F-29/F-33/F-35/F-36/F-37 与 O-7 的进展保留，不能回退。真实下单与 AC-7 继续暂停，须用户另行授权。
