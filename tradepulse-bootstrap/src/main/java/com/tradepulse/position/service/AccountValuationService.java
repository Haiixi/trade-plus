package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.EnumMap;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

import org.springframework.stereotype.Service;

import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.Layer;
import com.tradepulse.position.domain.PositionTag;
import com.tradepulse.position.repo.PositionTagRepository;

import lombok.RequiredArgsConstructor;

/**
 * 账户估值：权益 = 现金 + Σ(数量 × 标记价)，并按分仓标签归层。
 * 标记价回退顺序：1d → 1h → 建仓均价。
 */
@Service
@RequiredArgsConstructor
public class AccountValuationService {

    private static final List<String> MARK_INTERVALS = List.of("1d", "1h");

    private final PositionRepository positionRepository;
    private final PositionTagRepository positionTagRepository;
    private final CandleRepository candleRepository;

    public BigDecimal equityOf(Account account) {
        BigDecimal equity = account.getCash();
        for (Position position : positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId())) {
            BigDecimal mark = markPrice(position.getInstrumentId()).orElse(position.getAvgPrice());
            equity = equity.add(position.getQuantity().multiply(mark));
        }
        return equity;
    }

    public Map<Layer, BigDecimal> usedByLayer(Account account) {
        List<Position> positions = positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId());
        EnumMap<Layer, BigDecimal> used = new EnumMap<>(Layer.class);
        if (positions.isEmpty()) {
            return used;
        }
        List<Long> ids = new ArrayList<>();
        for (Position position : positions) {
            ids.add(position.getId());
        }
        Map<Long, Layer> layers = new HashMap<>();
        for (PositionTag tag : positionTagRepository.findByPositionIdIn(ids)) {
            layers.put(tag.getPositionId(), tag.layerEnum());
        }
        for (Position position : positions) {
            BigDecimal mark = markPrice(position.getInstrumentId()).orElse(position.getAvgPrice());
            BigDecimal notional = position.getQuantity().abs().multiply(mark);
            Layer layer = layers.getOrDefault(position.getId(), Layer.UNCLASSIFIED);
            used.merge(layer, notional, BigDecimal::add);
        }
        return used;
    }

    /** 按标的聚合已用名义（标记价取法与 {@link #usedByLayer} 一致），供单标的敞口预检使用。 */
    public Map<String, BigDecimal> usedByInstrument(Account account) {
        Map<String, BigDecimal> used = new LinkedHashMap<>();
        for (Position position : positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId())) {
            BigDecimal mark = markPrice(position.getInstrumentId()).orElse(position.getAvgPrice());
            used.merge(position.getInstrumentId(), position.getQuantity().abs().multiply(mark), BigDecimal::add);
        }
        return used;
    }

    public Optional<BigDecimal> markPrice(String instrumentId) {
        for (String interval : MARK_INTERVALS) {
            var candle = candleRepository
                    .findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(instrumentId, interval);
            if (candle.isPresent()) {
                return Optional.of(candle.get().getClose());
            }
        }
        return Optional.empty();
    }
}
