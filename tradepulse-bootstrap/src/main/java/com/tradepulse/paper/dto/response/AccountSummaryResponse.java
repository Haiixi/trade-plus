package com.tradepulse.paper.dto.response;

import java.time.Instant;
import java.util.UUID;

/**
 * 旧账户列表响应。V50 起在末尾追加了账户管理新字段（category / status / venue /
 * balanceSource / notes / frozenAt / frozenReason / authStatus / authVerifiedAt /
 * authError / updatedAt），旧字段顺序与含义不变：存量自有账户 category=OWN、
 * status=ACTIVE、balanceSource=SYSTEM，authStatus 为 null（非实盘币圈账户）。
 */
public record AccountSummaryResponse(
        UUID publicId,
        String name,
        String mode,
        String assetClass,
        String currency,
        String cash,
        boolean testAccount,
        Instant createdAt,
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
        Instant updatedAt) {}
