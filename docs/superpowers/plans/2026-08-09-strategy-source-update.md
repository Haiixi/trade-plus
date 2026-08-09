# 策略源码版本更新 + 选股搜标的 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 交付 `POST /api/v1/strategies/{publicId}/versions`（仅 `sourceText`、追加版本）+ 策略工作区代码 Tab 保存 + 选股 Tab 搜标的预填新建。

**Architecture:** Java 薄门面复用 create 的 PYTHON 语法校验与 NOTIFY；无 Flyway。前端复用 `fetchInstruments`（P1）与现有 `StrategyEditor`。

**Tech Stack:** Spring Boot（`tradepulse-bootstrap`）、JUnit MockMvc、Vite React（`apps/web`）。

**相关文档：** [design](../specs/2026-08-09-strategy-source-update-design.md)、[api](../api/2026-08-09-strategy-source-update-api.md)

## Global Constraints

- Body **仅** `sourceText`；禁止客户端传 `userId` / `dialect` / `instrumentId` / `interval` / `name`
- `dialect` 拷贝自当前最新版本；`version_no = max+1`
- 语法失败仍 **201** + 策略/版本 ERROR/FAILED（与 create 一致）
- PAUSED + 合法保存 → 保持 PAUSED；ERROR + 合法保存 → ACTIVE（`errorCount=0`）
- 选股不改已有策略绑定；无新迁移
- plans 步骤里的 `git commit`：**仅在用户明确要求时执行**（本仓库约定）

## 文件地图

| 路径 | 职责 |
| --- | --- |
| `.../dto/request/CreateStrategyVersionRequest.java` | `{ sourceText }` |
| `.../api/StrategyController.java` | `POST /{publicId}/versions` → 201 |
| `.../service/StrategyService.java` | `addVersion(...)` |
| `.../StrategyApiTest.java` | 版本追加单测 |
| `apps/web/.../strategies/api.ts` | `createStrategyVersion` |
| `apps/web/.../strategies/pages/StrategiesPage.tsx` | 代码保存 + 选股 Tab |
| `apps/web/.../strategies/components/ScreeningPanel.tsx` | 可选：选股 UI 拆出 |
| design/api Status | 已 Approved |

---

### Task 1: Java `POST .../versions` + 测试

**Files:**
- Create: `tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/dto/request/CreateStrategyVersionRequest.java`
- Modify: `tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/api/StrategyController.java`
- Modify: `tradepulse-bootstrap/src/main/java/com/tradepulse/strategy/service/StrategyService.java`
- Test: `tradepulse-bootstrap/src/test/java/com/tradepulse/strategy/StrategyApiTest.java`

**Interfaces:**
- Consumes: `PythonSyntaxValidator.validate`, `requireAccessibleStrategy`, `requireLatestVersion`, `StrategyNotifyPublisher.publish`, `StrategyVersion` 构造器
- Produces: `StrategyService.addVersion(AuthUserPrincipal, String publicId, CreateStrategyVersionRequest) → StrategyDetailResponse`；HTTP **201**

- [ ] **Step 1: 写失败测试（尚无路由）**

在 `StrategyApiTest` 追加（可复用文件内 `loginAccessToken` / 创建策略辅助；若无则内联 create）：

```java
@Test
void addVersion_pythonOk_incrementsVersionAndStaysActive() throws Exception {
    String token = loginAccessToken();
    String id = createPythonActive(token, "ver-ok");
    mockMvc.perform(
                    post("/api/v1/strategies/" + id + "/versions")
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                            .contentType(MediaType.APPLICATION_JSON)
                            .content(
                                    """
                                    {"sourceText":"def on_bar(ctx):\\n    return {'side': 'BUY'}\\n"}
                                    """))
            .andExpect(status().isCreated())
            .andExpect(jsonPath("$.status").value("ACTIVE"))
            .andExpect(jsonPath("$.latestVersion.versionNo").value(2))
            .andExpect(jsonPath("$.latestVersion.transpileStatus").value("OK"));
}

@Test
void addVersion_syntaxError_setsError() throws Exception {
    String token = loginAccessToken();
    String id = createPythonActive(token, "ver-bad");
    mockMvc.perform(
                    post("/api/v1/strategies/" + id + "/versions")
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                            .contentType(MediaType.APPLICATION_JSON)
                            .content("{\"sourceText\":\"def on_bar(ctx:\\n\"}"))
            .andExpect(status().isCreated())
            .andExpect(jsonPath("$.status").value("ERROR"))
            .andExpect(jsonPath("$.latestVersion.versionNo").value(2))
            .andExpect(jsonPath("$.latestVersion.transpileStatus").value("FAILED"));
}

@Test
void addVersion_whilePaused_staysPaused() throws Exception {
    String token = loginAccessToken();
    String id = createPythonActive(token, "ver-pause");
    mockMvc.perform(
                    post("/api/v1/strategies/" + id + "/pause")
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
            .andExpect(status().isOk());
    mockMvc.perform(
                    post("/api/v1/strategies/" + id + "/versions")
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                            .contentType(MediaType.APPLICATION_JSON)
                            .content(
                                    """
                                    {"sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                                    """))
            .andExpect(status().isCreated())
            .andExpect(jsonPath("$.status").value("PAUSED"))
            .andExpect(jsonPath("$.latestVersion.versionNo").value(2))
            .andExpect(jsonPath("$.latestVersion.transpileStatus").value("OK"));
}
```

