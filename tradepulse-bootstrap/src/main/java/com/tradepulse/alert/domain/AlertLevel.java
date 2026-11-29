package com.tradepulse.alert.domain;

/** 提醒级别（设计 §8）：INFO 可静默 / WARN 需关注 / CRITICAL 立即行动。 */
public enum AlertLevel {
    INFO,
    WARN,
    CRITICAL;

    public static AlertLevel parse(String raw) {
        if (raw == null || raw.isBlank()) {
            return INFO;
        }
        try {
            return valueOf(raw.trim().toUpperCase());
        } catch (IllegalArgumentException ex) {
            return INFO;
        }
    }
}
