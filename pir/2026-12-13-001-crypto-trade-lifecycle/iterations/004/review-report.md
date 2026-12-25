# 第 4 轮独立评审 · 数字货币交易全链路

## 结论
CHANGES_REQUESTED

- **整体批次进度 28.6%（2/7）**。AC-1、AC-3 回归通过。AC-2 仍有写失败漏发，AC-4 运行控制及 AC-5 至 AC-7 实盘交付待验。
- **第 4 轮进度 50%（1/2）**。R4-2 通过。R4-1 中缺通知的补扫已恢复，首次重建与迟到事件写失败尚未闭环。
- **执行者评分 83/100**。从 100 分扣 F-05 同因漏发 15 分，送审表的脚本摘要误录扣 2 分。两种漏发只扣一次。P0 整项为 2/4。

## 必修问题

### F-05 · 缺陷严重性 P1 · 首次或迟到的正式事件写入失败后失去重试机会

R4-1 → AC-2。第 4 轮明确要求覆盖首次重建和增量失败。原测试在首次失败后立即补扫，实测能恢复。把通知先到与首次失败放在一起，可复现同一进程内已经接收的信号丢失。迟到事件有同一问题。[首次重建测试](../../../../runtime/python/tests/test_strategy_runner_sweep.py#L388) · [独立复现脚本](evidence/review-first-write.py)

仓库根执行 `runtime/python/.venv/bin/python -B pir/2026-12-13-001-crypto-trade-lifecycle/iterations/004/evidence/review-first-write.py`，送审版退出 1。沿用 B 的 Harness、三期 SMA 和五根 5m 收盘价 13、13、13、9、14，运行真实 RunnerApp、引擎与执行器。数据库替身按唯一键去重，第 4 根首次插入提交前仅抛错一次。以下各组最终均补扫两次，预期各有一条第 4 根 SELL。

| 输入次序 | 第 4 根失败后的游标与记账 | 第 4 根执行次数 | 最终结果 |
|---|---|---|---|
| 通知 1–3、4 失败、5 到达 | 3，失败 1 次 | 2 | PASS |
| 首次通知 4 失败，先补扫，再通知 5 | 空，无记录 | 2 | PASS |
| 首次通知 4 失败，5 先到 | 空，无记录 | 1 | FAIL，零行 |
| 先通知 5，迟到的 4 失败，再通知 5 | 5，无记录 | 1 | FAIL，零行 |

`_process` 仅在已有游标且事件时间大于游标时登记异常。空游标时，下一条成功通知可以直接确立更晚的游标。迟到事件则已经位于查询下界之前。两者后续均仅查第 5 根之后，连第二次写入都未发起。失败发生在第一次尝试，未触及重试上限。[异常分支](../../../../runtime/python/tradepulse_runtime/strategy_runner/app.py#L146) · [通知前补走](../../../../runtime/python/tradepulse_runtime/strategy_runner/app.py#L247) · [周期补扫](../../../../runtime/python/tradepulse_runtime/strategy_runner/app.py#L365)

关闭时须让已收到且确实写失败的正式事件可被再次选取，成功后清除待处理记录。四组结果均恰一条 SELL，重复、双策略及第 6 根决策正确。保持预热只用于构造策略状态。进程重启后如何恢复停机期间从未收到的通知留给 AC-4。

## 已核验输入与版本

2026-12-14，批次 `pir/2026-12-13-001-crypto-trade-lifecycle`，PIR 自行规划。核对[初始计划](../../plan.md)、[首轮提示词](../../implementation-prompt.md)、[来源评审](../003/review-report.md)、[活动派工](repair-prompt.md)、[实施报告](implementation-report.md)和证据。PIR 3.0 校验器返回 legacy，按 2.3.0 原协议人工核对。

- 分支 `features/261213-trend-smc-full-chain`，基线和 HEAD 均为 `be198625602b82572dfd27949afd4f08a233f338`。基线至 HEAD、暂存区均为空。11 份未暂存和 6 份未跟踪业务文件中，外部 chart_compute.py 单列。三个既有截图目录排除。其余 16 份与批次清单一致。对比第 3 轮只续改 app.py、paper_lifecycle_env.sh，新增 test_strategy_runner_sweep.py。
- 送审表字节摘要直接匹配 15/16。第 4 轮报告第 37 行的 paper_lifecycle_check.py 摘要开头误写为 128ba15d9522。实测 `128ba15d9542f656335982277b6c2a3fe0cb53d54f19e4d6affebbc25202e0bc`，与第 3 轮已验版本完全一致，符合本轮沿用说明。后续据此核对。B 的 24 份证据 SHA-256 前 16 位均匹配。原报告 SHA-256 为 `fd3701804cf2e36badc99913a3ee3895490a72d5fd297f088c617eeeaaaa91b5`。
- A 在 runtime/python 执行 `env -u PG_DSN .venv/bin/python -B -m pytest -q -p no:cacheprovider tests/test_strategy_runner*.py`，60 通过、2 跳过。复跑[首轮](../../evidence/review-r1-ordering.py)、[第 2 轮](../002/evidence/review-ordering.py)和[第 3 轮补扫](../003/evidence/review-sweep.py)，全部通过。B 的[全量日志](evidence/r4-1-python-full.txt)记录 791 通过、20 跳过。
- A 复跑[旧容器反例](../003/evidence/review-container.sh)，短 ID 在格式检查处安全退出。再运行[本轮完整 ID 替身](evidence/r4-2-stub-test.sh)，107/107 通过。核对创建取 docker run 返回 ID，删除按记录 ID 核对身份和名称，实际 rm 目标为该 ID。覆盖同名替换、消失、复用、PID 和重复清理。B 的[真实 Docker 正向探针](evidence/r4-2-real-docker-probe.txt)记录 25/25。旧用例要求按名删除的断言已由完整 ID 用例替代。
- 只读核对隔离 PG，任务 33–38 各有 13:05 和 13:15 UTC 两条 SELL，均已停用、零订单，与[真实 PG 复验](evidence/r4-1-real-pg.txt)一致。角色 signals 表级 SELECT=false、INSERT=true，仅四个冲突键列可读。此前失败尝试的 PAPER 任务 5、6 仍开启，零信号、零计划。
- [端到端记录](evidence/r4-1-real-chain/paper_lifecycle_20261214T130629Z.json) 144/144，复投前后 19 字段相同。隔离库按任务 32、订阅 32、策略 20 和桶 29 联查，指标 ACTIVE 且同属主，策略引用匹配。13:15 UTC 复位 90 < 103.6667，13:20 上穿 112 > 104.3333，信号 113 → 计划 3 → 唯一 FILLED。数量 1.2755102、价格 112、费用 0，保证金 71.4285712 加现金 9928.5714288 等于 10000。最终信号、计划、订单、成交、持仓、影子分别为 3、1、1、1、1、0。

## 验收与进度

| 范围 | 结果 | 证据与剩余条件 |
|---|---|---|
| R4-1 / AC-2 | FAIL | F-02 缺通知、乱序和原有交错反例通过，F-05 同进程写失败仍有两条遗漏路径 |
| R4-2 / 隔离约束 | PASS | F-06 关闭，核对完整 ID 和实际删除目标 |
| AC-1 | PASS | 同属主、启用和订阅配置回归通过 |
| AC-2 | FAIL | SMA、截止窗口及最小权限通过，待恢复已接收的失败事件 |
| AC-3 | PASS | 任务 32 唯一成交、账务及复投一致 |
| AC-4 | UNVERIFIED | 待验人工确认、拒绝、停用恢复、重启诊断与多桶隔离 |
| AC-5 | UNVERIFIED | 待验实盘准入与影子兼容 |
| AC-6 | UNVERIFIED | 待验实盘回报和对账 |
| AC-7 | UNVERIFIED | 待验所选交易所测试环境成交 |

第 3 轮 2/5 → 第 4 轮 1/2。三个原问题关闭 2/3。步骤 2 的通知缺口已通过，整项新增 0/1。步骤 3 隔离约束首次通过，成交回归成功。P0 2/4，批次 2/7 → 2/7。本轮计划内新交付 0 项。累计计划交付 1 轮、返修 3 轮。本轮 B 记录可区分返工 19.5 分钟，累计实际耗时未知。完整核心链路仍待 AC-2。

## 核验限制及下一步

A 使用真实应用入口和数据库替身注入写失败，复核 B 的签名 HTTP 时间线、真实 PG 日志、Docker 探针与当前隔离库。未重启进程或重建栈。重试上限为新增行为，持续失败达上限后可能丢信号，后续故障诊断须覆盖放弃原因。

第 5 轮集中处理 F-05。连续返修已经排除一般前驱缺失、立即重试被缓存过滤、已建立游标的前向缺口及同名容器替换。先比较同一次失败在空游标、游标前后能否被登记和再选取，再定位写入与缓存。AC-4 中断线恢复依赖同一补扫入口，先验证这项修复再扩展。其余 P0 完成后进入 P1。
