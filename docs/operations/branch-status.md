# 分支状态与冻结说明（2026-12-25）

除 `master` 外的历史远端分支均已冻结、不再使用。请勿向这些分支合并或提交新代码；仅 `master` 作为唯一活跃主线继续演进。

## 已合并/内容已包含在 master

`origin/features/261214-market-replay` 已于 2026-12-25 全量合并到 `master`（26 个提交，含回放、策略详情、交易页整改与 `TREND_SMC_V2` 等），不再单独维护，可归档或删除。

以下远端分支均已合并或内容已被 `master` 包含，统一冻结：

| 分支 | 状态 | 说明 |
| --- | --- | --- |
| `origin/features/261213-trend-smc-full-chain` | 已合并，冻结 | 已通过合并进入 `master`，不再维护 |
| `origin/fix/chart-zone-stop-20261212` | 已合并，冻结 | 内容已包含在 `master` |
| `origin/features/261211-track-b-platform-local` | 已合并，冻结 | 内容已包含在 `master` |
| `origin/features/261212-track-ab-merge-with-other-b` | 已合并，冻结 | 内容已包含在 `master` |
| `origin/features/261211-track-a-python-quant` | 已合并，冻结 | 内容已包含在 `master` |
| `origin/features/261211-track-b-platform` | 已合并，冻结 | 内容已包含在 `master` |
| `origin/features/261205-cleanup-and-autotrade` | 已合并，冻结 | 内容已包含在 `master` |
| `origin/backup/merged-smc-318ed0b` | 已合并，冻结 | 合并备份点，内容已包含在 `master` |
| `origin/dev` | 已合并，冻结 | 历史集成分支，内容已包含在 `master` |
| `origin/prod` | 已合并，冻结 | 历史生产基线，已被 `master` 包含 |
| `origin/test` | 已合并，冻结 | 历史测试基线，已被 `master` 包含 |
| `origin/features/261127_indicator-strategy-optimization` | 已合并，冻结 | 指标/策略优化历史分支，内容已包含在 `master` |
| `origin/features/261212-track-a-other-b-merge` | 已合并，冻结 | 部分提交补丁等价/内容已被 `master` 包含，统一冻结 |
| `origin/features/261212-track-ab-merge` | 已合并，冻结 | 部分提交补丁等价/内容已被 `master` 包含，统一冻结 |
| `origin/merge/track-ab-20261212` | 已合并，冻结 | 部分提交补丁等价/内容已被 `master` 包含，统一冻结 |
| `origin/features/261220-trend-smc-v2-copy` | 已包含，冻结 | `TREND_SMC_V2` 等改动由本次 `261214-market-replay` 合并带入 `master`，不再单独维护 |
| `origin/features/261214-market-replay` | 已全量合并，可归档/删除 | 2026-12-25 全量合并到 `master`，不再单独维护 |

## 未合并但同样冻结、不再使用

| 分支 | 状态 | 内容概况（防止误用） |
| --- | --- | --- |
| `origin/codex/java-to-python-migration` | 未合并，冻结 | 探索将 Java 公共 API 迁移到 Python 的试验分支（含 backtest/ingest/strategy/watchlist/custom-indicator 路由与 quant 包），未合入主线，不再使用 |
| `origin/wip/other-track-b-20261211` | 未合并，冻结 | Other Track B 在制品快照（反向平仓进行中），未完成且未合入主线，不要基于它开发或部署 |

## 本地已冻结分支

以下本地分支同步冻结，不再使用，可在确认无本地改动后删除：

- `codex/java-to-python-migration`
- `deploy/merged-track-b-20261211`
- `features/261127_indicator-strategy-optimization`
- `features/261205-cleanup-and-autotrade`
- `features/261211-track-b-platform`
- `features/261213-trend-smc-full-chain`
- `merge/track-ab-20261212`
- `wip/other-track-b-20261211`

## 后续约定

- 分支冻结后不再向这些分支合并或提交。
- 后续开发统一在 `features/` 新分支完成，经验证后合入 `master`。
