package com.tradepulse.watchlist.dto.response;

import java.time.Instant;

import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.watchlist.domain.WatchlistItem;

public record WatchlistItemResponse(
        String instrumentId,
        String symbol,
        String name,
        String assetClass,
        String venue,
        Instant addedAt,
        String lastPrice,
        String changePct,
        String volume,
        Instant asOf) {

    public static WatchlistItemResponse from(
            WatchlistItem item,
            Instrument instrument,
            String lastPrice,
            String changePct,
            String volume,
            Instant asOf) {
        String symbol = instrument != null ? instrument.getSymbol() : null;
        String name = instrument != null ? instrument.getName() : null;
        String assetClass =
                instrument != null && instrument.getAssetClass() != null
                        ? instrument.getAssetClass().name()
                        : null;
        String venue = instrument != null ? instrument.getVenue() : null;
        return new WatchlistItemResponse(
                item.getInstrumentId(),
                symbol,
                name,
                assetClass,
                venue,
                item.getAddedAt(),
                lastPrice,
                changePct,
                volume,
                asOf);
    }
}
