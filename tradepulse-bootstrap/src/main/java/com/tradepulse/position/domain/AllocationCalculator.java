package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.util.EnumMap;
import java.util.Map;

/**
 * 分仓容量与锁仓计算（设计 §5.3）。
 *
 * <pre>
 * u_cap   = min(u_tier, 1/(L×D_safe)) × 0.8
 * X_cap   = L × u_cap
 * 绝对硬顶 = 2 × 权益
 * 三层额度 = X_cap × 权益 × 比例（底仓/卫星/储备）
 * </pre>
 */
public final class AllocationCalculator {

    /** 绝对硬顶：名义合计 ≤ 2 × 权益（2 倍满仓）。 */
    public static final BigDecimal ABSOLUTE_CAP_MULTIPLE = new BigDecimal("2.0");

    private AllocationCalculator() {
    }

    public static AllocationSnapshot snapshot(
            BigDecimal equity, AllocationConfig config, Map<Layer, BigDecimal> usedNotional) {
        if (equity == null || equity.signum() <= 0) {
            throw new IllegalArgumentException("权益必须为正");
        }
        if (config == null) {
            throw new IllegalArgumentException("分仓配置不能为空");
        }
        BigDecimal leverage = BigDecimal.valueOf(config.leverage());
        BigDecimal uCap = PositionSizer.uCap(config.riskTier(), leverage);
        BigDecimal xCap = leverage.multiply(uCap);

        BigDecimal absoluteCap = equity.multiply(ABSOLUTE_CAP_MULTIPLE);
        BigDecimal exposureCap = equity.multiply(xCap);
        BigDecimal totalCap = exposureCap.min(absoluteCap);

        EnumMap<Layer, BigDecimal> caps = new EnumMap<>(Layer.class);
        EnumMap<Layer, BigDecimal> used = new EnumMap<>(Layer.class);
        EnumMap<Layer, BigDecimal> remaining = new EnumMap<>(Layer.class);
        for (Layer layer : Layer.values()) {
            BigDecimal cap = layerPctNotional(equity, xCap, config, layer);
            BigDecimal u = usedNotional == null
                    ? BigDecimal.ZERO
                    : usedNotional.getOrDefault(layer, BigDecimal.ZERO);
            caps.put(layer, cap);
            used.put(layer, u);
            remaining.put(layer, cap.subtract(u).max(BigDecimal.ZERO));
        }

        BigDecimal totalUsed = used.values().stream().reduce(BigDecimal.ZERO, BigDecimal::add);
        BigDecimal totalRemaining = totalCap.subtract(totalUsed).max(BigDecimal.ZERO);

        boolean locked = false;
        String lockReason = null;
        if (totalUsed.compareTo(absoluteCap) >= 0) {
            locked = true;
            lockReason = "ABSOLUTE_CAP_EXCEEDED";
        } else if (totalUsed.compareTo(totalCap) >= 0) {
            locked = true;
            lockReason = "POSITION_CAP_REACHED";
        }

        return new AllocationSnapshot(
                equity,
                config.leverage(),
                uCap.multiply(Decimals.HUNDRED),
                xCap,
                absoluteCap,
                totalCap,
                totalUsed,
                totalRemaining,
                Map.copyOf(caps),
                Map.copyOf(used),
                Map.copyOf(remaining),
                locked,
                lockReason);
    }

    /** 判断能否再开一笔；返回 null 表示允许，否则返回拒绝码。 */
    public static String checkOpen(
            BigDecimal equity,
            AllocationConfig config,
            Map<Layer, BigDecimal> usedNotional,
            Layer layer,
            BigDecimal newNotional) {
        if (newNotional == null || newNotional.signum() <= 0) {
            throw new IllegalArgumentException("新单名义必须为正");
        }
        AllocationSnapshot snapshot = snapshot(equity, config, usedNotional);
        BigDecimal totalAfter = snapshot.totalUsedNotional().add(newNotional);
        if (totalAfter.compareTo(snapshot.absoluteCapNotional()) > 0) {
            return "ABSOLUTE_CAP_EXCEEDED";
        }
        if (totalAfter.compareTo(snapshot.totalCapNotional()) > 0) {
            return "POSITION_CAP_REACHED";
        }
        if (layer != null && layer != Layer.UNCLASSIFIED) {
            BigDecimal layerAfter = snapshot.layerUsedNotional().getOrDefault(layer, BigDecimal.ZERO)
                    .add(newNotional);
            BigDecimal layerCap = snapshot.layerCapNotional().getOrDefault(layer, BigDecimal.ZERO);
            if (layerAfter.compareTo(layerCap) > 0) {
                return "LAYER_CAP_EXCEEDED";
            }
        }
        return null;
    }

    private static BigDecimal layerPctNotional(
            BigDecimal equity, BigDecimal xCap, AllocationConfig config, Layer layer) {
        if (layer == Layer.UNCLASSIFIED) {
            return BigDecimal.ZERO;
        }
        return equity.multiply(xCap)
                .multiply(config.layerPct(layer))
                .divide(Decimals.HUNDRED, Decimals.MC);
    }
}
