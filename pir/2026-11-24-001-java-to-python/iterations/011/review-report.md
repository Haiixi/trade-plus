# 第 11 轮独立评审

**CHANGES_REQUESTED** · 2026-11-26。Java 和 Python 现已对未收盘 5m 行情给出相同决定。阻断本轮的是复跑脚本的资源清理。独立故障注入复现了停库状态未知时删除数据、迁移进程失去登记，以及监听线程启动异常时跳过后续清理。

## 本轮必达项

| 本轮标准 | 判定 | 独立验证 |
| --- | --- | --- |
| AC-3 / AC-4，收盘决定、批次时钟及拒绝副作用 | PASS | 冻结时钟下，提前提交返回 400，恰在宽限边界返回 200，越界 1 ns 返回 400。混合批次读取一次时钟。两次真实运行中，两端均以 `not a closed 5m candle` 拒绝同一根当前行情。SQL 均为零行，按品种从行情计算的检查点未前移，独立 LISTEN 的 TIAUSDT 事件为零。 |
| AC-3 / AC-4，正常与受控退出、清理归属 | FAIL | PG16 正常流程退出 0，角色创建前受控失败退出 1。每次均从进程日志提取并另行探测全部 6 个端口，均已关闭，两个专属工作区均已删除。取得失败和明确停库失败的已有测试通过。下述 F1–F5 涉及其他实际可达的分支。 |
| AC-3 / AC-4，历史纳秒样本及幂等 | PASS | 两端接受 6 月 4 日的两个样本，SQL 和检查点分别到 `.123457` 和下一整秒。各端两个首次事件保留原始纳秒，四组新 nonce 重发均为 `changed=0`，无新增事件。未对齐样本两端 400、零行、零事件。 |
| AC-5，受影响的 runner 和回滚 | PASS | 受限独立 runner 产生恰好一个信号。重发后计数保持 1，强制批次失败后无新增 K 线、事件或信号。定向 pytest 共 16 项通过。 |

[独立复跑记录及故障注入结果](evidence/review-verification.txt)

## 必修问题

