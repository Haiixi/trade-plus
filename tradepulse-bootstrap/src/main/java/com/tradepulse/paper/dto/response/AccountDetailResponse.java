package com.tradepulse.paper.dto.response;

import java.time.Instant;
import java.util.List;
import java.util.UUID;

/**
 * 旧账户详情响应。V50 起在末尾追加了账户管理新字段（含义与
 * {@link AccountSummaryResponse} 相同），旧字段顺序与含义不变。
 */
public record AccountDetailResponse(
        UUID publicId,
        String name,
        String mode,
        String assetClass,
        String currency,
        String cash,
        boolean testAccount,
        List<PositionResponse> positions,
        Instant createdAt,
        RiskRuleResponse risk,
        String category,
        String status,
        String venue,
        String balanceSource,
        String notes,
        Instant frozenAt,
        String frozenReason,
        String authStatus,
        Instant authVerifiedAt,
        String authError,
        Instant updatedAt,
        /** 账户每边手续费率（A02，十进制字符串）；NULL = 未设置，估算回退默认 0.0005。 */
        String feeRate,
        /** 是否展示方向与杠杆控件（需求 A12）：PAPER + CRYPTO 为 true，其余 false。 */
        boolean marginTrading) {}
