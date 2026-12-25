package com.tradepulse.execution;

import java.math.BigDecimal;
import java.time.Instant;

import com.tradepulse.marketdata.domain.Candle;

/**
 * 准入/许可使用的行情新鲜度口径（F-31）：最新 K 线的收盘价、开盘时刻与允许年龄。
 * 新鲜截止 = openTime + max(3×交易周期, 5 分钟)；许可有效期与 consume 都不得超过它。
 */
public record PriceInfo(
        String instrumentId,
        String barInterval,
        BigDecimal close,
        Instant openTime,
        long allowedAgeMillis) {

    private static final long FIVE_MINUTES_MILLIS = 5L * 60_000L;

    /** 新鲜截止时刻；缺少开盘时刻返回 null。 */
    public Instant freshUntil() {
        return openTime == null ? null : openTime.plusMillis(allowedAgeMillis);
    }

    /** 陈旧判定保持既有语义：`now` 严格晚于截止时刻才算过期（恰在截止时刻不算）。 */
    public boolean stale(Instant now) {
        if (openTime == null || now == null) {
            return true;
        }
        return now.isAfter(freshUntil());
    }

    /** 由最新 K 线按交易周期（缺省用 K 线自身周期）计算新鲜度口径。 */
    public static PriceInfo of(Candle candle, String taskInterval) {
        if (candle == null) {
            return null;
        }
        String thresholdInterval = taskInterval != null && !taskInterval.isBlank()
                ? taskInterval
                : candle.getBarInterval();
        long allowedAge = Math.max(3L * intervalMillis(thresholdInterval), FIVE_MINUTES_MILLIS);
        return new PriceInfo(
                candle.getInstrumentId(),
                candle.getBarInterval(),
                candle.getClose(),
                candle.getOpenTime(),
                allowedAge);
    }

    private static long intervalMillis(String interval) {
        if (interval == null) {
            return 0L;
        }
        return switch (interval.trim()) {
            case "1m" -> 60_000L;
            case "5m" -> 5L * 60_000L;
            case "15m" -> 15L * 60_000L;
            case "30m" -> 30L * 60_000L;
            case "1h" -> 60L * 60_000L;
            case "4h" -> 4L * 60L * 60_000L;
            case "1d" -> 24L * 60L * 60_000L;
            case "1w" -> 7L * 24L * 60L * 60_000L;
            case "1M" -> 30L * 24L * 60L * 60_000L;
            case "1y" -> 365L * 24L * 60L * 60_000L;
            default -> 0L;
        };
    }
}
