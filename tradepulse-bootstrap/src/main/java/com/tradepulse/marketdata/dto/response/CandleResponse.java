package com.tradepulse.marketdata.dto.response;

import java.time.Instant;

import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.support.MoneyFormats;

public record CandleResponse(
        String instrumentId,
        String venue,
        String interval,
        Instant openTime,
        String open,
        String high,
        String low,
        String close,
        String volume,
        String source,
        Instant asOf
) {
    public static CandleResponse from(Candle candle) {
        return new CandleResponse(
                candle.getInstrumentId(),
                candle.getVenue(),
                candle.getBarInterval(),
                candle.getOpenTime(),
                MoneyFormats.toPlain(candle.getOpen()),
                MoneyFormats.toPlain(candle.getHigh()),
                MoneyFormats.toPlain(candle.getLow()),
                MoneyFormats.toPlain(candle.getClose()),
                MoneyFormats.toPlain(candle.getVolume()),
                candle.getSource(),
                candle.getAsOf());
    }
}
