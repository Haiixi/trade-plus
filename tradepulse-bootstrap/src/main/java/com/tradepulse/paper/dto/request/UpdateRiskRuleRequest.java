package com.tradepulse.paper.dto.request;

public record UpdateRiskRuleRequest(
        String maxOrderValue,
        String maxPositionValuePerInstrument,
        String maxTotalPositionValue,
        Integer maxOrdersPerMinute) {}
