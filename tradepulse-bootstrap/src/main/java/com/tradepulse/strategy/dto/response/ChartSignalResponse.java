package com.tradepulse.strategy.dto.response;

import java.time.Instant;
import java.util.Map;
import java.util.UUID;

import com.tradepulse.marketdata.support.MoneyFormats;
import com.tradepulse.strategy.domain.Signal;

/**
 * 图表信号响应（B37）：K 线图按标的 + 周期读取后端信号，前端画箭头并在悬停时展示 thesis。
 *
 * <p>与策略详情页的 {@link SignalResponse} 不同，这里保留数据库自增 id 作为稳定前端 key；
 * payload 原样透传（趋势/SMC 会带 thesis、trend_state、zone_id、permission 等）。
 */
public record ChartSignalResponse(
        Long id,
        UUID strategyPublicId,
        String instrumentId,
        String interval,
        String side,
        String strength,
        Instant barTime,
        Map<String, Object> payload,
        String runnerId,
        Instant createdAt) {

    public static ChartSignalResponse from(Signal signal, UUID strategyPublicId) {
        return new ChartSignalResponse(
                signal.getId(),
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
