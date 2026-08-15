package com.tradepulse.book.dto.request;

import jakarta.validation.constraints.NotBlank;

public record BookMemberRequest(
        @NotBlank String strategyPublicId, Integer sortOrder, String weight) {}
