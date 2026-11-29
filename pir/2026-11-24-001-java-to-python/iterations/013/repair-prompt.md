Prompt status: READY

# 第 13 轮缺陷修复派工

你是任务 `2026-11-24-001-java-to-python` 第 13 轮实施者 B。任务根为当前 TradePulse 仓库，批次为 `pir/2026-11-24-001-java-to-python/`，规划来源为 PIR。批次目标是由 Python 接管 8080 并保持客户端、PG、worker 和 Java 回切兼容。来源为本批次 `iterations/012/review-report.md` 的 CHANGES_REQUESTED。本轮修复验收套件的迁移进程停止重试和监听线程退出确认。

## 接手与基线

编辑前读取仓库适用规则、`.cursor/rules/superpowers-docs.mdc`、`docs/superpowers/README.md`、批次的 `state.yaml`、`plan.md`、`implementation-prompt.md` 以及第 12 轮派工、实施报告和评审。先核对任务、轮次 13、来源评审与历史、活动指针 `artifacts.repair_prompt: iterations/013/repair-prompt.md`、提示词首行 READY 与接收的内容。

分支 `codex/java-to-python-migration`，原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，预期当前提交 `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 4–12 轮累积源码与测试尚未提交，第 12 轮有评审证据及本轮新增派工。`.zcode/` 和 `runtime/python/tradepulse_runtime/quant/` 属其他工作。核对工作区和历史归属。第 12 轮完成时的受影响文件 SHA-256 如下，路径相对任务根。

| 路径 | SHA-256 |
| --- | --- |
| pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py | 9b9e53b9729479cddfcac975738b47ee742ce6f3d4edce8a2f65b3597c785c23 |
| runtime/python/tests/test_pir11_suite_cleanup.py | 83e07b96a5835624e86df8d17f4f58f83e1bfb27b5800770d8634b19f00dc1b9 |
| runtime/python/tests/test_public_api_ingest.py | 541932c557d62ac9eb2ef04e5333e4d5de768eb289898b571c89ded3be39c4df |
| runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py | ea3388bd24b99cfda9c1e6607ee1fbfb4e416d7baeb527864f427d4bd6b0af3a |

从 ITERATING / CHANGES_REQUESTED 接手。旧轮、批次或内容错误，或已处于送审、评审、批准、规划时，只读返回实际派工和已有报告。同轮 IMPLEMENTING / IMPLEMENTING 按 next_action 及本轮检查点核验已完成项。BLOCKED 仅在恢复责任归 B、解除条件已实测且有效派工就绪时接续。活动派工自身冲突或基线差异归属无法解释，保留阶段、迭代、现场及报告指针，记录 BLOCKED 和恢复动作。完成开工核验后设 IMPLEMENTING / IMPLEMENTING。

## 范围与约束

修改上述 `iterations/009/evidence/run_ingest_suite.py` 和 `runtime/python/tests/test_pir11_suite_cleanup.py` 中相关清理逻辑与回归，其他写入限本批次第 13 轮报告、脱敏证据及实施状态。Java、原始 SQL/POM、业务 API、已有 worker 和 8091、Web/UI、规格、历史评审和其他批次作为参照。使用本次拥有的资源、回环和一次性测试材料。保留用户和前序轮次工作，遵守批次对敏感配置、生产操作与 Git 提交、推送的限制。

## 本轮必达结果

从仓库根先运行 `runtime/python/.venv/bin/python -B pir/2026-11-24-001-java-to-python/iterations/012/evidence/review-lifecycle.py`。脚本打印观察值。对照来源评审和 `iterations/012/evidence/review-lifecycle.txt`，先留存两处失败，再复验修复后的相同路径。

| 批次 AC | 验证入口、输入及必达结果 |
| --- | --- |
| AC-3/4 迁移进程 | 保留同一个真实 Service、日志句柄和 stop 方法，在进程边界注入首次 terminate / kill 等待超时。原始迁移中止，克隆次数为 0。若最终清理时进程已退出，应确认退出、日志能安全收尾、已停止的集群和目录得到回收，入口保留原始迁移失败。反例让最终轮询仍未退出，此时应保留目录、报告 migrate-java 并非零退出。测试覆盖重复调用同一实例。 |
| AC-3/4 监听线程 | 让一个已登记的真实 Thread 在 join 的等待期限内保持存活。等待返回后若仍存活，完整入口返回非零、报告监听器名称和保留路径，并继续其余已取得的监听器、服务与 PG 的收尾。测试在观察后释放并回收自己的线程。正常及时退出应成功回收，已有中间启动失败和显式清理异常用例继续通过。 |
| AC-1/3/4/5 受影响回归 | 在 runtime/python 执行 `.venv/bin/python -B -m pytest -q tests/test_pir11_suite_cleanup.py tests/test_public_api_ingest.py tests/compat`。原 32 项和新增回归在具备 postgres 账户与权限的同等环境通过。仓库根以项目虚拟环境运行 `iterations/009/evidence/run_ingest_suite.py`（脚本路径相对批次），设置 PIR_EVIDENCE_ROOT 为本轮证据目录，随后用 PIR10_FAIL_BEFORE_ROLE=1 重跑。正常退出 0，受控失败在指定位置返回非零，两次各自 6 个端口关闭、专属工作区消失。保留第 12 轮已通过的停库保护、目录权限与删除诊断、冻结 as_of 舍入、实时与历史行情、四组重发、独立 runner 信号与回滚断言。 |

全批次另有 70 个 HTTP 映射与 React、历史身份与密文、其余数据库迁移和事件、行情采集与重算、交易和计算、实时协议、接管与回切。进度依据为 `plan.md` 中 AC-1 至 AC-7。

## 自验和交接

本轮由 B 及其实施子代理完成自验。每项必达结果记录输入、命令、实际与预期、退出码及证据。报告与持久附件仅保留脱敏材料。可修复的失败在同一轮修复并复验。PARTIAL 或已有源码变更的 BLOCKED 保存 `iterations/013/implementation-report.md`，列相对路径、归属及字节 SHA-256 或 DELETED，更新 workspace.current_revision、workspace.current_dirty_files 和下一步。只剩外部阻塞且缺乏等效验证时设置 IMPLEMENTING / BLOCKED，记录解除条件。全部必达项有 PASS 证据后在同一路径保存 COMPLETED 报告，刷新本轮报告指针并置 READY_FOR_REVIEW / IMPLEMENTING。next_action 交独立的 A 评审。B 仅更新本轮实施状态、检查点、工作区记录和实施报告指针，轮次、history、派工与评审归 A。报告采用以下完整骨架。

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
