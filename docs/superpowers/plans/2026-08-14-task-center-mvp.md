# 任务中心 MVP Implementation Plan

> **For agentic workers:** 本会话 inline 连续执行（用户授权不停问）。

**Goal:** `/tasks` 聚合回测 + 指标重算；补 recompute 列表与归属校验。

**相关：** [design](../specs/2026-08-14-task-center-mvp-design.md)、[api](../api/2026-08-14-task-center-mvp-api.md)

## Tasks

1. Java：`listRecomputeJobs` + `getJob` 归属；Controller GET 列表；`RecomputeApiTest` 覆盖
2. Web：`tasks` feature（api/types/page）+ App 路由 + AppShell 启用
3. 构建/测试；commit push
