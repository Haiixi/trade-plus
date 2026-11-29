package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.util.Objects;

/**
 * 区域止损推导：LONG 用下沿减缓冲，SHORT 用上沿加缓冲。
 *
 * <pre>
 * buffer = max(0.25 × ATR(14), 0.10 × 区域高度, 2 × tickSize)
 * </pre>
 *
 * 缺少 ATR 与 tick 时退化为 10% 区域高度；区域高度必须为正。
 */
public final class ZoneStopResolver {

    private static final BigDecimal ATR_FACTOR = new BigDecimal("0.25");
    private static final BigDecimal HEIGHT_FACTOR = new BigDecimal("0.10");
    private static final BigDecimal TICK_FACTOR = new BigDecimal("2");
    private static final BigDecimal ENTRY_TOLERANCE = new BigDecimal("0.30");

    private ZoneStopResolver() {
    }

    public static ResolvedStop resolve(SizingInput input) {
        Objects.requireNonNull(input, "input");
        if (!input.stopMode().isZoneBased()) {
            BigDecimal distance = input.entry().subtract(input.stop()).abs();
            return new ResolvedStop(
                    input.entry(),
                    input.stop(),
                    BigDecimal.ZERO,
                    null,
                    null,
                    distance,
                    pctOf(distance, input.entry()),
                    false);
        }
        BigDecimal top = require(input.zoneTop(), "zoneTop");
        BigDecimal bottom = require(input.zoneBottom(), "zoneBottom");
        if (top.compareTo(bottom) <= 0) {
            throw new IllegalArgumentException("区域上沿必须大于下沿");
        }
        BigDecimal height = top.subtract(bottom);
        BigDecimal buffer = buffer(input.atr(), height, input.tickSize());
        BigDecimal stop = input.side() == Side.LONG
                ? bottom.subtract(buffer)
                : top.add(buffer);
        if (stop.signum() <= 0) {
            throw new IllegalArgumentException("推导出的止损价非正：区域过窄或缓冲过大");
        }
        BigDecimal distance = input.entry().subtract(stop).abs();
        if (distance.signum() == 0) {
            throw new IllegalArgumentException("入场价与止损价重合");
        }
        // 入场在区域内即视为合格；在区域外时，到最近边界的距离不得超过 30% 区域高度。
        BigDecimal tolerance = height.multiply(ENTRY_TOLERANCE);
        boolean outside = input.entry().compareTo(bottom.subtract(tolerance)) < 0
                || input.entry().compareTo(top.add(tolerance)) > 0;
        return new ResolvedStop(
                input.entry(),
                stop,
                buffer,
                top,
                bottom,
                distance,
                pctOf(distance, input.entry()),
                outside);
    }

    public static BigDecimal buffer(BigDecimal atr, BigDecimal zoneHeight, BigDecimal tickSize) {
        BigDecimal candidate = BigDecimal.ZERO;
        if (atr != null && atr.signum() > 0) {
            candidate = candidate.max(atr.multiply(ATR_FACTOR));
        }
        if (zoneHeight != null && zoneHeight.signum() > 0) {
            candidate = candidate.max(zoneHeight.multiply(HEIGHT_FACTOR));
        }
        if (tickSize != null && tickSize.signum() > 0) {
            candidate = candidate.max(tickSize.multiply(TICK_FACTOR));
        }
        if (candidate.signum() == 0) {
            throw new IllegalArgumentException("无法确定缓冲：ATR、区域高度与 tick 至少提供一个");
        }
        return candidate;
    }

    private static BigDecimal pctOf(BigDecimal value, BigDecimal base) {
        return value.divide(base, Decimals.MC).multiply(Decimals.HUNDRED);
    }

    private static BigDecimal require(BigDecimal value, String name) {
        if (value == null || value.signum() <= 0) {
            throw new IllegalArgumentException(name + " 必须为正");
        }
        return value;
    }
}
