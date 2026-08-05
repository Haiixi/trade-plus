package com.tradepulse.marketdata.dto.response;

import java.time.Instant;
import java.util.List;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;

public record InstrumentResponse(
        String instrumentId,
        AssetClass assetClass,
        String venue,
        String symbol,
        String name,
        String baseCurrency,
        String quoteCurrency,
        String productType,
        String status,
        String lastPrice,
        String changePct,
        String volume,
        Instant asOf,
        List<CategorySummaryResponse> categories
) {
    public static InstrumentResponse of(
            Instrument instrument,
            String lastPrice,
            String changePct,
            String volume,
            Instant asOf,
            List<CategorySummaryResponse> categories) {
        return new InstrumentResponse(
                instrument.getInstrumentId(),
                instrument.getAssetClass(),
                instrument.getVenue(),
                instrument.getSymbol(),
                instrument.getName(),
                instrument.getBaseCurrency(),
                instrument.getQuoteCurrency(),
                instrument.getProductType(),
                instrument.getStatus(),
                lastPrice,
                changePct,
                volume,
                asOf,
                categories);
    }
}
