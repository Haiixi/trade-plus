package com.tradepulse.position.domain;

import java.math.BigDecimal;

/** 区域止损推导结果（设计 §5.2）。 */
public record ResolvedStop(
        BigDecimal entry,
        BigDecimal stop,
        BigDecimal buffer,
        BigDecimal zoneTop,
        BigDecimal zoneBottom,
        BigDecimal distance,
        BigDecimal distancePct,
        boolean entryOutsideZone) {
}
