package com.tradepulse.chart.dto.request;

/**
 * 历史翻页请求（{@code POST /api/v1/chart-studies/sessions/{id}/history}）。
 *
 * <p>首次请求用 {@code snapshotToken + beforeExclusive + limit}；后续请求用同一 token 与上一次
 * 返回的 {@code cursor}。{@code cursor} 与 {@code beforeExclusive} 互斥（同时给出 → 400）。
 */
public record ChartHistoryRequest(
        Integer schemaVersion,
        String snapshotToken,
        String beforeExclusive,
        String cursor,
        Integer limit) {}
