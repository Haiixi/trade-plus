# 自定义指标实现计划（Phase I）

设计：[2026-10-10-custom-indicators-design.md](../specs/2026-10-10-custom-indicators-design.md) · API：[2026-10-10-custom-indicators-api.md](../api/2026-10-10-custom-indicators-api.md)

## 顺序（每步后仓库可编译/可测）

1. **Flyway V28** `custom_indicators` 表。
2. **Python** `tradepulse_runtime/indicator_compute.py`：
   - `validate_source(source)`：ast → META 提取（literal_eval）→ 禁 import → compute 存在 → 合成 bars（warmup+30 随机游走）试跑（默认参数、超时 INDICATOR_EXEC_TIMEOUT 默认 5s）→ `{"status","error","meta"}`；
   - `compute_series(source, bars, params, limit)`：受限 exec（白名单 globals + math）→ 输出点校验（openTime 对齐输入 bars、values key ⊆ series keys、数值转 str）→ 截尾 limit；
   - `__main__` CLI（stdin/stdout JSON，mode=validate|compute）；
   - FastAPI `main.py` 挂 `/v1/indicators/validate`、`/v1/indicators/compute`。
3. **Java** 新包 `com.tradepulse.indicator`：
   - `domain/CustomIndicator`（JSONB params/series 用 `@JdbcTypeCode(SqlTypes.JSON)`）；
   - `service/IndicatorRuntimeClient`（HTTP → 子进程兜底，模式照抄 `DialectTranspileClient`）；
   - `service/CustomIndicatorService`（create/list/get/update/delete/validate/series）；
   - `api/CustomIndicatorController`（见 API 文档）。
4. **前端**：
   - `features/indicators/`：types/api/`IndicatorsPage`（列表 + CodeMirror 编辑器 + 试跑按钮）；
   - 路由 `/indicators` + AppShell「研究」组导航；
   - markets：选择器追加「我的指标」、参数面板（localStorage 记忆）、CandleChart 通用渲染通道（主图叠 line、副图 line/histogram）。
5. **验证**：`mvn -pl tradepulse-bootstrap test`（新增 `CustomIndicatorApiTest`）；`pytest runtime/python/tests/test_indicator_compute.py`；`npm run build`。
6. **部署**：重建 jar → `systemctl restart tradepulse-bootstrap tradepulse-python tradepulse-web` → E2E：curl 建指标 → series 冒烟 → 浏览器验收。
7. **文档**：README 增「自定义指标」节；路线图 Backlog 勾选 Phase I。

## 明确不做（本刀）

版本化、分享、Agent 工具、策略 ctx 引用、缓存落库、band/mark、多副图、方言转译。
