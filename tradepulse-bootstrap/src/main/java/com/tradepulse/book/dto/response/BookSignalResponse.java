package com.tradepulse.book.dto.response;

import java.time.Instant;
import java.util.Map;

import com.tradepulse.marketdata.support.MoneyFormats;
import com.tradepulse.strategy.domain.Signal;

public record BookSignalResponse(
        String instrumentId,
        String interval,
        String side,
        String strength,
        Instant barTime,
        Map<String, Object> payload,
        String runnerId,
        Instant createdAt) {

    public static BookSignalResponse from(Signal signal) {
        return new BookSignalResponse(
                signal.getInstrumentId(),
                signal.getBarInterval(),
                signal.getSide(),
                MoneyFormats.toPlain(signal.getStrength()),
                signal.getBarTime(),
                signal.getPayload(),
                signal.getRunnerId(),
                signal.getCreatedAt());
    }
}
