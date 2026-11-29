# 第 13 轮独立评审

**CHANGES_REQUESTED** · 2026-11-26。上轮的两个原始复现样本均已通过。迁移进程在最后一次等待超时时退出的分支仍会误报清理失败并遗留目录。

- **整体批次进度 0%（0/7）**。按原方案完整通过的发版标准计。HTTP 已注册 30/100 个映射。其余 HTTP 与 React、历史身份和密文、数据库与事件、行情重算、交易计算、实时协议、接管与回切仍有待办。
- **第 13 轮进度 66.7%（2/3）**。监听线程退出确认及受影响回归通过。迁移进程停止重试尚有一个已复现的失败分支。[本轮派工](repair-prompt.md)
- **本轮执行者评分 88/100**。从 100 分起评。迁移停止在最终超时处漏查退出状态，扣 8 分。可选全量复跑脚本未显式绑定 Java HTTP 回环地址，扣 2 分。该脚本使用“开始 V28”日志作为迁移完成条件，扣 2 分。既有 OKX 失败和后续计划内交付均未扣分。[退出状态复现](evidence/reviewer-final-poll.txt) · [可选脚本](evidence/full-regression.sh#L23)

## 必修问题

**P2 · 最后一次等待超时后跳过了退出状态检查。** 在最终清理的 `wait(timeout=5)` 抛出 `TimeoutExpired` 后，`Service.stop()` 直接返回 False。独立复验在超时交给调用方前释放自有子进程，并用 `waitid(WEXITED | WNOWAIT)` 确认内核已记录退出码 0。实际迁移控制流仍报告 `migrate-java` 未退出，日志句柄打开且工作区保留。对照场景让子进程继续运行，目录也被保留。两种场景都正确地中止了克隆。此分支直接影响派工要求的“已退出可回收”。让超时路径汇入已有的最终 `poll()`，依结果关闭日志与回收，或维持登记与保留目录。[停止方法](../009/evidence/run_ingest_suite.py#L369) · [双场景输出](evidence/reviewer-final-poll.txt)

从仓库根运行下列脚本可观察两种情况。复现保留实际 Service、文件句柄和清理控制流，由适配器缩短等待并安排退出时刻。两个子进程都在复验结束时回收。脚本输出观测值。

```bash
runtime/python/.venv/bin/python -B pir/2026-11-24-001-java-to-python/iterations/013/evidence/reviewer-final-poll.py
```

## 本轮验收与证据

| 本轮派工 | 判定 | 独立观测 |
| --- | --- | --- |
| 迁移进程停止重试（AC-3/4） | FAIL | 原始样本中进程在清理入口前退出，日志收尾正常、工作区消失、克隆次数为零，原迁移错误保留。进程始终存活时，入口报告名称并保留目录。最后一次超时发生时已可观测到退出 0 的样本仍失败。[原始复现](evidence/reviewer-lifecycle.txt) · [最终等待复现](evidence/reviewer-final-poll.txt) |
| 监听线程退出确认（AC-3/4） | PASS | 真实监听线程在 join 结束时仍存活，main 返回 1、报告监听器名称与保留目录，其余停止操作继续执行。及时退出的对照场景正常回收。[原始复现](evidence/reviewer-lifecycle.txt) |
| 受影响回归（AC-1/3/4/5） | PASS | 定向 pytest 36 passed（原 32 项和新增 4 项），退出 0。真实 Java、Python 与 PG16 正常入口退出 0，角色创建前的受控失败退出 1。从每次进程日志提取 6 个端口，退出后独立连接均关闭，专属目录均已消失。两端未收盘样本均返回明确的 400、零行、无对应事件。历史时间精度、四组新 nonce 重发、冻结时钟 as_of 舍入、独立 runner 单信号及事务回滚断言通过。[正常入口](evidence/reviewer-normal.txt) · [受控失败](evidence/reviewer-controlled.txt) |

定向命令为 `runtime/python` 下的 `.venv/bin/python -B -m pytest -q tests/test_pir11_suite_cleanup.py tests/test_public_api_ingest.py tests/compat -p no:cacheprovider`。两次端到端复验从仓库根运行 `iterations/009/evidence/run_ingest_suite.py`（相对批次路径），设置独立 PIR_EVIDENCE_ROOT，受控样本另设 PIR10_FAIL_BEFORE_ROLE=1。

## 可选全量证据的限制

实施方最终 PG16 全量记录为 **421 通过、2 跳过、1 项既有 OKX 失败**，退出码 1。本次读取了归档输出，未独立重跑全量。归档包含 Flyway 明确完成 28 项迁移的日志。[全量记录](evidence/pytest-full-pg16.txt)

可选复跑脚本只设置随机 HTTP 端口，实际 HTTP 监听地址缺少当次观测。其迁移等待还接受进入 V28 的日志，随即可能停止 Java。复用该附件时应显式绑定回环，并以迁移成功完成或数据库历史核验成功为准。这两处影响附件的复用质量，原始 PG16 输出可独立用于核对测试计数。[Java 启动设置](evidence/full-regression.sh#L23) · [Flyway 完成判定](evidence/full-regression.sh#L30)

## 批次进度、范围和基线

| 原方案标准 | 整项结果 | 剩余交付或证据 |
| --- | --- | --- |
| AC-1 HTTP 与前端 | FAIL | 尚余 70 个 HTTP 映射和 React 客户端全流程。 |
| AC-2 历史身份与密文 | UNVERIFIED | 历史身份、密文双向互通与权限场景。 |
| AC-3 数据库与工作进程 | UNVERIFIED | 历史升级样本、角色边界和四个事件通道的完整对照。 |
| AC-4 行情与重算 | UNVERIFIED | 两套完整采集协议、其余聚合边界和重算生命周期。 |
| AC-5 交易与计算 | UNVERIFIED | 回测、PAPER 成交与持仓、融合与指标全链。 |
| AC-6 实时协议与 Agent | UNVERIFIED | WS、SSE、两种 MCP 传输和工具授权。 |
| AC-7 接管与回切 | UNVERIFIED | 8080 接管及携带新旧数据回切 Java。 |

批次 `pir/2026-11-24-001-java-to-python/`，来源 PIR。已核对原方案、首轮派工、第 12 轮评审、第 13 轮派工及 COMPLETED 实施报告。前轮的批次验收结果仍适用于本轮的业务代码。[方案](../../plan.md) · [初始派工](../../implementation-prompt.md) · [来源评审](../012/review-report.md) · [本轮实施报告](implementation-report.md)

原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，分支 `codex/java-to-python-migration`，HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。基线到 HEAD 有 69 个文件变化，暂存区为空，未暂存跟踪文件 23 个，排除本次评审产物后有 246 个未跟踪文件，包含前序累积工作。本轮套件、清理测试、已保护的行情实现及测试、送审状态文件均与相应摘要一致。`.zcode/` 和 `runtime/python/tradepulse_runtime/quant/` 属其他工作。

## 下一轮

第 14 轮修复最终等待超时后的退出判定，使用本轮正反两个样本和原始清理回归验收。[第 14 轮修复派工](../014/repair-prompt.md)
