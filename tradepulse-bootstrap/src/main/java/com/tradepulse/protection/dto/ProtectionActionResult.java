package com.tradepulse.protection.dto;

import java.util.UUID;

public record ProtectionActionResult(
        String action,
        String outcome,
        String statusBefore,
        String statusAfter,
        UUID orderPublicId,
        ProtectionView protection) {
}
