package com.tradepulse.marketdata.support;

import java.util.Collection;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import org.springframework.stereotype.Component;

import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;

import lombok.RequiredArgsConstructor;

@Component
@RequiredArgsConstructor
public class LatestCandleLookup {

    private final CandleRepository candleRepository;

    /** Latest candle per instrument for {@code barInterval}; missing ids are absent from the map. */
    public Map<String, Candle> latestByInstrumentIds(
            Collection<String> instrumentIds, String barInterval) {
        if (instrumentIds == null || instrumentIds.isEmpty()) {
            return Map.of();
        }
        List<String> ids = instrumentIds.stream().distinct().toList();
        List<Candle> rows =
                candleRepository.findLatestByInstrumentIdInAndBarInterval(ids, barInterval);
        Map<String, Candle> out = new HashMap<>(rows.size());
        for (Candle candle : rows) {
            out.put(candle.getInstrumentId(), candle);
        }
        return out;
    }
}
