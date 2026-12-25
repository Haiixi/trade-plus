package com.tradepulse.account.dto.response;

import java.time.Instant;
import java.util.UUID;

/**
 * 账户管理统一视图（需求 §4.5）：新接口 /api/v1/accounts 的创建、详情、冻结、解冻、
 * 金额调整、授权录入与校验都返回本结构。
 *
 * <p>authStatus 仅实盘币圈账户有值：UNCONFIGURED / PENDING / ACTIVE / INVALID；
 * 其余账户为 null。allocatedAmount 为该账户下 strategy_allocations 的合计。
 * feeRate 为账户每边手续费率（十进制字符串），未设置时为 null。
 * statusReason/verified 为绑定连接最近一次校验的结果码与是否已验证（V67，R20）。
 */
public record AccountView(
        UUID publicId,
        String name,
        String category,
        String mode,
        String status,
        String assetClass,
        String currency,
        String cash,
        String venue,
        String balanceSource,
        String notes,
        boolean testAccount,
        Instant frozenAt,
        String frozenReason,
        String authStatus,
        Instant authVerifiedAt,
        String authError,
        String statusReason,
        boolean verified,
        String allocatedAmount,
        Instant createdAt,
        Instant updatedAt,
        String feeRate) {}
