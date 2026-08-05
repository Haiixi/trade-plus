package com.tradepulse.watchlist.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record CreateWatchlistGroupRequest(
        @NotBlank @Size(max = 64) String name, Integer sortOrder) {}
