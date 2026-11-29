Prompt status: READY

# 第 12 轮缺陷修复派工

你是任务 `2026-11-24-001-java-to-python` 第 12 轮实施者 B。任务根为当前 TradePulse 仓库，批次相对路径为 `pir/2026-11-24-001-java-to-python/`。规划来源为 PIR。来源评审是批次内 `iterations/011/review-report.md`，结论 CHANGES_REQUESTED，复验输入和实际输出见 `iterations/011/evidence/review-verification.txt`。目标是让 Python 公共 8080 与既有 Java 客户端、数据库和独立 worker 兼容，能够回切。本轮交付是验收脚本资源归属和行情写入精度修复。

## 接手与基线

编辑前读取仓库规则（含 .cursor/rules/superpowers-docs.mdc、docs/superpowers/README.md 和适用的 AGENTS.md）、本批次 state.yaml、plan.md、implementation-prompt.md、第 11 轮派工、实施报告和正式评审。核对任务、批次、iteration=12、来源轮次与结论、首行及活动指针 `artifacts.repair_prompt: iterations/012/repair-prompt.md`，粘贴来件须与该文件一致。首轮 artifacts.implementation_prompt 仅用于追溯。当前派工从 ITERATING / CHANGES_REQUESTED 接手。此前各轮报告及归档草稿均以 state.yaml 标明的身份使用。

原始干净基线 8e84954aba4c6ad494aefc87c6c8448e21fc0dfb，预期分支 codex/java-to-python-migration，HEAD 5b55a52d94e4196ab6a0e2b4eeef5d395458dbba。第 4–11 轮已有累积未提交修改，.zcode/ 及 runtime/python/tradepulse_runtime/quant/ 属其他工作。核对工作区、索引、已有改动的归属和第 11 轮的四个 SHA-256（相对于任务根）。

| 文件 | 送审摘要 |
| --- | --- |
| runtime/python/tradepulse_runtime/public_api/crypto_ingest_service.py | 672898598bc8f5242e6a7a87d034a30fc067bc568cdee7390e988bcb5a9ad9e9 |
| runtime/python/tests/test_public_api_ingest.py | 0cc71fa8a279fe4735a1ecdf097e52ce94db6615876b3e217fe70e28b4b1eab7 |
| runtime/python/tests/test_pir11_suite_cleanup.py | 9eed46a83947013ea80407dadd64cf6b70de35759ad70368ffe6c70ed923dfad |
| pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py | f126d1c58dff05c676e680f25baf07a982cae1f1233f1dd107e1c441823f2f42 |

旧轮、错误来件、规划、已送审或正在/已经评审时只读返回现有状态和报告，保留指针。若活动派工本身冲突或基线差异无法解释，保留原阶段、现场、迭代和报告指针，记录 BLOCKED、解除条件和恢复动作。同轮 IMPLEMENTING / IMPLEMENTING 按 next_action 和报告摘要复验后接续。BLOCKED 时只在恢复角色是 B 且已实测解除、活动提示词 READY 时接续。开工核验通过后再设 IMPLEMENTING / IMPLEMENTING。

## 范围

允许修改上述复跑脚本、相关 runtime/python/tests/ 回归、public_api/ 中对应的行情时间转换、本轮批次产物与状态。Java、历史 SQL、POM、既有 worker、8091、Web/UI、docs/superpowers/ 与其他批次仅作参照，保留已有报告及其他工作，不读取敏感配置。不自动提交、推送或切生产。测试使用回环、一次性身份及 PG16 克隆库。故障注入使用替身或本轮拥有的临时资源。

## 本轮必达结果与复验入口

先用第 11 轮的输入复现下列问题，再对最终版本执行相同或覆盖同一行为的验证。沿用套件从仓库根启动的入口和第 11 轮通过的 HTTP/SQL/LISTEN 回归。

