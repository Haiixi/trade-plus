package com.tradepulse.position.domain;

/** 分仓层级（设计 §5.3）：底仓、卫星、储备、未分类。 */
public enum Layer {
    CORE,
    SATELLITE,
    RESERVE,
    UNCLASSIFIED;

    public static Layer parse(String raw) {
        if (raw == null || raw.isBlank()) {
            return UNCLASSIFIED;
        }
        try {
            return valueOf(raw.trim().toUpperCase());
        } catch (IllegalArgumentException ex) {
            return UNCLASSIFIED;
        }
    }
}
