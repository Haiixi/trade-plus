package com.tradepulse.position.dto.response;

import java.math.BigDecimal;
import java.util.List;
import java.util.UUID;

/** 账户资金分配总览：现金 / 已分配 / 未分配 + 每个桶。 */
public record AccountAllocationsResponse(
        UUID accountPublicId,
        BigDecimal accountCash,
        BigDecimal totalAllocated,
        BigDecimal unallocated,
        BigDecimal totalRealizedPnl,
        BigDecimal totalUnrealizedPnl,
        BigDecimal totalFees,
        List<AllocationView> items) {
}
