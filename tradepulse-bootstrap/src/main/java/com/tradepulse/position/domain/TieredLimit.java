package com.tradepulse.position.domain;

import java.math.BigDecimal;

/** 某一限额在低/中/高三档的阈值与超限动作（设计 §6 限额矩阵）。 */
public record TieredLimit(BigDecimal low, BigDecimal medium, BigDecimal high, String action) {

    public BigDecimal forTier(RiskTier tier) {
        return switch (tier) {
            case LOW -> low;
            case MEDIUM -> medium;
            case HIGH -> high;
        };
    }

    public static TieredLimit of(String low, String medium, String high, String action) {
        return new TieredLimit(
                new BigDecimal(low), new BigDecimal(medium), new BigDecimal(high), action);
    }
}
