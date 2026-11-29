package com.tradepulse.position.domain;

import java.math.BigDecimal;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** 单项限额：键在低/中/高三档的阈值与超限动作。 */
@Entity
@Table(name = "risk_limit_items")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class RiskLimitItem {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "limit_id", nullable = false)
    private Long limitId;

    @Column(name = "limit_key", nullable = false, length = 64)
    private String limitKey;

    @Column(name = "low_value", nullable = false, precision = 18, scale = 6)
    private BigDecimal lowValue;

    @Column(name = "medium_value", nullable = false, precision = 18, scale = 6)
    private BigDecimal mediumValue;

    @Column(name = "high_value", nullable = false, precision = 18, scale = 6)
    private BigDecimal highValue;

    @Column(nullable = false, length = 24)
    private String action;

    public static RiskLimitItem of(Long limitId, String key, TieredLimit limit) {
        RiskLimitItem item = new RiskLimitItem();
        item.limitId = limitId;
        item.limitKey = key;
        item.lowValue = limit.low();
        item.mediumValue = limit.medium();
        item.highValue = limit.high();
        item.action = limit.action();
        return item;
    }

    public TieredLimit toLimit() {
        return new TieredLimit(lowValue, mediumValue, highValue, action);
    }
}
