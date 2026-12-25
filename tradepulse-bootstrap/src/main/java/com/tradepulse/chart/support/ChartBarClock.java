package com.tradepulse.chart.support;

import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;

import com.tradepulse.marketdata.domain.AssetClass;

/**
 * 图表 bar 时钟：closeTime = openTime + 周期。1m/5m/15m/1h/4h/1d 为固定时长，
 * 1w 固定 7 天，1M/1y 用 UTC 日历推算（plusMonths/plusYears）。
 * 所有对外时间为整秒 UTC 字符串 {@code yyyy-MM-dd'T'HH:mm:ss'Z'}；
 * 价格/成交量/序列值一律保持十进制字符串原样。
 *
 * <p>日历局限：本轮 closeTime 不感知交易日历（CN_STOCK 的休市/午休不做切分），
 * 仅按 UTC 日历做纯时间推算，快照 calendar 字段为描述性标注。
 */
public final class ChartBarClock {

    private static final DateTimeFormatter WIRE_FORMAT =
            DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss'Z'").withZone(ZoneOffset.UTC);

    private ChartBarClock() {}

    /** openTime + 周期 = closeTime（1M/1y 走 UTC 日历推算）。 */
    public static Instant closeTime(Instant openTime, String interval) {
        return switch (interval) {
            case "1m" -> openTime.plus(Duration.ofMinutes(1));
            case "5m" -> openTime.plus(Duration.ofMinutes(5));
            case "15m" -> openTime.plus(Duration.ofMinutes(15));
            case "1h" -> openTime.plus(Duration.ofHours(1));
            case "4h" -> openTime.plus(Duration.ofHours(4));
            case "1d" -> openTime.plus(Duration.ofDays(1));
            case "1w" -> openTime.plus(Duration.ofDays(7));
            case "1M" -> openTime.atZone(ZoneOffset.UTC).plusMonths(1).toInstant();
            case "1y" -> openTime.atZone(ZoneOffset.UTC).plusYears(1).toInstant();
            default -> throw new IllegalArgumentException("unsupported interval: " + interval);
        };
    }

    /** 对外时间字符串：整秒 UTC（Instant 整秒时 toString 也等价，但此处强约束格式）。 */
    public static String format(Instant instant) {
        return WIRE_FORMAT.format(instant);
    }

    /** 解析对外时间字符串（asOf / historyStart）。 */
    public static Instant parse(String raw) {
        return Instant.parse(raw);
    }

    /** 会话行情日历（本轮描述性）：CRYPTO → 全年 24x7 UTC；CN_STOCK → 上交所日历 Asia/Shanghai。 */
    public static CalendarMeta calendarFor(AssetClass assetClass) {
        if (assetClass == AssetClass.CN_STOCK) {
            return new CalendarMeta("cn-stock-exchange", "1", "Asia/Shanghai");
        }
        return new CalendarMeta("crypto-24x7", "1", "UTC");
    }

    public record CalendarMeta(String id, String version, String timeZone) {}
}
