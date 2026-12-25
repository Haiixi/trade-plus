package com.tradepulse.position.dto.response;

import java.util.List;
import java.util.Map;

/** 风控相关只读视图（设计 API §5）。 */
public final class RiskViews {

    private RiskViews() {
    }

    public record Level(
            String riskTier,
            String equity,
            String marginUsagePct,
            String exposureMultiple,
            String computedTier) {
    }

    public record Tier(String low, String medium, String high, String action) {
    }

    public record Limits(Map<String, Tier> limits) {
    }

    public record KillSwitch(
            boolean killed,
            String reason,
            String triggeredAt,
            String cooldownUntil) {
    }

    public record Snapshot(
            long id,
            String createdAt,
            String equity,
            String marginUsagePct,
            String exposureMultiple,
            String riskPct,
            String riskTier,
            String payload) {
    }

    public record SnapshotList(List<Snapshot> items, int page, int size, long total) {
    }
}