若测试类尚无 `createPythonActive`，抽出与 `create_pythonValid` 相同的 POST 并返回 `publicId`。

- [ ] **Step 2: 跑测确认失败**

```bash
cd /Users/jiaweiguo/Documents/TradePulse/trade-pulse && mvn -q -pl tradepulse-bootstrap -Dtest=StrategyApiTest#addVersion_pythonOk_incrementsVersionAndStaysActive test
```

Expected: 失败（404 或无 handler）。

- [ ] **Step 3: DTO**

```java
package com.tradepulse.strategy.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record CreateStrategyVersionRequest(
        @NotBlank @Size(max = 262144) String sourceText) {}
```

- [ ] **Step 4: Controller**

```java
@PostMapping("/{publicId}/versions")
public ResponseEntity<StrategyDetailResponse> addVersion(
        @AuthenticationPrincipal AuthUserPrincipal principal,
        @PathVariable String publicId,
        @Valid @RequestBody CreateStrategyVersionRequest request) {
    return ResponseEntity.status(HttpStatus.CREATED)
            .body(strategyService.addVersion(principal, publicId, request));
}
```

- [ ] **Step 5: Service `addVersion`**

逻辑要点（对齐 design §4）：

```java
@Transactional
public StrategyDetailResponse addVersion(
        AuthUserPrincipal principal, String publicId, CreateStrategyVersionRequest request) {
    Strategy strategy = requireAccessibleStrategy(principal.getUserId(), publicId);
    StrategyVersion latest = requireLatestVersion(strategy.getId());
    String dialect = latest.getDialect();
    String source = request.sourceText(); // @NotBlank 已拦空白

    String transpileStatus;
    String transpileError;
    String nextStatus = strategy.getStatus();
    String lastError = strategy.getLastError();
    int errorCount = strategy.getErrorCount();

    if (DIALECT_PYTHON.equalsIgnoreCase(dialect)) {
        Optional<String> syntaxError = pythonSyntaxValidator.validate(source);
        if (syntaxError.isEmpty()) {
            transpileStatus = TRANSPILE_OK;
            transpileError = null;
            lastError = null;
            if (STATUS_ERROR.equals(strategy.getStatus())) {
                nextStatus = STATUS_ACTIVE;
                errorCount = 0;
            }
            // PAUSED / ACTIVE：保持 nextStatus
        } else {
            transpileStatus = TRANSPILE_FAILED;
            transpileError = syntaxError.get();
            nextStatus = STATUS_ERROR;
            lastError = syntaxError.get();
        }
    } else {
        transpileStatus = TRANSPILE_FAILED;
        transpileError = dialect + " not implemented";
        nextStatus = STATUS_ERROR;
        lastError = transpileError;
    }

    Instant now = Instant.now();
    StrategyVersion version =
            new StrategyVersion(
                    strategy,
                    latest.getVersionNo() + 1,
                    dialect,
                    source,
                    transpileStatus,
                    transpileError,
                    now);
    strategyVersionRepository.save(version);
    strategy.setStatus(nextStatus);
    strategy.setLastError(lastError);
    strategy.setErrorCount(errorCount);
    strategy.setUpdatedAt(now);
    strategyRepository.save(strategy);
    strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
    return StrategyDetailResponse.from(strategy, version);
}
```

- [ ] **Step 6: 跑通 StrategyApiTest 新增用例**

```bash
mvn -q -pl tradepulse-bootstrap -Dtest=StrategyApiTest test
```

Expected: BUILD SUCCESS。

