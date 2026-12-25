package com.tradepulse.zone.dto.request;

import java.util.List;
import java.util.Map;

/** 内部区域快照落库请求（Python SMC 计算 → Java 持久化）。 */
public record ZoneIngestRequest(
        String instrumentId,
        String interval,
        String source,
        List<Item> zones) {

    public record Item(
            String publicId,
            String zoneType,
            String direction,
            String top,
            String bottom,
            String anchorTime,
            String confirmedAt,
            String status,
            String source,
            String strength,
            Map<String, Object> meta,
            Integer anchorIndex,
            Integer confirmIndex,
            String expiresAt,
            String invalidatedAt) {
    }
}
