# 第 10 轮独立评审

**CHANGES_REQUESTED** · 2026-11-26。指定的三个历史纳秒样本已在 Java 和 Python 对齐。当前五分钟 K 线的收盘校验仍会接受 Java 拒绝的数据，验收脚本的异常清理也仍有归属缺口。

## 本轮必达项

| 验收项 | 判定 | 独立观察 |
| --- | --- | --- |
| AC-3、AC-4 行情决定、存储、检查点与通知 | FAIL | 6 月 4 日两个成功样本均返回 200，SQL 和检查点分别舍入至微秒和下一秒，首次通知保留原始纳秒。两个样本在两端用新 nonce 重发，四组均 changed=0，通知数保持 1。未对齐的历史样本两端均返回 400，零行、零通知。实时未收盘样本出现相反的决定。 |
| AC-3、AC-4 独立复跑、资源归属与清理 | FAIL | 正常与创建角色前受控失败分别退出 0 和 1。两次退出后各自的 6 个端口均已关闭，无本次临时目录残留。两处 Java 配置显式绑定回环，Python 两种 DSN 的 SHOW TimeZone 分别为 UTC 和 Asia/Shanghai。资源创建或停止失败的清理路径仍不满足归属要求。 |
| AC-5 本轮受影响的策略信号回归 | PASS（本轮样例） | 正常集成入口通过其受限独立 runner、单信号、重复提交与回滚断言。 |

本轮以仓库实际签名入口、Java/Flyway 克隆的 PG16 数据库和独立监听连接复核。实施套件中的详细纳秒样本使用 6 月 6 日，仅重发 Python 的第一个成功样本。本次另测派工指定的 6 月 4 日和全部四组重发。[独立运行记录](evidence/review-verification.txt)

## 必修问题

### P1 · Python 在行情收盘前写入并通知

Python 的 `_validate` 用开盘时刻与逐根读取的系统时间加 5 秒比较。Java 在批次入口取得一次时钟，用开盘时刻加 5 分钟与该时钟加 5 秒比较。对同一根实际尚未收盘的 5 分钟行情，本次双端 HTTP 得到 Java 400、零行、零事件，Python 200、一行、一个 `candle_updated` 事件，且检查点已经前移。固定时钟下，恰好到达宽限边界两端均接受，越过 1 纳秒时 Python 仍接受。修复时对全批次使用同一参考时刻，按 Java 收盘和宽限语义比较原始纳秒，保留数据库边界的舍入。[Python 校验](../../../../runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py#L349) · [Java 对照](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ingest/CryptoIngestService.java#L144) · [实测](evidence/review-verification.txt)

### P1 · 复跑脚本可能清理未取得所有权的目录

脚本先生成三个路径，再逐一 `mkdir`。任何一步创建失败都会进入相同的 `finally`，对三个路径无条件执行目录删除。另一个异常分支忽略数据库停止失败，随后仍删除数据目录并记为清理完成。这两处由控制流确认。实测的正常和受控失败均成功停库，此次未对共享目录执行破坏性实验。修复时原子取得专属目录，只登记并清理本次成功创建的资源，确认集群停止后再回收数据。停止失败须可诊断并保留恢复所需资源。[目录取得](../009/evidence/run_ingest_suite.py#L249) · [退出清理](../009/evidence/run_ingest_suite.py#L802)

## 评审基线和批次进度

- 任务 `2026-11-24-001-java-to-python`，来源 PIR。原始干净提交 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，当前分支 `codex/java-to-python-migration`，HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。核对原方案、首轮派工、第 9 轮评审、第 10 轮派工和实施报告。[原方案](../../plan.md) · [首轮派工](../../implementation-prompt.md) · [第 9 轮评审](../009/review-report.md) · [本轮派工](repair-prompt.md) · [实施报告](implementation-report.md)
- 核对基线到 HEAD（69 个文件）、暂存区（空）、未暂存的跟踪改动（23 个文件）和评审产物落盘前的未跟踪文件（179 个）。核对相关未跟踪源码、测试和验收脚本的内容，原 Java、迁移 SQL、POM、Web/UI、规格的跟踪文件均无差异。第 4–10 轮改动共用工作区，实施报告未给出逐文件哈希。本次独立重跑时核对的 SHA-256 为 `crypto_ingest_service.py` 的 `a7a365ca06dcf52fe61c7603deda56d2e564c2fd495f307ff7f45810c736b2b1`、`test_public_api_ingest.py` 的 `a10a74e0f7945eb351499cfb2d669e9f008add97c073a48190bb1a62f8644939` 和 `run_ingest_suite.py` 的 `5ab7aa919234059eae47f51b9e47e693bab712e8a0a3db85512a4ed1d75eb3dd`。`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 按批次登记归属其他工作。
- 本次定向 pytest 9 项通过。HTTP 契约 30/100，发版标准完整通过 0/7。AC-2 至 AC-5 均有部分证据，AC-1 的完整 HTTP/React、AC-6 的实时协议、AC-7 的接管和回切仍待交付。全量测试沿用实施者记录的 394 通过、2 跳过和 1 项既有 OKX 失败。本轮没有重新执行全量、PG17 Compose 或整套回切。[契约记录](evidence/contract-coverage.txt) · [既有全量记录](evidence/pytest-full-with-pg.txt)
- 原方案列七个实施步骤，首轮派发整项迁移，没有固定总轮数。至第 10 轮送审共九次后续派工。第 11 轮派工限本报告的两处必修问题和受影响的回归，其他发版工作继续按原方案跟踪。[第 11 轮派工](../011/repair-prompt.md)