---

### Task 2: Web 代码 Tab 保存

**Files:**
- Modify: `apps/web/src/features/strategies/api.ts`
- Modify: `apps/web/src/features/strategies/pages/StrategiesPage.tsx`
- Modify: `apps/web/src/features/strategies/components/StrategyEditor.tsx`（若需受控 `onChange`；已有则直接用）

**Interfaces:**
- Consumes: Task 1 HTTP 201 `StrategyDetail`
- Produces: `createStrategyVersion(publicId, sourceText): Promise<StrategyDetail>`

- [ ] **Step 1: API 客户端**

```ts
export async function createStrategyVersion(
  publicId: string,
  sourceText: string,
): Promise<StrategyDetail> {
  return apiFetch(`/api/v1/strategies/${encodeURIComponent(publicId)}/versions`, {
    method: 'POST',
    body: JSON.stringify({ sourceText }),
  });
}
```

- [ ] **Step 2: 代码 Tab 状态**

在 `StrategiesPage`（选中策略时）：

- `draftSource`：进入 code tab / 切换策略时用 `detail.latestVersion.sourceText` 初始化
- `StrategyEditor`：`readOnly={false}`，`value={draftSource}`，`onChange={setDraftSource}`
- 工具栏：「保存」→ `createStrategyVersion` → 更新 `detail` 与列表项；保留「以此新建」
- 去掉「已保存策略只读（P2 无 update API）」文案

保存中禁用按钮；`ApiError` 展示在面板内。

- [ ] **Step 3: 类型检查**

```bash
cd apps/web && npx tsc --noEmit
```

Expected: 无错误。

---

### Task 3: 选股 Tab（instruments 搜索 → 新建预填）

**Files:**
- Create（推荐）: `apps/web/src/features/strategies/components/ScreeningPanel.tsx`
- Modify: `apps/web/src/features/strategies/pages/StrategiesPage.tsx`

**Interfaces:**
- Consumes: `fetchInstruments` from `apps/web/src/features/markets/api.ts`；`AssetClass` / `Instrument` from markets types
- Produces: 回调 `onPick(instrument: Instrument)` → 父组件 `startCreate` 预填 `instrumentId` + `assetClass`，并进入新建视图

- [ ] **Step 1: `ScreeningPanel`**

```tsx
// 要点：
// - select assetClass: CN_STOCK | CRYPTO
// - input q + 搜索按钮（或 debounce 300ms）
// - fetchInstruments({ assetClass, q, page: 0, size: 50 })
// - 列表按钮：显示 symbol / name / instrumentId
// - onClick → onPick(item)
```

- [ ] **Step 2: 接入 StrategiesPage**

`tab === 'screening'` 时渲染 `ScreeningPanel`（不再 disabled 占位）。

```ts
function onPickInstrument(inst: Instrument) {
  startCreate(undefined); // 或扩展 startCreate 接受 partial form
  setForm((f) => ({
    ...f,
    instrumentId: inst.instrumentId,
    assetClass: inst.assetClass,
  }));
  setMode('create'); // 与现有新建模式字段名对齐
}
```

核对 `StrategiesPage` 现有 `startCreate` / mode 命名后对齐，勿引入第二套状态机。

- [ ] **Step 3: build**

```bash
cd apps/web && npm run build
```

Expected: success。

---

### Task 4: 文档收尾 + 可选 smoke 一步

**Files:**
- Modify: `docs/superpowers/specs/2026-08-09-strategy-source-update-design.md` 验收勾选
- Modify（可选）: `runtime/python/scripts/smoke_p2_signal.py` 或 README 一句 versions
- Modify（可选）: P2 api 表增加一行指向本增量文件（避免重复全文）

- [ ] **Step 1: design §6 验收项打勾**（本地手测或靠 Task 1 测试覆盖的项）
- [ ] **Step 2（可选）:** README / P2 api 交叉链接
- [ ] **Step 3:** 若用户要求再 `git commit`（followLive 未提交变更勿与本刀混提，除非用户要一次提交）

---

## Spec 覆盖自检

| Spec 要求 | Task |
| --- | --- |
| POST versions + 仅 sourceText | 1 |
| version_no+1、dialect 拷贝 | 1 |
| ERROR↔ACTIVE / PAUSED 保持 | 1 |
| 代码 Tab 保存 | 2 |
| 选股搜标的预填新建 | 3 |
| 无 Flyway | 全局 |
| 改 name/绑定 — 不做 | 无 task（刻意） |
