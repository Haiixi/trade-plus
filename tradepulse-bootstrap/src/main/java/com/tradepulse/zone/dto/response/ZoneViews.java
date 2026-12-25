package com.tradepulse.zone.dto.response;

import java.util.List;
import java.util.Map;

/** 区域查询视图（B10/B38）。 */
public final class ZoneViews {

    private ZoneViews() {
    }

    public record Zone(
            String publicId,
            String instrumentId,
            String interval,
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
            String invalidatedAt,
            String createdAt,
            String updatedAt) {
    }

    public record ZoneList(List<Zone> items, int page, int size, long total) {
    }
}
