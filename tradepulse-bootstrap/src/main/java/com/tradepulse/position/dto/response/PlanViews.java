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
            String updatedAt,
            /** V43：计划来源 MANUAL / SIGNAL。 */
            String origin,
            /** V43：生成时的执行上下文 PAPER / LIVE。 */
            String executionMode,
            /** V43：来源策略 id（融合信号为 NULL）。 */
            Long strategyId,
            /** V54：区域 public_id（无区域为 NULL）。 */
            String zonePublicId,
            /** V54：止损来源 ZONE / MANUAL / ATR。 */
            String stopSource,
            /** V56：生成计划时的权限状态快照（B32）。 */
            String permissionState,
            /** V56：生成计划时的权限仓位乘数快照（B32）。 */
            String permissionSizeMultiplier) {
    }

    public record PlanList(List<Plan> items, int page, int size) {
    }
}
