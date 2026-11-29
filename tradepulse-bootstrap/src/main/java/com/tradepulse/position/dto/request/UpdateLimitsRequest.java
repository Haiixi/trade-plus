package com.tradepulse.position.dto.request;

import java.util.Map;

/** 更新限额覆盖（设计 API §5）。键见 {@code RiskLimits}，值为三档阈值与动作。 */
public record UpdateLimitsRequest(String scope, String ownerPublicId, Map<String, TierView> limits) {

    public record TierView(String low, String medium, String high, String action) {
    }
}