| 批次标准 | 输入、步骤 | 必达结果 |
| --- | --- | --- |
| AC-3/4，F1 停库确认 | 在真实 suite 控制流中替换 pg_ctl。分别注入 start 非零且 status=4、stop 成功后 status=4、确认 status=3，以及启动指令被中断且状态不明。另保留明确停库失败、正常启动/终止的样本。 | 能确知已停止时正常回收。未知时仍追踪本次启动尝试，保留恢复数据、给出路径和状态，完整入口返回非零。若状态随后确认为运行，可停止本次集群并验证退出。 |
| AC-3/4，F2 迁移服务 | 让迁移 Java 的首次 stop 返回 False；覆盖后续重试成功与始终未退出两种观察。 | 未确认退出时保留进程登记，停止克隆并进入可重试的收尾；确认退出才解除登记。始终未确认时保留工作区，报告服务名和非零退出。 |
| AC-3/4，F3 监听器 | 依次启动四个监听线程，在中间一个启动时注入失败；另令已启动监听器清理抛错。观察其余监听器、Java/Python 服务和 PG 的停止动作。 | 清理只处理本次取得的资源。一个监听器异常不会跳过其余停止动作。报告仍未确认的资源及保留目录，退出状态能反映失败。 |
| AC-3/4，F4 工作区权限 | 检查实际目录、PG 数据/socket/日志及角色脚本的权限和所属账户，用本次 postgres 角色和运行账户执行完整入口。 | 成功原子取得目录后，工作区及关键目录项对无关账户不可写，本次 PG 能创建日志和 socket 并读取角色脚本。部分取得失败时不删除外来路径。 |
| AC-3/4，F5 删除失败 | 在本次临时目录的 rmdir 上注入权限错误，再跑正常可删除的对照。 | 残留目录时返回可诊断失败，给出路径与错误；正常时目录确已消失。 |
| AC-1/3/4，F6 行情写入精度 | 冻结 now 为 2025-06-04T00:14:55.123456789Z 和 00:14:55.999999900Z，签名 POST 合法已收盘 5m 行情，检查存储边界的 as_of。用 Java CryptoIngestService 的 setTimestamp 语义与项目 pgJDBC 42.7.11 或等效数据库证据对照。 | 分别得到 00:14:55.123457Z 和 00:14:56Z。一次 ingest 只取一次时钟，收盘边界和通知使用原始精度。 |
| AC-3/4/5，实际入口与关联回归 | 在 runtime/python 下用项目 .venv/bin/python -m pytest -q tests/test_public_api_ingest.py tests/compat tests/test_pir11_suite_cleanup.py，执行相关新增测试。仓库根用项目虚拟环境运行批次的 iterations/009/evidence/run_ingest_suite.py；PIR_EVIDENCE_ROOT 指向第 12 轮证据目录；另跑 PIR10_FAIL_BEFORE_ROLE=1。 | 正常退出 0，受控失败按预定位置非零。两次退出后端口关闭、专属运行目录消失，Java 绑定回环，Python UTC 和 Asia/Shanghai 可观察。双端实时样本应因未收盘而拒绝，无新行、检查点推进或通知。保留 6 月 4 日三个历史纳秒样本、四组新 nonce 重发、独立 runner 单信号和事务回滚的已通过断言。 |

构造实时样本可从同一次读时计算已对齐的桶起点，保留具体的未收盘错误作为证据。批次尚有 70 个 HTTP 映射、React、历史密文与角色/迁移、其余事件、采集与重算、完整交易和计算、WS/SSE/MCP、接管回切。它们按原计划跟踪。

## 自验、报告及交接

B 在本轮对可修复失败持续修复并复验。在 PARTIAL 或已有源码修改的 BLOCKED 检查点，按下方骨架保存 iterations/012/implementation-report.md，列出相关未提交文件、归属、SHA-256（删除记 DELETED）、运行命令与实测，刷新 workspace.current_revision、workspace.current_dirty_files、本轮报告指针和 next_action。只在确有外部阻塞且无等效验证时记录 IMPLEMENTING / BLOCKED 与恢复条件。全部必达项有 PASS 证据后将报告记 COMPLETED，置 READY_FOR_REVIEW / IMPLEMENTING，交独立 A 评审。B 及其子代理的自验属于实施；history、迭代号、评审结论与后续派工由 A 维护。证据归入本轮，保留最少的脱敏内容，说明跳过或未运行的检查。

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
