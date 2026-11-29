package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.util.Map;

/**
 * 分仓快照（设计 §5.3 / API §2）：容量上限、各层额度与已用、是否锁仓。
 */
public record AllocationSnapshot(
        BigDecimal equity,
        int leverage,
        BigDecimal uCapPct,
        BigDecimal xCap,
        BigDecimal absoluteCapNotional,
        BigDecimal totalCapNotional,
        BigDecimal totalUsedNotional,
        BigDecimal totalRemainingNotional,
        Map<Layer, BigDecimal> layerCapNotional,
        Map<Layer, BigDecimal> layerUsedNotional,
        Map<Layer, BigDecimal> layerRemainingNotional,
        boolean locked,
        String lockReason) {

    public BigDecimal remainingOf(Layer layer) {
        return layerRemainingNotional.getOrDefault(layer, BigDecimal.ZERO);
    }
}
