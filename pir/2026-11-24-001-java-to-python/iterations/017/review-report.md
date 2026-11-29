# 第 17 轮独立评审

**ROUND_ACCEPTED** · 2026-11-27。通用 Crypto 检查点现在会逐次检查顶层已知字段的类型。第 16 轮发现的两份请求在 Java 与 Python 均返回 400 和相同错误体。合法字段重复出现时仍按最终值查询。两项必达结果均通过，可以继续原方案。

| 指标 | 结果 | 依据 |
| --- | --- | --- |
| 本轮验收 | 100%（2/2） | 重复字段绑定通过。客户端、时间和只读回归通过。 |
| 批次发版验收 | 0%（0/7） | 七项发版标准仍有待办。HTTP 映射已注册 31/100 个，本轮修复一个已注册接口。 |
| 执行者评分 | 99/100 | 功能和回归均通过。实施报告摘要将修复前两次失败的探针也记为通过，结果表述扣 1 分。 |

## 本轮验收

| 第 17 轮派工项 | 结论 | 独立核验 |
| --- | --- | --- |
| AC-1/4 重复已知字段绑定 | PASS | 用第 16 轮原脚本向真实 Java 和 Python 提交相同的 6 份签名正文。此前先错后对的 venue、symbols 两例现在均返回 400、VALIDATION_ERROR、Invalid crypto marketdata JSON。合法后跟非法值亦返回相同 400。单例和合法重复的 3 个对照均返回 200 和 BTCUSDT。实施方扩展的 productType 和 symbols 元素等组合在两种时区均与 Java 相符。 |
| AC-1/3/4 客户端、时间和只读回归 | PASS | 隔离的 PG16 双库上，客户端空查、写入一根已收盘 5m 行情、再查询的流程通过；原始响应字段、顺序、时间和质量值符合预期。81 项双端基础检查全部通过，额外 6 组请求零差异。含一次写入的流程每端各发 1 条通知，单独查询发 0 条，查询前后品种和行情行数均为 (1,1)。两个端点在纽约回拨历史样本的延迟各自落在请求时钟界内。63 项定向测试全部通过，覆盖冻结时间的 600 秒、未来行情的零下限及既有输入回归。 |

独立双端脚本退出 0，清理后 4 个端口均无监听。重新运行时，末尾参数使用新的输出文件名。下方测试命令从仓库根执行。[双端观测](evidence/independent-review.json) · [独立定向结果](evidence/independent-pytest.txt)

```sh
b=pir/2026-11-24-001-java-to-python
runtime/python/.venv/bin/python -B "$b/iterations/016/evidence/reviewer-checkpoints.py" "$b/iterations/017/evidence/recheck.json"
(cd runtime/python && .venv/bin/python -B -m pytest -q -s tests/test_public_api_checkpoints.py tests/test_public_api_ingest.py tests/test_pir11_suite_cleanup.py tests/compat -p no:cacheprovider)
```

## 证据核对与非阻断勘误

逐条比对了实施方 87 组原始请求在两个端点的状态和业务响应。在 UTC 与 America/New_York 两种数据库会话时区，修复前**各有 9 组差异**，修复后及最终送审复跑**各为 0**。报告摘要所称修复前后四轮均通过与修复前记录不符。扩展的 X、K 样本属于实施方增加的验证。第 16 轮发现的行数采样问题也已更正，本轮探针的两次 SQL 查询分别位于整组请求的前后。[修复前 UTC](evidence/probe-before-utc.json) · [修复前纽约](evidence/probe-before-newyork.json) · [送审 UTC](evidence/probe-acceptance-utc.json) · [送审纽约](evidence/probe-acceptance-newyork.json) · [探针](evidence/probe-duplicates-r17.py#L283)

实施方的通用 /candles 完整回归成功；无 PG 全量为 430 通过、20 跳过、1 项既有 OKX 失败。本轮未运行可选 PG16 全量。真实 PG16 双端检查覆盖了本轮所有必达行为。[写入回归](evidence/candles-suite.txt) · [全量结果](evidence/pytest-full.txt)

## 范围与批次进度

任务批次为 `pir/2026-11-24-001-java-to-python/`，来源 PIR。A 从第 17 轮 READY_FOR_REVIEW 和 COMPLETED 报告接手，核对原方案、首轮提示词、来源评审、当前派工、实施报告及工作区。分支 `codex/java-to-python-migration`，干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb` 至 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba` 涉及 69 个文件。暂存区为空，23 个已跟踪文件存在累积的未暂存修改。检查本轮相关未跟踪文件的内容和归属，路由、测试、探针的 3 个送审摘要与另 7 个前轮固定文件摘要全部匹配。`.zcode/` 和 `runtime/python/tradepulse_runtime/quant/` 为其他工作。[方案](../../plan.md) · [首轮派工](../../implementation-prompt.md) · [来源评审](../016/review-report.md) · [本轮派工](repair-prompt.md) · [实施报告](implementation-report.md)

AC-1 的 69 个 HTTP 映射和完整 React 流程待交付。AC-4 的旧版采集协议、已有 /candles 的输入兼容待办和重算生命周期仍需验证。AC-2 历史身份与密文、AC-3 全部数据库事件与工作进程、AC-5 交易与计算、AC-6 实时协议与 Agent、AC-7 接管与回切均缺整项发版证据。

第 18 轮按原方案交付旧版 Binance Futures 检查点 GET，比较双端空库、写入与历史行情的查询结果，以及签名和只读行为。[第 18 轮计划内派工](../018/repair-prompt.md)
