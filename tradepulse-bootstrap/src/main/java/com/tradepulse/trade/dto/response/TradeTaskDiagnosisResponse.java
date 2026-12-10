package com.tradepulse.trade.dto.response;

import java.time.Instant;
import java.util.List;

/**
 * 交易运行诊断（需求 §5.8 / T9）：解释「为什么没下单」。
 *
 * <p>{@code status}：HEALTHY（无异常）/ WARNING（能运行但存在风险或等待条件）/
 * BLOCKED（当前不会下单，需处理）。每个检查项带 {@code code} 供前端定位，
 * {@code message} / {@code hint} 为可直接展示的中文文案，{@code at} 为相关时间。
 */
public record TradeTaskDiagnosisResponse(
        String status,
        Instant checkedAt,
        List<Check> checks) {

    public static final String STATUS_HEALTHY = "HEALTHY";
    public static final String STATUS_WARNING = "WARNING";
    public static final String STATUS_BLOCKED = "BLOCKED";

    public static final String LEVEL_OK = "OK";
    public static final String LEVEL_INFO = "INFO";
    public static final String LEVEL_WARN = "WARN";
    public static final String LEVEL_BLOCK = "BLOCK";

    public record Check(String code, String level, String message, String hint, Instant at) {
    }
}
