package com.tradepulse.paper.dto.response;

public record RiskRuleResponse(
        String maxOrderValue,
        String maxPositionValuePerInstrument,
        String maxTotalPositionValue,
        int maxOrdersPerMinute) {}
