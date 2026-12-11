package com.tradepulse.permission.dto.response;

import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/** 权限状态可观测视图（B30）：前端面板 / 排障 API 共用。 */
public record PermissionStateView(
        String ownerKey,
        Long strategyId,
        UUID strategyPublicId,
        String strategyName,
        Long bookId,
        String instrumentId,
        String interval,
        String state,
        boolean allowLong,
        boolean allowShort,
        String sizeMultiplier,
        String reason,
        List<Map<String, Object>> checks,
        String previousState,
        int transitionCount,
        Instant changedAt,
        Instant updatedAt) {
}
