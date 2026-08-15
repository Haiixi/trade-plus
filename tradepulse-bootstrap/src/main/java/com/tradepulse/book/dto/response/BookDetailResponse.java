package com.tradepulse.book.dto.response;

import java.time.Instant;
import java.util.List;
import java.util.UUID;

public record BookDetailResponse(
        UUID publicId,
        String name,
        String assetClass,
        String fusionPolicy,
        List<BookMemberResponse> members,
        boolean executionEnabled,
        UUID accountPublicId,
        String executionMode,
        UUID connectionPublicId,
        Instant createdAt,
        Instant updatedAt) {}
