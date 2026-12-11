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

import com.tradepulse.marketdata.domain.Candle;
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
 *
 * <p>两种取价口径（2026-12-08 起，需求 §16.4）：
 * <ul>
 *   <li>{@link #markPrice}：<b>估值口径</b>（权益、风控敞口、仓位上限、信号计划权益）——
 *       有日线取日线、否则取 1 小时；改口径会连带影响仓位上限与风控计算，勿与展示口径混用；</li>
 *   <li>{@link #latestClose}：<b>展示口径</b>（持仓现价 / 浮动盈亏、平仓缺省价）——
 *       在 5m / 15m / 1h / 4h / 1d 里取 open_time 最新的一根收盘价（同一 open_time 取周期更细的），
 *       盘中最新价不再被日线忽略。</li>
 * </ul>
 */
@Service
@RequiredArgsConstructor
public class AccountValuationService {

    private static final List<String> MARK_INTERVALS = List.of("1d", "1h");

    private final PositionRepository positionRepository;
    private final PositionTagRepository positionTagRepository;
    private final CandleRepository candleRepository;

    /**
     * 权益 = 现金 + Σ（有效保证金 + 浮动盈亏）（需求 A12，逐仓保证金模型）。
     *
     * <p>浮动盈亏多头 (标记价 − 均价) × 数量、空头 (均价 − 标记价) × 数量；有效保证金
     * 取持仓 margin（大于 0 时），否则取数量 × 均价（旧引擎建的存量 1 倍多头）。1 倍多头
     * 退化为「现金 + 数量 × 标记价」，与改动前数值一致。
     */
    public BigDecimal equityOf(Account account) {
        BigDecimal equity = account.getCash();
        for (Position position : positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId())) {
            BigDecimal mark = markPrice(position.getInstrumentId()).orElse(position.getAvgPrice());
            BigDecimal margin = effectiveMargin(position);
            boolean isLong = !"SHORT".equalsIgnoreCase(position.getDirection());
            BigDecimal unrealized = isLong
                    ? mark.subtract(position.getAvgPrice()).multiply(position.getQuantity())
                    : position.getAvgPrice().subtract(mark).multiply(position.getQuantity());
            equity = equity.add(margin).add(unrealized);
        }
        return equity;
    }

    /** 有效保证金：持仓 margin 大于 0 取它，否则取数量 × 均价（存量 1 倍多头 margin = 0）。 */
    static BigDecimal effectiveMargin(Position position) {
        if (position.getMargin() != null && position.getMargin().signum() > 0) {
            return position.getMargin();
        }
        return position.getQuantity().multiply(position.getAvgPrice());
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

    /**
     * 估值口径的标记价（权益 / 风控 / 仓位上限）：有日线取日线收盘、否则取 1 小时收盘。
     * 展示与平仓缺省价不要用本方法——用 {@link #latestClose}（盘中最新价）。
     */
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

    /**
     * 展示口径的「最新价」（持仓现价 / 浮动盈亏 / 平仓缺省价，需求 §16.4 随行情刷新）：
     * 5m / 15m / 1h / 4h / 1d 里 open_time 最新的一根 K 线收盘价（同一 open_time 取周期更细的）；
     * 每个周期各取最新一根（走索引）后合并挑选（持仓接口前端每 3 秒轮询一次）。都没有时返回空。
     */
    public Optional<BigDecimal> latestClose(String instrumentId) {
        return candleRepository
                .findLatestCloseByInstrumentIdAndBarIntervalIn(instrumentId)
                .map(Candle::getClose);
    }
}
