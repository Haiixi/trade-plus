package com.tradepulse.book.dto.request;

import jakarta.validation.constraints.Size;

public record UpdateBookRequest(
        @Size(max = 128) String name,
        String fusionPolicy,
        Boolean executionEnabled,
        String accountPublicId,
        String executionMode,
        String connectionPublicId) {}
