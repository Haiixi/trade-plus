package com.tradepulse.watchlist.dto.response;

import java.time.Instant;

import com.tradepulse.watchlist.domain.WatchlistItem;

public record WatchlistItemResponse(
        String instrumentId,
        Instant addedAt,
        String lastPrice,
        String changePct,
        String volume,
        Instant asOf) {

    public static WatchlistItemResponse from(
            WatchlistItem item,
            String lastPrice,
            String changePct,
            String volume,
            Instant asOf) {
        return new WatchlistItemResponse(
                item.getInstrumentId(), item.getAddedAt(), lastPrice, changePct, volume, asOf);
    }
}
