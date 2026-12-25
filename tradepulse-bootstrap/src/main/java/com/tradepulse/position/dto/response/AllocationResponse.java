package com.tradepulse.position.dto.response;

import java.util.List;

/** 分仓快照响应（设计 API §2）。 */
public record AllocationResponse(
        String accountPublicId,
        String equity,
        int leverage,
        String riskTier,
        Capacity capacity,
        List<LayerView> layers,
        String totalUsedNotional,
        String totalRemainingNotional,
        boolean locked,
        String lockReason) {

    public record Capacity(
            String uCapPct,
            String exposureCap,
            String absoluteCapNotional,
            String totalCapNotional) {
    }

    public record LayerView(
            String layer,
            String pct,
            String capNotional,
            String usedNotional,
            String remainingNotional) {
    }
}
