package com.tradepulse.execution.api;

import java.util.List;

import com.tradepulse.execution.AdmissionCheck;
import com.tradepulse.trade.dto.response.TradeTaskView;

/**
 * GET /api/v1/execution/eligibility 响应（R20，规格 §4.5）。
 * 影子交易返回 executionChannel=SHADOW、connection=null、checks=[]、allowed=false。
 */
public record ExecutionEligibilityResponse(
        String executionChannel,
        boolean realSubmitArmed,
        boolean allowed,
        TradeTaskView.ExecutionConnection connection,
        List<AdmissionCheck> checks,
        List<String> blockedCodes) {
}
