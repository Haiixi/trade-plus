package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;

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

    /**
     * 校验覆盖项只能比本级（上级生效值）更严（设计 §6）：
     * 键必须已知；三档均为正数且 low ≤ medium ≤ high；每档覆盖值 ≤ 本级同档阈值；
     * action 必须与本级相同（不得弱于本级）。
     *
     * @return 违反说明列表（写明键、档位、给定值与本级上限），空列表表示通过
     */
    public List<String> validateOverrides(Map<String, TieredLimit> overrides) {
        List<String> violations = new ArrayList<>();
        if (overrides == null) {
            return violations;
        }
        for (Map.Entry<String, TieredLimit> entry : overrides.entrySet()) {
            String key = entry.getKey();
            TieredLimit next = entry.getValue();
            TieredLimit base = limits.get(key);
            if (base == null) {
                violations.add(key + " 不是已知的限额键");
                continue;
            }
            if (next == null) {
                violations.add(key + " 缺少三档阈值");
                continue;
            }
            checkPositive(key, "low", next.low(), violations);
            checkPositive(key, "medium", next.medium(), violations);
            checkPositive(key, "high", next.high(), violations);
            if (gt(next.low(), next.medium())) {
                violations.add(key + " 档位顺序错误：low " + next.low().toPlainString()
                        + " > medium " + next.medium().toPlainString());
            }
            if (gt(next.medium(), next.high())) {
                violations.add(key + " 档位顺序错误：medium " + next.medium().toPlainString()
                        + " > high " + next.high().toPlainString());
            }
            capViolation(key, "LOW", next.low(), base.low(), violations);
            capViolation(key, "MEDIUM", next.medium(), base.medium(), violations);
            capViolation(key, "HIGH", next.high(), base.high(), violations);
            if (!Objects.equals(normalizedAction(next.action()), base.action())) {
                violations.add(key + " action 必须与上级一致：" + base.action());
            }
        }
        return violations;
    }

    private static void checkPositive(String key, String tierName, BigDecimal value, List<String> violations) {
        if (value == null || value.signum() <= 0) {
            violations.add(key + " " + tierName + " 必须为正数，收到 "
                    + (value == null ? "空" : value.toPlainString()));
        }
    }

    private static void capViolation(
            String key, String tierName, BigDecimal given, BigDecimal parent, List<String> violations) {
        if (gt(given, parent)) {
            violations.add(key + " " + tierName + " 覆盖值 " + given.toPlainString()
                    + " 不得宽于上级上限 " + parent.toPlainString());
        }
    }

    private static boolean gt(BigDecimal a, BigDecimal b) {
        return a != null && b != null && a.compareTo(b) > 0;
    }

    private static String normalizedAction(String action) {
        return action == null ? "REJECT" : action;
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
