Prompt status: READY

# 第 11 轮实施派工

你是 TradePulse 任务 `2026-11-24-001-java-to-python` 第 11 轮实施者 B。任务根为当前 TradePulse 仓库，沿用相对批次 `pir/2026-11-24-001-java-to-python/`。规划来源 PIR，派工类型为缺陷修复。来源为第 10 轮 `iterations/010/review-report.md` 的 CHANGES_REQUESTED，双端实测在 `iterations/010/evidence/review-verification.txt`。原目标是由 Python 接管公共 8080，维持 PostgreSQL、已有用户、Web、采集器、MCP 和独立 worker 的兼容，并演练回切。当前 HTTP 覆盖 30/100，七项发版验收均待完整通过。

## 接手与基线

先读取适用的项目规则（包括 `.cursor/rules/superpowers-docs.mdc`、`docs/superpowers/README.md` 及适用的 AGENTS.md）、本批次的 `state.yaml`、`plan.md`、首轮 `implementation-prompt.md`、第 10 轮派工/报告/评审及对应证据。核对本文件首行、任务 ID、批次、活动轮次 11、`artifacts.repair_prompt: iterations/011/repair-prompt.md`、第 10 轮来源结论与收到的文本。首轮指针 `artifacts.implementation_prompt` 仅供追溯。以状态已生效的活动派工为准。

初次接手状态为 ITERATING / CHANGES_REQUESTED。核对源码、版本、已有修改后记录 IMPLEMENTING / IMPLEMENTING 再动手。同轮中断从当前报告和 next_action 所记未完成项接续，并核对相关未提交文件摘要、重验有变化的行为。遇到旧轮次、来件不符、已送审/正在评审/已批准或规划中，按已有指针只读返回。BLOCKED 时仅在派工要求 B 接手且恢复条件满足后复验；若活动指针、提示词或基线存在实质冲突，保留原阶段和证据，记录差异及恢复条件。

分支 `codex/java-to-python-migration`，原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，预期当前 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 4–10 轮累积改动未提交，按 state.workspace.current_dirty_files、Git 实际差异和第 10 轮评审记录的三个 SHA-256 核对归属。`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 为既有其他工作。第 10 轮评审仅增加批次产物并更新索引。

本轮修改范围是对应的 `runtime/python/tradepulse_runtime/public_api/` 行情逻辑、`runtime/python/tests/` 中相关回归、批次复跑入口 `iterations/009/evidence/run_ingest_suite.py` 及当前轮次产物与状态。Java、POM、历史 SQL、8091 与 worker 原有实现、Web/UI、其他批次和敏感配置均为排除范围。保留既有历史报告、运行证据和其他人的工作。测试用一次性 PG16 克隆库、回环监听与临时身份，不提交或推送。

## 本轮交付与验收

1. **AC-3 / AC-4，已收盘 K 线才可写库并通知。** 参照 Java `CryptoIngestService.java` 在一次 ingest 中取一次 now、在原始 Instant 上判断 openTime 加 300 秒是否晚于 now 加 5 秒。Python 现有 `public_api/crypto_ingest_service.py` 遗漏 300 秒且逐根读取时钟。按 Java 语义修复。固定日期 2025-06-04 UTC，输入完整合法 5m 行情。以 now 00:10:01 检查 open 00:10:00，应拒绝。以 now 00:14:55 检查 open 00:10:00，应接受；同一 now 下 open 00:10:00.000000001 应拒绝。混合批次复用一个时刻判断。经签名 POST /internal/v1/marketdata/crypto/candles 另用当前尚未收盘且距宽限边界足够远的行情在两端验证 400 VALIDATION_ERROR、无行情写入或检查点推进、无通知。真实 PG 或等效冻结时钟回归使用独立 LISTEN 观察，报告注明各自覆盖的层级。
2. **AC-3 / AC-4，恢复时只清理本次取得且已停用的资源。** 第 10 轮报告已定位验收脚本的目录登记和退出清理。为每次调用原子取得专属工作区，再在其中分配数据、套接字、PG 日志及角色脚本。按所需账户授予访问权限，只登记成功取得的资源，确认相关进程和数据库已停止再删除其数据。停止未能确认时返回可诊断的失败，保留恢复所需的目录。用替身或隔离单元测试验证资源取得失败、停库未确认这两种分支不会执行错误的清理；验收只使用本次创建的资源。对完整入口分别运行正常流程和已经提供的 PIR10_FAIL_BEFORE_ROLE=1，在不同 run 目录保留证据。正常返回 0、受控失败按预期非 0，两次各自端口和临时目录均清理完毕，Java 绑定回环，两个 Python 会话显式为 UTC 和 Asia/Shanghai。
3. **受影响的回归。** 沿用第 10 轮证据里的 2025-06-04 三个纳秒样本，经两端实际签名 HTTP、SQL、检查点、独立 LISTEN 复验。两个接受样本都用新 nonce 在 Java、Python 各重发一次，四种组合 changed=0 且无新增通知。确认第三个样本被拒绝且无副作用。保留入口现有的独立 runner 单信号和回滚断言（AC-5），执行 `runtime/python` 下 `.venv/bin/python -m pytest -q tests/test_public_api_ingest.py tests/compat` 和与本次更改有关的新增测试。完整套件入口从仓库根以项目虚拟环境运行 `pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py`，通过 `PIR_EVIDENCE_ROOT` 写入第 11 轮独立证据目录。仅持久化必要的脱敏输出。

其余计划继续按批次排期，涵盖 AC-1 剩余 HTTP 与 React、AC-2 历史身份密文、AC-3 其余迁移与事件、AC-4 其他采集与重算、AC-5 计算和交易闭环、AC-6 WS/SSE/MCP 与 AC-7 接管回切。

## 自验与送审

使用以下完整骨架将自验报告保存至 `iterations/011/implementation-report.md`。逐项给出当前版本、入口、输入、退出码和脱敏证据。记录本轮负责的未提交文件的 SHA-256，删除的记 DELETED。可修复的问题在同轮继续；检查点使用 PARTIAL，保持 IMPLEMENTING / IMPLEMENTING。仅剩外部条件且等效核验也不可用时记录 IMPLEMENTING / BLOCKED、实测原因和恢复动作。所有本轮必达均有 PASS 证据后记 COMPLETED，切换 READY_FOR_REVIEW / IMPLEMENTING，由独立 A 评审。提交检查点或交接时刷新 state.workspace.current_revision、current_dirty_files、阶段、本轮报告指针与 next_action。history、轮次和后续派工由 A 维护。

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

## 相对于提示词的偏离
- 无，或逐项描述偏离及其原因。

## 未解决问题与风险
-

## 建议评审重点
-
```
