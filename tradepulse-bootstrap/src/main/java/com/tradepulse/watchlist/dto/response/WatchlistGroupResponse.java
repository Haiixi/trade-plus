package com.tradepulse.watchlist.dto.response;

import java.time.Instant;

import com.tradepulse.watchlist.domain.WatchlistGroup;

public record WatchlistGroupResponse(
        String groupId, String name, int sortOrder, Instant createdAt, Instant updatedAt) {

    public static WatchlistGroupResponse from(WatchlistGroup group) {
        return new WatchlistGroupResponse(
                String.valueOf(group.getId()),
                group.getName(),
                group.getSortOrder(),
                group.getCreatedAt(),
                group.getUpdatedAt());
    }
}
