package com.tradepulse.indicator.dto.response;

import java.time.Instant;
import java.util.List;
import java.util.Map;

public record CustomIndicatorSeriesResponse(
        String instrumentId,
        String interval,
        Instant asOf,
        IndicatorRef indicator,
        List<Map<String, Object>> series,
        List<Point> points) {

    public record IndicatorRef(String publicId, String name, boolean overlay) {}

    /**
     * openTime 直接回显输入 bar 的 ISO 字符串（与 candles 端点同一格式），前端按其对齐时间轴；
     * values 全字符串、可稀疏（缺 key 即缺口）。
     */
    public record Point(String openTime, Map<String, String> values) {}
}