1. **F1 · P1 · 数据库状态未知时仍删除数据。** `pg_ctl status` 返回 4 表示数据目录不可访问。脚本把所有非零码都当作已停止。启动返回非零且查询返回 4 时，脚本跳过停库。停止返回 0 但查询返回 4 时，脚本也放行删除。两种替身实测中 `pgdata` 均消失，清理均报告成功。记录启动尝试，区分运行、已停止、未知，在未知时保留恢复目录并报告状态码。[状态判断](../009/evidence/run_ingest_suite.py#L130) · [启动登记](../009/evidence/run_ingest_suite.py#L385)
2. **F2 · P1 · Java 迁移进程退出前即解除登记。** 当 `migrate.stop()` 返回 False，下一行仍把进程移出清理表。注入克隆失败后最终清理再无该服务，停进程只调用过一次，数据目录已删除。应当在确认退出后才继续克隆、解除登记，并使最终停止可以重试。[迁移服务](../009/evidence/run_ingest_suite.py#L424)
3. **F3 · P1 · 监听线程启动失败会中断整段清理。** 脚本先登记四个监听器再启动。清理时对未启动线程执行 `join()` 抛出 RuntimeError，实测后续服务收到零次停止调用。按成功启动的线程登记，遇到单个清理异常仍应尝试停止其余已取得的资源，汇总未确认的状态。[监听器登记](../009/evidence/run_ingest_suite.py#L486) · [退出清理](../009/evidence/run_ingest_suite.py#L162)
4. **F4 · P1 · 临时目录向所有本地账户开放写权限。** 在默认系统临时目录中，`mkdtemp` 成功后脚本将专属目录改为实测的 `0777`。其他本地账户因此能够更改目录项，递归删除时无法保证所有内容均属此次运行。按运行账户和 postgres 的实际需要设置目录与日志权限，取消其他账户的写权限。[工作区权限](../009/evidence/run_ingest_suite.py#L123)
5. **F5 · P2 · 删除失败仍报告清理成功。** 对已登记路径注入 `os.rmdir` 权限错误，工作区仍存在，`cleanup()` 返回 None 并记录 `cleanup done`。这直接影响“临时目录清理完毕”的验收。应保留具体路径和错误，令完整入口返回失败。[删除结果](../009/evidence/run_ingest_suite.py#L201)
6. **F6 · P2 · 行情的 `asOf` 有 1 微秒的可见差异。** 本轮从同一个时钟派生写入时间时将纳秒截断。以 `00:14:55.999999900Z` 为参考，Python 写入 `00:14:55.999999Z`，Java 的 JDBC 时间戳绑定转换为 `00:14:56Z`。行情响应对外返回该字段。写入时沿用 Java 的微秒舍入，收盘决定继续使用原始纳秒。[Python 转换](../../../../runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py#L343) · [Java 写入](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ingest/CryptoIngestService.java#L209) · [响应字段](../../../../runtime/python/tradepulse_runtime/public_api/marketdata_service.py#L250)

## 回归测试建议

实时样本使用两次系统读秒计算当前桶。若两次读取跨秒，会生成未对齐的开盘时刻，对齐错误也能通过现有的通用 400 断言。本次两次独立运行均收到预期收盘错误。后续可从同一个时刻计算桶起点，并断言拒绝原因。实施方补充的随机扫描混用了 epoch 秒和纳秒，其样本仅覆盖拒绝侧。此次另扫 3,000 个边界样本，含 1,801 个接受和 1,199 个拒绝，均符合 Java 的 Instant 比较语义。[实时样本](../009/evidence/run_ingest_suite.py#L779) · [实施方扫描](evidence/executor-boundary-sweep.py#L89)

## 基线、范围和核验限制

- 批次 `pir/2026-11-24-001-java-to-python/`，来源 PIR，送审状态为第 11 轮 `READY_FOR_REVIEW / IMPLEMENTING`。核对原始方案、首轮派工、第 10 轮评审、本轮派工和 COMPLETED 实施报告。执行方的补充记录用于追溯。[方案](../../plan.md) · [首轮派工](../../implementation-prompt.md) · [来源评审](../010/review-report.md) · [本轮派工](repair-prompt.md) · [实施报告](implementation-report.md)
- 分支 `codex/java-to-python-migration`，原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。核对基线到 HEAD 的 69 个文件、空暂存区、23 个未暂存跟踪文件以及新增评审产物前的 201 个未跟踪文件。上述数量含多轮累积工作。本轮四个相关文件逐个读取，SHA-256 均匹配实施报告。原 Java、历史迁移、POM、Web/UI 和规格跟踪文件无差异。`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 按既有归属记录。
- 真实入口使用 JDK 25、回环和一次性 PG16 克隆库，Python 会话分别为 UTC 与 Asia/Shanghai。为隔离工作目录的开放权限，两次独立复跑均在本次评审创建的受限临时父目录下运行。异常清理用隔离目录和替身复现。F6 使用冻结 Python 时钟及项目 pgJDBC 42.7.11 绑定行为对照。
- 全量回归沿用实施方一次性 PG16 自验的 401 通过、2 跳过、1 项既有 OKX 失败。此次独立评审未重跑全量、PG17、React、WS/SSE/MCP 或 8080 回切。批次 HTTP 为 30/100，7 项发版标准均仍有待办。AC-1 剩余映射与前端、AC-2 历史互通、AC-3 其余迁移与通道、AC-4 其余采集与重算、AC-5 计算交易、AC-6 实时协议及 AC-7 接管回切继续按原方案跟踪。[执行方补充记录](evidence/executor-self-check.txt)

## 下一步

第 12 轮由 B 修复 F1–F6，使用本报告的故障条件和两个固定写入时刻复验，再跑已通过的行情与 runner 回归。[第 12 轮修复派工](../012/repair-prompt.md)
