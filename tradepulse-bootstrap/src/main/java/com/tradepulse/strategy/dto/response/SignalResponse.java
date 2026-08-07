package com.tradepulse.strategy.dto.response;

import java.time.Instant;
import java.util.Map;
import java.util.UUID;

import com.tradepulse.marketdata.support.MoneyFormats;
import com.tradepulse.strategy.domain.Signal;

public record SignalResponse(
        String publicId,
        UUID strategyPublicId,
        String instrumentId,
        String interval,
        String side,
        String strength,
        Instant barTime,
        Map<String, Object> payload,
        String runnerId,
        Instant createdAt) {

    public static SignalResponse from(Signal signal, UUID strategyPublicId) {
        return new SignalResponse(
                null,
                strategyPublicId,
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
