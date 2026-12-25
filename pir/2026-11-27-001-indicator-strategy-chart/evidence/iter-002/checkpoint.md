# 第 2 轮阻塞检查点（E1–E5 未开工）

> **2026-11-28 18:30 更正（代理 B，第 2 轮已执行完成）**：下文是 11:05 会话在 implementer 额度受阻时保存的检查点，保留作历史，其中「未开工」「阻塞」「恢复」等描述均已过时。现状以 `iterations/002/implementation-report.md` 与 `state.yaml` 为准（E1–E5 全部 PASS，状态 READY_FOR_REVIEW）。
>
> 两处更正：
>
> 1. 下文「E3 独立手算期望」的 129 根表里，**upperBand 一列在第 123–126 根有误**（原写 100.71）。按原稿应为 100.9891、100.98019、100.972171、100.972171：第 123 根 `close[1]`=100.8 > 前值 100.71，选中原值；此后随 ATR 下移棘轮下行；第 126 根不满足任一条件，保持 100.972171。当前实现在该列本来就正确，其余各列无误。
> 2. 「阻塞原因」中的 implementer 绑定已不是 start plan：用户在 11:12 与 11:23 把 `implementer` 改为 `account:bigmodel-individual-coding-plan/GLM-5.3-Flash`，此后实施正常进行。

状态 `IMPLEMENTING / BLOCKED`，2026-11-28。接手核验与只读调查已完成，五项修复均未开始；用户选择等待 implementer 额度恢复。除 `state.yaml` 与本文件外，工作区与接手时逐字节一致。

## 阻塞原因

`implementer` 子智能体绑定 `account:bigmodel-start-plan/GLM-5.3-Flash`，该套餐额度耗尽。两次启动（含一次恢复重试）均以 `exceed quota limit` 失败，且未改动任何文件。`general-purpose` 子智能体（走 coding-plan）探测可运行，但用户选择暂停。恢复后仍按原规则委派 `implementer`。

## 接手核验（已通过）

- HEAD `85dbcab0a9df1445bcd8bf5ffa6c318de4e3d568`，分支 `features/261127_indicator-strategy-optimization`；`ae7ce49`、`7e36ee3` 均为 HEAD 祖先；`7e36ee3..HEAD` 只新增批次 6 个文件；暂存区为空。
- 非批次未提交文件 56 个（8 改 + 48 增），与 `evidence/final/workspace-files.sha256` 逐项一致；该清单 107 项中唯一差异为 `state.yaml`（A 派工时的阶段变更，符合预期）。

## E1 现状（只读扫描，仅计数）

- 三份文件各含 11 次登录令牌，全部位于 `$.wsConnections[2..12].url`（`access_token` 查询参数）；另各有 2 条 Vite HMR 连接 `$.wsConnections[0..1].url`（`?token=`）。合计 33 次登录令牌出现。
- 清理前 SHA-256 / 字节：`final-run/evidence.json` = `c54bc0a352b09b30ddb10ddb4b2d49123529ad8607697e46db4234b35e863134` / 129358；`out-final-1.evidence.json` = `c76e18a478b0813f44b41163af72a3e3092182d7c0f4f70e5ab03926ddeda628` / 120627；`out-final-2.evidence.json` = `39903a4cddb97703ed34ef4170e5319f7d873980bcefc4642a5dfb7741e91392` / 121079。
- 驱动采集点：`apps/web/tests/browser/chart-studies.e2e.mjs` 的 `Network.webSocketCreated`（约 757–759 行）原样记录 `p.url`；断言只用 `wsConnections.length`。批次目录内其余文件无令牌形态字符串。
- **仓库外残留**：系统临时目录下首轮 `--out` 副本仍含令牌（每份 11 行，`tp-r2-e2e/run-1` 为 7 行）：`tp-e2e-accept`、`tp-e2e-final-1..3`、`tp-e2e-probe`、`tp-e2e-stab-1..5`、`tp-r2-e2e/run-1`，共 11 份 `evidence.json`。位于任务根目录之外，未处置，待用户决定是否删除。

## E3 独立手算期望（B 对照 Pine 原稿逐根推导，供实施与 A 复核）

原稿第 60–61 行用的是前根 `newHigh` / `newLow`；第 22–23 行两个条件可单独为真并选中 na。

**预热例**：默认参数，10 根相同 (100,101,99,100,100)。TR 恒为 2，第 9 根 ATR=2。上轨 `[0, na×8, 112]`（第 0 根 `nz(na)=0`；第 1–8 根 `close[1] > 0` 为真而选中原值 na；第 9 根 112）；下轨 `[0×9, 88]`；direction 第 0–9 根恒为 1。即 `bear=[0, na×8, 112]`、`bull=na×10`、`hl2=100×10`。

