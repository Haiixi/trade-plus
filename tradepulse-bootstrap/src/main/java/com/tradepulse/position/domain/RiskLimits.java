package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * 风控限额集合（设计 §6）。键为限额类型，值为低/中/高三档阈值。
 *
 * <p>生效优先级：账户 > 用户 > 系统；逐键覆盖，未覆盖的键沿用下一级。
 */
public record RiskLimits(Map<String, TieredLimit> limits) {

    public static final String MAX_RISK_PCT = "maxRiskPct";
    public static final String MAX_ORDER_NOTIONAL_MULTIPLE = "maxOrderNotionalMultiple";
    public static final String MAX_INSTRUMENT_EXPOSURE = "maxInstrumentExposure";
    public static final String MAX_TOTAL_EXPOSURE = "maxTotalExposure";
    public static final String DAILY_LOSS_PCT = "dailyLossPct";
    public static final String MAX_DRAWDOWN_PCT = "maxDrawdownPct";
    public static final String MAX_ORDERS_PER_DAY = "maxOrdersPerDay";
    public static final String MAX_CONSECUTIVE_LOSSES = "maxConsecutiveLosses";

    public RiskLimits {
        limits = limits == null ? Map.of() : Map.copyOf(limits);
    }

    public BigDecimal value(String key, RiskTier tier) {
        TieredLimit limit = limits.get(key);
        return limit == null ? null : limit.forTier(tier);
    }

    public String action(String key) {
        TieredLimit limit = limits.get(key);
        return limit == null ? "REJECT" : limit.action();
    }

    /** 逐键合并：{@code overrides} 中出现的键覆盖 {@code base}。 */
    public RiskLimits merge(RiskLimits overrides) {
        if (overrides == null || overrides.limits().isEmpty()) {
            return this;
        }
        Map<String, TieredLimit> merged = new LinkedHashMap<>(limits);
        merged.putAll(overrides.limits());
        return new RiskLimits(merged);
    }

    public static RiskLimits defaults() {
        Map<String, TieredLimit> map = new LinkedHashMap<>();
        map.put(MAX_RISK_PCT, TieredLimit.of("2", "3", "5", "REJECT"));
        map.put(MAX_ORDER_NOTIONAL_MULTIPLE, TieredLimit.of("0.5", "1.0", "2.0", "REJECT"));
        map.put(MAX_INSTRUMENT_EXPOSURE, TieredLimit.of("0.5", "1.0", "2.0", "REJECT"));
        map.put(MAX_TOTAL_EXPOSURE, TieredLimit.of("1.0", "2.0", "4.0", "REJECT"));
        map.put(DAILY_LOSS_PCT, TieredLimit.of("2", "4", "8", "KILL_SWITCH"));
        map.put(MAX_DRAWDOWN_PCT, TieredLimit.of("10", "20", "30", "KILL_SWITCH"));
        map.put(MAX_ORDERS_PER_DAY, TieredLimit.of("5", "20", "50", "REJECT"));
        map.put(MAX_CONSECUTIVE_LOSSES, TieredLimit.of("2", "3", "5", "COOLDOWN"));
        return new RiskLimits(map);
    }
}
