package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalTime;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;

/**
 * 时段/流动性闸门判定（设计 §6）：UTC 时间窗 + 流动性数据缺失时的最严策略。
 *
 * <p>窗口格式：{@code HH:mm-HH:mm}，逗号分隔；支持跨越午夜（如 22:00-02:00）。
 * 无窗口配置表示全天允许。
 */
public final class GateEvaluator {

    private GateEvaluator() {
    }

    public record Gate(boolean configured, String tradingWindows, boolean liquidityEnforced) {
    }

    public record Result(boolean open, String reason) {
    }

    public static Result evaluate(Gate gate, Instant nowUtc) {
        if (gate == null || !gate.configured()) {
            return new Result(true, "未配置闸门，按放行处理");
        }
        if (gate.liquidityEnforced()) {
            return new Result(false, "流动性数据未接入且已启用最严策略，拒绝开仓");
        }
        String windows = gate.tradingWindows();
        if (windows == null || windows.isBlank()) {
            return new Result(true, "未限制时段");
        }
        LocalTime now = LocalTime.ofInstant(nowUtc, ZoneOffset.UTC);
        for (String window : windows.split(",")) {
            String value = window.trim();
            if (value.isEmpty()) {
                continue;
            }
            int dash = value.indexOf('-');
            if (dash <= 0 || dash == value.length() - 1) {
                continue;
            }
            try {
                LocalTime start = LocalTime.parse(pad(value.substring(0, dash).trim()));
                LocalTime end = LocalTime.parse(pad(value.substring(dash + 1).trim()));
                if (inside(now, start, end)) {
                    return new Result(true, "在交易时段内 " + value);
                }
            } catch (RuntimeException ignored) {
                // 非法窗口忽略，交由调用方按最严处理
            }
        }
        return new Result(false, "当前 " + now.toString() + " 不在交易时段 " + windows);
    }

    /** 解析并校验窗口字符串；返回规范化后的窗口列表。 */
    public static List<String> parseWindows(String raw) {
        List<String> result = new ArrayList<>();
        if (raw == null || raw.isBlank()) {
            return result;
        }
        for (String window : raw.split(",")) {
            String value = window.trim();
            if (value.isEmpty()) {
                continue;
            }
            int dash = value.indexOf('-');
            if (dash <= 0 || dash == value.length() - 1) {
                throw new IllegalArgumentException("时间窗格式应为 HH:mm-HH:mm：" + value);
            }
            LocalTime start = LocalTime.parse(pad(value.substring(0, dash).trim()));
            LocalTime end = LocalTime.parse(pad(value.substring(dash + 1).trim()));
            result.add(start + "-" + end);
        }
        return result;
    }

    private static boolean inside(LocalTime now, LocalTime start, LocalTime end) {
        if (start.equals(end)) {
            return true;
        }
        if (start.isBefore(end)) {
            return !now.isBefore(start) && !now.isAfter(end);
        }
        // 跨午夜
        return !now.isBefore(start) || !now.isAfter(end);
    }

    private static String pad(String value) {
        if (value.length() == 4 && value.charAt(1) == ':') {
            return "0" + value;
        }
        return value;
    }

    public static BigDecimal defaultRatio() {
        return new BigDecimal("0.3");
    }
}
