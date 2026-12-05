package com.tradepulse.position.dto.response;

import java.util.List;

/** 仓位计划视图（设计 API §1）。 */
public final class PlanViews {

    private PlanViews() {
    }

    public record Plan(
            String publicId,
            String accountPublicId,
            String instrumentId,
            String stopMode,
            String stopTriggerMode,
            String status,
            String input,
            String computed,
            String verdict,
            String orderPublicId,
            String note,
            String expiresAt,
            Long approvedBy,
            String approvedAt,
            String executionNote,
            String createdAt,
            String updatedAt) {
    }

    public record PlanList(List<Plan> items, int page, int size) {
    }
}