**129 根反例**：2026-01-01 00:00 UTC 起每 5 分钟一根，factor=0.5，其余默认。第 0–119 根 (100,100.3,99.7,100,100)，之后 9 根见派工。

| 根 | UTC | ATR | lowerBand | upperBand | direction | 说明 |
|---|---|---|---|---|---|---|
| 0–8 | — | na | 0 | 0（第 0 根）/ na（第 1–8 根） | 1 | 预热 |
| 9–119 | 00:45–09:55 | 0.6 | 99.7 | 100.3 | 1 | |
| 120 | 10:00 | 0.7 | 99.7 | 99.65 | −1 | 上轨随 hl2 下移，收盘 100 > 99.65 翻多（`buy`，无形态） |
| 121 | 10:05 | 0.72 | 99.99 | 100.71 | −1 | |
| 122 | 10:10 | 0.698 | 100.301 | 100.71 | −1 | |
| 123 | 10:15 | 0.6782 | 100.3109 | 100.71 | −1 | |
| 124 | 10:20 | 0.66038 | 100.31981 | 100.71 | −1 | |
| 125 | 10:25 | 0.644342 | 100.327829 | 100.71 | −1 | `low_appear`：low[5]=98.5 为 15 根最低且低于近 5 根最低 99.9 → **reversalUp、openLong**，`long_price=100.7`，`long_stop_profit=102.8263286` |
| 126 | 10:30 | 0.6999078 | 100.8500461 | 100.71 | −1 | `newHigh` 真，change=+1.0 → `newHighEnd` 假 |
| 127 | 10:35 | 0.75991702 | 101.87004149 | 102.62995851 | −1 | `newHigh` 真，change=+1.1 → `newHighEnd` 假 |
| 128 | 10:40 | 0.778925318 | 101.985537341 | 102.764462659 | −1 | `newHigh` 假而 `newHigh[1]` 真、change=−0.45<0、len 0.95 > maLen 0.651 → `newHighEnd` 真；maVol=101.6667、degree=−0.4377% → `signal=−1`；`long_profit`=1.6385% > 1.2 → `long_stop_three` → **closeLong，long_count=0**。`long_stop_two` 假（102.35 < 102.8263） |

当前实现第 285–288 行取前根 `newHighEnd/newLowEnd`，第 127 根 `newHighEnd` 为假，故 128 根不触发，漏发 closeLong、仓位仍为 1。浮点容差建议 1e-9。

需连带修正：`test_chart_supertrend_reference.py` 第 148–161 行等跟随旧实现的断言；`evidence/r1/reference_run.csv`、`reference_summary.json` 为旧输出，建议修正版写到 `evidence/iter-002/e3/` 并让驱动的 `REFERENCE_CSV` 指向它，保留旧文件供对照。

## 其余各项的调查结论（修复方向，供恢复时直接派工）

- **E2**：`IndicatorRuntimeClient.compute()` 先走 HTTP，未配置通用 Runtime 时落本地 `ProcessBuilder("python3","-m","tradepulse_runtime.indicator_compute")`，只设 PYTHONPATH、继承全部环境；调用点为 `ChartStudyService.materialiseV1Study`（约 967 行）与 `ChartIncrementService.foldV1Study`（约 511 行）。图表 worker 的白名单在 `ChartPythonClient.ENV_ALLOWLIST_UPPER`。`indicator` 包不能反向依赖 `chart` 包，白名单需放在被两侧共用且不引入该依赖的位置。v1 数值契约与指标管理入口保持不变。
- **E4**：`chartStudyRender.toLineData` 把 na 映射为空白点，`CandleChart.tsx`（约 1065 行）每条序列只建一个 LineSeries，库会把空白两侧的有效点连起来。驱动的 S4 循环在首次估计已落入 80..120 时直接 `break`，故 3 份记录 `wheelTicks` 均为 0。
- **E5**：`ChartIncrementService.fold` 先发滑出删除，再把整批新 bar 全部 `candle.upsert`；`foldArtifactStudy` 更新服务端 study 状态但补丁不携带，`chartStudyState.applyPatch` 也没有状态 op。

计划派工顺序：E1 → E3 → E2 → E5 → E4（E4 的真实浏览器复验须在其余修复落位后最后跑）。一名写者，串行。

## 恢复

1. `state.yaml` 改回 `IMPLEMENTING / IMPLEMENTING`，清空 `blocker`。
2. 重新核验 HEAD 与首轮 56 文件摘要未变。
3. 按上面的顺序从 E1 开始委派。
