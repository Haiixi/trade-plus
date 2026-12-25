package com.tradepulse.chart.dto.request;

import java.util.List;
import java.util.Map;
import java.util.UUID;

/**
 * 创建图表会话请求（schemaVersion=2）。mode 本轮仅 confirmed；
 * historyStart / asOf / params / rendererCapabilities 可选。
 */
public record CreateChartSessionRequest(
        Integer schemaVersion,
        String instrumentId,
        String interval,
        String mode,
        Integer limit,
        List<String> rendererCapabilities,
        String historyStart,
        String asOf,
        List<Study> studies) {

    public record Study(String instanceId, SourceRef sourceRef, Map<String, Object> params, String paneId) {}

    /**
     * sourceRef.kind：artifact（artifactId，私有图表产物）| indicator（publicId，自有
     * v1 自定义指标）| strategy（publicId+versionNo，本构建不可用）。
     */
    public record SourceRef(String kind, UUID artifactId, UUID publicId, Integer versionNo) {}
}
