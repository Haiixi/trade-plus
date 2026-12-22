package com.tradepulse.protection.dto;

public record InternalProtectionActionRequest(
        String protectionPublicId,
        String action,
        String reason,
        String idempotencyKey) {
}
