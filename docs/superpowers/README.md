# Superpowers 文档规则（TradePulse）

本目录遵循官方 Superpowers 流程，并附加本仓库命名约定。详见 Cursor 规则：`.cursor/rules/superpowers-docs.mdc`。

## 布局

```text
docs/superpowers/
  specs/   YYYY-MM-DD-<slug>-design.md   # 阶段设计
  api/     YYYY-MM-DD-<slug>-api.md      # 阶段接口（与 design 同 slug）
  plans/   YYYY-MM-DD-<slug>.md          # 实现计划（中文优先）
```

示例：`p0-engineering-skeleton-design` ↔ `p0-engineering-skeleton-api` ↔ `p0-engineering-skeleton`。

同仓前端：`apps/web/`；仓库名目标为 `trade-pulse`。前端阶段 slug 示例：`web-shell`。

## 规则摘要

- 接口变更：先改 spec，再同步同 slug 的 api 文件。
- 禁止脱离阶段 slug 的全局 API 总表（如 `api-plan.md`）。
- 执行顺序：spec 审批 → api 对齐 → plan → 实现；阶段串行。
- 前后端同仓分包：Java / Python / `apps/web`；文档仍集中在本目录。
