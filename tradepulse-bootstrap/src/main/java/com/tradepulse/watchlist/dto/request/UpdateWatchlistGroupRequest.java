package com.tradepulse.watchlist.dto.request;

import jakarta.validation.constraints.Size;

public record UpdateWatchlistGroupRequest(
        @Size(max = 64) String name, Integer sortOrder) {}
