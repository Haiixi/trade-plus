package com.tradepulse.position.dto.response;

import java.util.List;

/** 预检结果（设计 API §5）。 */
public record PrecheckResponse(
        boolean allowed,
        String orderToken,
        String riskTier,
        String equity,
        String notional,
        String margin,
        String marginUsagePct,
        String exposureMultiple,
        String riskPct,
        List<CheckView> checks,
        List<String> suggestions) {

    public record CheckView(String code, boolean pass, boolean blocking, String detail) {
    }
}
