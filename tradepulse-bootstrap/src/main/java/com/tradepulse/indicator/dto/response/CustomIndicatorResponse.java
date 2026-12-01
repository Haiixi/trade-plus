package com.tradepulse.indicator.dto.response;

import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;

public record CustomIndicatorResponse(
        UUID publicId,
        String name,
        String description,
        boolean overlay,
        int warmup,
        List<Map<String, Object>> params,
        List<Map<String, Object>> series,
        String status,
        String lastError,
        String sourceText,
        Instant createdAt,
        Instant updatedAt,
        boolean isPlatform,
        String builtinKey,
        int schemaVersion) {}
