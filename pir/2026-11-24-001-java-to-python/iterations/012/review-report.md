# 第 12 轮独立评审

**CHANGES_REQUESTED** · 2026-11-26。六项修复中四项通过。阻断项都在验收套件的异常收尾路径。真实入口的行情、通知和独立 runner 回归通过。

按 PIR 2.2.0 的口径，依据第 12 轮送审时的派工与独立验证记录补录如下。

- **整体批次进度 0%（0/7）**。原方案的七项发版标准均有剩余交付。HTTP 已注册 30/100 个映射，其余映射与 React、历史身份与密文、迁移与事件、采集与重算、交易与计算、实时协议和接管回切仍待完成。
- **第 12 轮进度 71.4%（5/7）**。通过 F1、F4、F5、F6 和真实入口回归。F2 迁移进程停止重试、F3 监听线程退出确认未通过。[本轮派工](repair-prompt.md)
- **本轮执行者评分 75/100**。从 100 分起评。F2 扣 10 分，进程已退出仍报清理失败并遗留目录。F3 扣 15 分，线程仍运行却返回成功并删除恢复目录。实施报告将两项都列为通过，对测试和报告的这一证据缺口已计入相应扣分。[独立复现结果](evidence/review-lifecycle.txt)

## 必修问题

1. **F2 · P1　迁移进程已退出，重试停止仍失败。** 首次终止和强制终止的等待均超时后，`Service.stop()` 关闭日志并返回 False。进入最终清理前令同一个进程退出，实测 `poll() == 0`、克隆次数为零。重试刷新已关闭的日志抛出 `ValueError: I/O operation on closed file`，清理把 `migrate-java` 列为未确认并留下工作区。现有测试直接让替身返回 False、True，跳过了真实的日志句柄。修复停止方法，使同一实例可重复调用，按实际进程退出状态判定可否回收。首次停止失败仍应中止本轮克隆并保留原错误。[停止实现](../009/evidence/run_ingest_suite.py#L349) · [复现输出](evidence/review-lifecycle.txt)
2. **F3 · P1　监听线程仍在运行，套件却返回成功并删除工作区。** `Thread.join(timeout=5)` 到期会正常返回。让已登记的真实线程在读操作中等待，实测 `main() == 0`、`is_alive() == True`、工作区已删除。显式抛错的监听器测试覆盖不到这条路径。等待结束后检查存活状态，对仍存活的监听器记录名称、保留恢复目录并返回非零，同时继续清理其余资源。[监听器停止](../009/evidence/run_ingest_suite.py#L325) · [复现输出](evidence/review-lifecycle.txt)

在仓库根用项目虚拟环境执行下列命令可观察修复前后的差异。进程场景走实际迁移控制流与 `Service.stop()`，替换外部进程和 PG 边界。线程场景保留真实的 Thread、join 和最终清理，结束后释放测试线程。脚本打印观测值，具体判定见上文。

```bash
runtime/python/.venv/bin/python -B pir/2026-11-24-001-java-to-python/iterations/012/evidence/review-lifecycle.py
```

## 本轮验收

| 项目 | 判定 | 独立证据 |
| --- | --- | --- |
| F1 停库确认 · AC-3/4 | PASS | 正常和故障分支覆盖启动非零、状态 4、状态 3、明确停止失败。额外在启动指令处抛出 KeyboardInterrupt，随后返回状态序列 (4)、(3)、(0,3)，分别观察到保留目录、确认已停后回收、先停一次再回收。 |
| F2 迁移进程 · AC-3/4 | FAIL | 首次未确认会阻止克隆并保留登记。实际停止方法在第二次调用时错误保留已退出进程的工作区。 |
| F3 监听器 · AC-3/4 | FAIL | 中途启动失败和显式停止异常均能继续清理其他资源。join 到期后仍存活的线程被漏报。 |
| F4 工作区归属与权限 · AC-3/4 | PASS | 实测工作区 0770 root:postgres，数据与 socket 目录 0700 postgres:postgres。以 postgres 身份成功写日志、绑定 Unix socket、读取 root 所有的 0644 角色脚本。部分取得失败测试通过。 |
| F5 删除结果 · AC-3/4 | PASS | 在专属临时路径注入 rmdir PermissionError，入口返回 1，诊断含路径和错误，目录保留。解除故障后，清理成功且目录消失。 |
| F6 写入时间 · AC-1/3/4 | PASS | 两次冻结签名写入的 as_of 分别为 00:14:55.123457Z、00:14:56Z，与 pgJDBC 42.7.11 对给定 Instant 的实际绑定值一致。单次时钟与原始精度收盘校验通过，双端历史通知保留九位小数。 |
| 真实入口与回归 · AC-3/4/5 | PASS | 正常退出 0，角色创建前的受控失败退出 1。两次均从各进程日志提取 6 个端口并在退出后另行连接，全部关闭，专属工作区均消失。Python 两种数据库会话时区为 UTC 和 Asia/Shanghai。未收盘样本两端均返回 400 和收盘校验消息，数据库零行，检查点未推进，无该品种通知。两个历史样本的四组新 nonce 重发均 changed=0，各端每种仅一条原始精度通知，未对齐样本被拒。正常流程中独立 runner 恰好一个信号，错签和重放返回 401，强制回滚无 K 线、事件和信号残留。 |

定向回归从 `runtime/python` 执行 `.venv/bin/python -B -m pytest -q tests/test_public_api_ingest.py tests/compat tests/test_pir11_suite_cleanup.py -p no:cacheprovider`，32 项通过。真实入口使用 JDK 25、一次性 PG16 克隆库和本地测试身份。另一次受控复跑中，按套件子进程 PID 采样，两项 Java HTTP 监听均绑定在回环地址。[监听实测](evidence/review-bind.txt)

原始临时进程日志仅用于提取端口、断言、工作区路径和通知计数。[正常入口](evidence/review-normal.txt) · [受控失败](evidence/review-controlled.txt) · [故障复现脚本](evidence/review-lifecycle.py)

## 范围、证据与剩余工作

- 任务 `2026-11-24-001-java-to-python`，来源 PIR。以第 12 轮 `READY_FOR_REVIEW / IMPLEMENTING` 和 COMPLETED 报告为评审输入。[批次方案](../../plan.md) · [首轮派工](../../implementation-prompt.md) · [来源评审](../011/review-report.md) · [本轮派工](repair-prompt.md) · [实施报告](implementation-report.md)
- 原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，分支 `codex/java-to-python-migration`，HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。基线到 HEAD 共 69 个文件，暂存区为空，未暂存跟踪文件 23 个，新增评审产物前未跟踪文件 223 个。这些数字含前序轮次。逐项核对本轮四个修复与测试文件，SHA-256 与送审报告一致。`.zcode/` 和 `runtime/python/tradepulse_runtime/quant/` 为其他工作。
- 本轮未独立重跑可选全量回归。实施方的 PG16 全量结果为 417 通过、2 跳过、1 项既有 OKX 失败，退出码 1。日志使用北京时间，约 17:54 完成，早于测试跳过条件的最后调整。最终版本的证据为本次独立运行的 32 项定向测试。[全量日志](evidence/pytest-full-pg16.txt)
- 全批次已注册 30/100 个 HTTP 映射。AC-1 的其余映射和 React、AC-2 历史身份与密文、AC-3 剩余迁移与通道、AC-4 其余采集和重算、AC-5 交易与计算、AC-6 实时协议、AC-7 接管回切仍按原方案验证。七项发版标准均有待办。

| 批次验收项 | 第 12 轮结束时的整项判定 | 仍需交付或核验 |
| --- | --- | --- |
| AC-1 HTTP 与前端 | FAIL | 70 个映射待迁移，React 全流程待验。 |
| AC-2 历史身份与密文 | UNVERIFIED | 历史身份、密文双向互通及权限场景的完整证据。 |
| AC-3 数据库与工作进程 | UNVERIFIED | 历史升级、角色边界与全部四个事件通道。 |
| AC-4 行情与重算 | UNVERIFIED | 两套采集协议、其余聚合边界与重算生命周期。 |
| AC-5 交易与计算 | UNVERIFIED | 回测、PAPER 订单成交与持仓、融合及指标计算全链。 |
| AC-6 实时协议与 Agent | UNVERIFIED | WS、SSE、两种 MCP 传输及工具授权。 |
| AC-7 接管与回切 | UNVERIFIED | 8080 独立接管及携带新旧数据的 Java 回切演练。 |

## 不阻断的证据脚本问题

实施方辅助脚本的 F4 正常分支在系统临时目录取得工作区后只检查权限，退出时仅回收证据目录。再次使用该辅助脚本时，可将工作区放入本次自有的临时父目录并在观察后回收。上表 F4 采用独立权限复验与真实套件进入、退出的结果。[辅助脚本](evidence/reproduce-f1-f6.py#L390)

## 下一轮

第 13 轮派工修复 F2 与 F3，以实际停止方法和线程等待行为验证，保留已通过的行情与清理回归。[第 13 轮修复派工](../013/repair-prompt.md)
