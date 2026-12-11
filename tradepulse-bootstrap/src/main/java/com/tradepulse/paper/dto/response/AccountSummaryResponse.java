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
        Instant updatedAt,
        /** 权益 = 现金 + 持仓标记市值（AccountValuationService 口径）。 */
        String equity,
        /** 可用（未分配）= 现金 − 已分配资金桶，最小 0。 */
        String available,
        /** 账户每边手续费率（A02，十进制字符串）；NULL = 未设置，估算回退默认 0.0005。 */
        String feeRate) {}
