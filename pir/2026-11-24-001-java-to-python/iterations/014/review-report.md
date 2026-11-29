# 第 14 轮独立评审

**ROUND_ACCEPTED** · 2026-11-26。迁移进程最后一次等待超时时，清理逻辑现会检查进程实际状态。上轮必修问题已关闭。

- **整体批次进度 0%（0/7）**。按原方案中整项通过的发版标准计。已注册 30/100 个 HTTP 映射。其余映射和 React 流程、历史数据互通、数据库事件、行情重算、交易计算、实时协议和回切仍有待办。
- **第 14 轮进度 100%（2/2）**。最终退出判定、清理回归均通过。[本轮派工](repair-prompt.md)
- **本轮执行者评分 98/100**。实现与两项必达结果均经独立复验。端口核查脚本在没有运行记录时仍报告成功，证据工具质量扣 2 分。实际两份记录和 12 个端口已逐一核对。[证据复核](evidence/review-entry-evidence.txt)

## 本轮验收

| 必达项 | 结果 | 输入与独立观测 |
| --- | --- | --- |
| AC-3/4 最终退出判定 | PASS | 复跑第 13 轮的受控子进程样本。最终等待超时时已经退出的一组，poll 得到 0，日志关闭、工作区回收。仍在运行的一组，poll 返回 None，入口报告 migrate-java 并保留日志与目录。两组均保留原迁移失败，克隆次数为 0。新测试覆盖同一 Service 的重复调用。相同的两个测试在与第 13 轮摘要一致的旧实现副本上得到 1 失败、1 通过，送审版本得到 2 通过。[正反样本实测](evidence/review-final-poll.txt) |
| AC-3/4 清理回归 | PASS | 复跑第 12 轮原始样本。迁移进程提前退出时目录得到回收。监听线程仍存活时入口返回 1、另一个服务收到停止请求、目录保留。定向 pytest 共 38 项通过，退出 0。实施方还重跑了 PG16 正常及受控失败入口，分别退出 0 和 1。评审逐一比对两个运行各 6 个命名端口的来源日志及退出后关闭记录，并核对两个工作区均已消失。[清理样本](evidence/review-lifecycle.txt) · [定向测试](evidence/review-pytest.txt) · [PG16 运行记录核对](evidence/review-entry-evidence.txt) |

从仓库根使用项目虚拟环境执行 `iterations/013/evidence/reviewer-final-poll.py` 和 `iterations/012/evidence/review-lifecycle.py`（脚本路径相对批次目录）。从 `runtime/python` 执行 `.venv/bin/python -B -m pytest -q tests/test_pir11_suite_cleanup.py tests/test_public_api_ingest.py tests/compat -p no:cacheprovider`。本轮评审实际复跑了上述三个入口。真实 PG16 双端运行采用本轮实施方原始记录及核对结果，评审未另起 PG16 或重跑全量 pytest。[实施报告](implementation-report.md)

## 非阻断发现

**P2　端口核查脚本对缺失样本返回成功。** 在空的临时证据目录调用 main，实测返回 0 并打印全部端口已关闭。复用该脚本时应先确认正常与受控失败两种运行记录均存在，再核对每种运行的六个端口。这一缺口不影响本次两份齐全的原始记录与独立核对结论。[入口遍历](evidence/entry-runs-port-check.py#L39) · [空目录对照](evidence/review-entry-evidence.txt)

## 批次进度

| 批次标准 | 整项结果 | 剩余交付或证据 |
| --- | --- | --- |
| AC-1 HTTP 和前端 | FAIL | 70 个待迁移的映射和 React 全流程。 |
| AC-2 历史身份与密文 | UNVERIFIED | 双向互通和权限场景的完整证据。 |
| AC-3 数据库与工作进程 | UNVERIFIED | 历史库升级、角色边界和全部事件通道。 |
| AC-4 行情与重算 | UNVERIFIED | 两套完整采集协议、其余聚合边界和重算生命周期。 |
| AC-5 交易与计算 | UNVERIFIED | 回测、PAPER 成交持仓、融合及指标全链。 |
| AC-6 实时协议与 Agent | UNVERIFIED | WS、SSE、MCP 和工具授权。 |
| AC-7 接管与回切 | UNVERIFIED | 8080 接管与携带新旧数据回切 Java 的演练。 |

## 基线与归属

批次 `pir/2026-11-24-001-java-to-python/`，规划来源 PIR。送审状态为第 14 轮 READY_FOR_REVIEW / IMPLEMENTING，实施报告为 COMPLETED。已核对原方案、首轮派工、本轮派工、第 13 轮来源评审，以及两项本轮改动、两项受保护的行情文件和送审状态文件的摘要。[方案](../../plan.md) · [首轮派工](../../implementation-prompt.md) · [来源评审](../013/review-report.md)

原始干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，分支 `codex/java-to-python-migration`，当前 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。基线到 HEAD 变动 69 个文件，暂存区为空，未暂存跟踪文件 23 个。本次新增评审证据之前有 275 个未跟踪文件，含多轮累积工作。`.zcode/` 和 `runtime/python/tradepulse_runtime/quant/` 按既有归属记录。

## 后续交付

按原方案“行情到推送”继续实施通用 Crypto 检查点查询。第 15 轮验收现有采集客户端完成“查询空检查点 → 写入已收盘行情 → 再查检查点”，并与 Java 和隔离数据库的结果对照。[第 15 轮计划内交付](../015/repair-prompt.md)
