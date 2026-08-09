# TradePulse：策略源码版本更新 + 选股搜标的 设计

**Status:** Approved（对话确认 2026-08-09）  
**Date:** 2026-08-09  
**Related:** [p2-strategy-signals-design](2026-08-05-p2-strategy-signals-design.md)、[web-strategy-workspace-design](2026-08-08-web-strategy-workspace-design.md)、[p1-marketdata-watchlist-design](2026-08-02-p1-marketdata-watchlist-design.md)  
**API：** [2026-08-09-strategy-source-update-api](../api/2026-08-09-strategy-source-update-api.md)  
**对话锁定：** 保存 = 追加 `strategy_versions`；body 仅 `sourceText`；选股 = 搜标的填新建表单；接口 `POST .../versions`。

---

## 1. Goals

- 用户可对**自己的**策略追加源码版本（不覆盖旧行），runner / 回测继续读**最新** `version_no`。
- 策略工作区代码 Tab：**可编辑 + 保存**（保留「以此新建」）。
- 选股 Tab：用已有 P1 `GET /api/v1/marketdata/instruments` 搜索，点选后预填**新建策略**表单的 `instrumentId` / `assetClass`（不改已有策略绑定）。

## 2. Non-goals

- 改 `name` / `instrumentId` / `interval` / `dialect`
- 版本列表 UI、回滚到指定旧版本
- PINE_LIKE 真转译；改已有策略绑定标的
- 新 Flyway（无表结构变更）

---

## 3. Architecture

```text
代码 Tab「保存」
  → POST /api/v1/strategies/{publicId}/versions { sourceText }
  → Java：校验归属 → 语法校验（同 create）→ INSERT strategy_versions
         → 更新 strategies.status / lastError / updated_at
         → NOTIFY（同 pause/resume）
  → 返回 StrategyDetail（含最新版 sourceText）

选股 Tab
  → GET /api/v1/marketdata/instruments?assetClass=&q=
  → 点选 → 打开新建表单并写入 instrumentId + assetClass
```

无新 Python worker；无 schema 迁移。

---

## 4. 版本追加语义

| 项 | 规则 |
| --- | --- |
| 归属 | 仅本人；他人 **403**；不存在 **404** |
| Body | 仅 `sourceText`（必填、非空） |
| `dialect` | 拷贝自当前最新版本 |
| `version_no` | `max(version_no)+1` |
| PYTHON 语法 OK | 新版 `transpileStatus=OK`；`lastError=null`；若原 `ERROR` → `ACTIVE`；若原 `PAUSED` → **保持 PAUSED**；若原 `ACTIVE` → 仍 `ACTIVE`；`errorCount` 在 ERROR→ACTIVE 时清零 |
| PYTHON 语法失败 | 新版 `FAILED` + `transpileError`；策略 → `ERROR`，`lastError` 填原因（含原 PAUSED） |
| 非 PYTHON | 同 create：新版 FAILED，策略 ERROR，`not implemented` |
| 通知 | 发布策略状态变更（与现有 publisher 一致），便于 runner 热加载 |

回测门禁不变：策略 `ACTIVE` 且最新版 `transpileStatus=OK`。

---

## 5. Frontend

### 5.1 代码 Tab

- `StrategyEditor` 可编辑（本地 draft）；「保存」调 versions API。
- 成功后用返回详情刷新 `detail` / 列表摘要；失败展示 API 错误。
- 保留「以此新建」。

### 5.2 选股 Tab

- `assetClass` 选择 + `q` 输入；分页或「加载更多」可选（首刀 size=50 够用）。
- 结果列表展示 `instrumentId` / `symbol` / `name`；点击 → `startCreate` 预填 `instrumentId`、`assetClass`，并切到新建视图（或等价 UX）。
- **不**调用策略 update；**不**改当前已选策略的绑定。

---

## 6. Testing / 验收

- [x] `POST .../versions`：ACTIVE 保存 OK → versionNo+1、仍 ACTIVE（`StrategyApiTest#addVersion_pythonOk_incrementsVersionAndStaysActive`）
- [x] 语法错误 → ERROR + 新版 FAILED；再保存合法源码 → ACTIVE（`#addVersion_syntaxError_setsError`、`#addVersion_afterError_recoversToActive`）
- [x] PAUSED 保存合法源码 → 仍 PAUSED、transpile OK（`#addVersion_whilePaused_staysPaused`）
- [ ] 他人策略 → 403（`requireAccessibleStrategy` 同 GET；**无** dedicated versions MockMvc 用例）
- [x] 代码 Tab 可保存；选股搜到标的并预填新建（Task 2–3 实现；无前端单测）
- [x] `npm run build`；无新 smoke 硬性要求（`smoke_p2_signal` 未扩 versions）

---

## 7. Open decisions（已锁定）

| 项 | 决定 |
| --- | --- |
| 持久化 | 追加 version 行 |
| API | `POST /api/v1/strategies/{publicId}/versions` |
| Body | 仅 `sourceText` |
| 选股 | 搜标的 → 新建预填；不改绑定 |
| 迁移 | 无 |
