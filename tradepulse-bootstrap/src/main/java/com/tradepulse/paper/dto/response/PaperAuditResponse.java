package com.tradepulse.paper.dto.response;

import java.time.Instant;
import java.util.UUID;

/** 模拟盘清理审计条目（需求 §16.6）。 */
public record PaperAuditResponse(
        Long id,
        UUID accountPublicId,
        String accountName,
        String action,
        String detail,
        Instant createdAt) {}
