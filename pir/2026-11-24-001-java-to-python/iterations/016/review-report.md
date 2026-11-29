# 第 16 轮独立评审

**CHANGES_REQUESTED** · 2026-11-27。上轮的夏令时延迟和已知输入样本均通过真实双端复验。检查点请求中，同一字段先出现不可绑定的值、随后出现合法值时，两个实现仍返回不同状态。

| 指标 | 结果 | 计算依据 |
| --- | --- | --- |
| 批次发版验收 | 0%（0/7） | 按原方案七项完整发版标准计。HTTP 已注册 31/100 个映射。 |
| 第 16 轮验收 | 66.7%（2/3） | 时间与只读性、客户端与回归通过。输入与错误体仍有一项差异。 |
| 执行者评分 | 92/100 | 从 100 分起评。重复字段绑定导致错误的成功响应，扣 7 分。实施方探针用于证明查询前后行数的两次采样都在查询之后，证据质量扣 1 分。 |

## 必修问题

**P2 · 后一个同名字段掩盖了前一个值的绑定错误。** 签名请求发往 `POST /internal/v1/marketdata/crypto/checkpoints`。以下两份原始正文在真实 Java 端均为 HTTP 400、`VALIDATION_ERROR`、`Invalid crypto marketdata JSON`，Python 均为 HTTP 200，返回 BTCUSDT 检查点。

```json
{"venue":{},"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}
```

```json
{"symbols":"BTCUSDT","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}
```

Python 在解析时将对象折叠为字典，随后才对保留下来的值做 DTO 类型检查。Java 对每次出现的已知字段执行绑定。普通请求、两个可绑定值先后出现、合法值后跟非法值的对照均已匹配。修复应在折叠已知字段前核验每次出现的值，全部可绑定时沿用实测的最终值；业务校验仍在 DTO 绑定成功后执行。该差异直接影响本轮 AC-1/4 的 HTTP 状态和错误体。[解析位置](../../../../runtime/python/tradepulse_runtime/public_api/router_ingest.py#L97) · [Java 控制器](../../../../tradepulse-bootstrap/src/main/java/com/tradepulse/marketdata/ingest/CryptoIngestController.java#L41) · [双端原始观测](evidence/reviewer-checkpoints.json)

## 三项必达结果

| 本轮派工项 | 判定 | 复验证据 |
| --- | --- | --- |
| AC-1/3/4 时间与只读性 | PASS | 最新开盘时间 06:25Z、参考时间 06:40Z，纽约回拨样本和 UTC 样本均为 600 秒，未来行情为 0。PG16 双端的新一次实测均落在各自请求时钟界内，开盘时间同为 2026-11-01T06:25:00Z、窗口外缺 864 根。独立查询前后品种/行情均为 (1,1)，监听到 0 条通知。 |
| AC-1/4 输入与错误体 | FAIL | 上轮的结构化 venue/product、NBSP、数字 1e2 样本逐项匹配。100 个品种保持请求顺序。按原始数据复核，实施方 50 组矩阵在 UTC、纽约均通过。独立补充 6 组字段顺序与类型组合，其中上列 2 组失败。 |
| AC-1/3/4 客户端与回归 | PASS | 真实客户端在独立的 Java、Python 和各自的 PG16 库上完成空查、写入、再查，含一次写入的流程各发 1 条通知。原套件双端与跨端合计 81 项通过。本次重跑定向 pytest 为 59 项通过，契约计数 31 已注册、69 待办。实施方独立进程的 /candles 套件记录为 SUCCESS，清理后 6 个端口均无监听。 |

本次评审的双端复现命令在仓库根执行，末尾参数须为可新建的输出文件。第 16 轮版本执行后，原套件通过、4 个端口均已清理，复现脚本因两个响应不一致退出 1。定向测试的完整命令与摘要另行保存。[复现脚本](evidence/reviewer-checkpoints.py) · [双端结果](evidence/reviewer-checkpoints.json) · [定向测试](evidence/reviewer-pytest.txt) · [写入回归](evidence/run-20261126T201541Z-1ddc27/summary.txt)

```sh
d=pir/2026-11-24-001-java-to-python/iterations/016/evidence
runtime/python/.venv/bin/python -B "$d/reviewer-checkpoints.py" "$d/reviewer-rerun.json"
```

## 范围与证据限制

批次 `pir/2026-11-24-001-java-to-python/`，来源 PIR。A 从第 16 轮 READY_FOR_REVIEW 和 COMPLETED 报告接手，核对了原方案、首轮提示词、来源评审、活动派工及送审报告。[原方案](../../plan.md) · [首轮派工](../../implementation-prompt.md) · [第 15 轮评审](../015/review-report.md) · [第 16 轮派工](repair-prompt.md) · [实施报告](implementation-report.md)

分支 `codex/java-to-python-migration`。干净基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb` 至 HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba` 涉及 69 个文件。暂存区为空，23 个已跟踪文件有未暂存修改。复核了未跟踪的本轮路由、服务、测试、探针和报告，以及累积修改的归属。实施方列出的 5 个送审文件摘要、前轮固定的 5 个未修改文件摘要均匹配。`.zcode/` 及 `runtime/python/tradepulse_runtime/quant/` 属其他工作。

实施方矩阵探针在全部查询结束后连续读取两次行数。此次独立复验使用真正跨越请求的 SQL 采样，并独立监听 `candle_updated`，足以验收只读性。实施报告中 S6 的 200 是探针设计时的预期，本轮落盘派工未指定该样本的状态码。Java 和 Python 实际都按非法 Binance 品种返回 400。[矩阵探针](evidence/probe-checkpoints-r16.py#L284) · [实施方纽约矩阵](evidence/probe-inputs-acceptance-newyork.json)

可选 PG16 全量回归沿用实施方记录，444 通过、2 跳过、1 项历轮已知的 OKX 失败。普通 /candles 回归通过。实施方另列的 6 个异常输入差异在本轮修改前已有，保留为批次待办。[全量记录](evidence/pytest-full-pg16.txt) · [实施方 UTC 矩阵](evidence/probe-inputs-acceptance-utc.json)

## 批次进度与交接

AC-1（HTTP 与前端）仍有上述绑定差异、69 个映射及 React 全流程。AC-4（行情与重算）仍有两套采集协议的剩余兼容项及重算生命周期。AC-2 历史身份与密文、AC-3 全部数据库事件和工作进程、AC-5 交易与计算、AC-6 实时协议与 Agent、AC-7 接管与回切的整项证据仍待补全。

第 17 轮修复通用检查点重复字段的绑定顺序，复跑本轮双端复现及已通过的时间、客户端和只读回归。[第 17 轮修复派工](../017/repair-prompt.md)
