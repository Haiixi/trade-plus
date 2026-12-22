package com.tradepulse.protection.dto;

public record InternalProtectionActionResponse(
        boolean applied,
        String code,
        String statusBefore,
        String statusAfter,
        String orderPublicId) {
}
