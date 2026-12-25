package com.tradepulse.permission.domain;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * 策略 payload 中的 {@code permission} 块（B27-B29 Python 计算，B30-B33 Java 消费）。
 *
 * <p>兼容旧信号：payload 没有 permission 时 {@link #from(Map)} 返回 null，执行链路必须放行。
 * 状态只接受权限矩阵的 7 个值，非法状态同样按旧信号放行，避免坏数据阻断交易。
 */
public record PermissionPayload(
        String state,
        boolean allowLong,
        boolean allowShort,
        BigDecimal sizeMultiplier,
        String reason,
        List<Map<String, Object>> checks) {

    public static final Set<String> STATES = Set.of(
            "LONG_ONLY", "SHORT_ONLY", "OBSERVE", "BOTH_REDUCED",
            "RANGE_BOUND", "VETO_LONG", "VETO_SHORT");

    public static PermissionPayload from(Map<String, Object> signalPayload) {
        if (signalPayload == null) return null;
        Object raw = signalPayload.get("permission");
        if (!(raw instanceof Map<?, ?> map)) return null;
        String rawState = text(map.get("state"));
        String state = rawState == null ? null : rawState.toUpperCase(java.util.Locale.ROOT);
        if (state == null || !STATES.contains(state)) return null;
        Boolean allowLong = bool(map.get("allowLong"));
        Boolean allowShort = bool(map.get("allowShort"));
        boolean longAllowed = allowLong != null ? allowLong : !"VETO_LONG".equals(state);
        boolean shortAllowed = allowShort != null ? allowShort : !"VETO_SHORT".equals(state);
        BigDecimal size = decimal(map.get("sizeMultiplier"));
        if (size == null) {
            size = longAllowed || shortAllowed ? BigDecimal.ONE : BigDecimal.ZERO;
        }
        size = size.max(BigDecimal.ZERO).min(BigDecimal.ONE);
        return new PermissionPayload(
                state,
                longAllowed,
                shortAllowed,
                size,
                text(map.get("reason")),
                checks(map.get("checks")));
    }

    public boolean allows(boolean longSide) {
        return longSide ? allowLong : allowShort;
    }

    private static String text(Object value) {
        if (value == null) return null;
        String text = String.valueOf(value).trim();
        return text.isEmpty() ? null : text;
    }

    private static Boolean bool(Object value) {
        if (value instanceof Boolean b) return b;
        if (value == null) return null;
        String text = String.valueOf(value).trim();
        if ("true".equalsIgnoreCase(text)) return true;
        if ("false".equalsIgnoreCase(text)) return false;
        return null;
    }

    private static BigDecimal decimal(Object value) {
        if (value == null || String.valueOf(value).isBlank()) return null;
        try {
            return new BigDecimal(String.valueOf(value).trim());
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    private static List<Map<String, Object>> checks(Object value) {
        if (!(value instanceof List<?> list)) return List.of();
        List<Map<String, Object>> out = new ArrayList<>();
        for (Object item : list) {
            if (!(item instanceof Map<?, ?> map)) continue;
            Map<String, Object> row = new LinkedHashMap<>();
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                row.put(String.valueOf(entry.getKey()), entry.getValue());
            }
            out.add(row);
        }
        return out;
    }
}
