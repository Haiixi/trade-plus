package com.tradepulse.paper.domain;

import java.math.BigDecimal;
import java.time.Instant;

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

@Entity
@Table(name = "risk_rules")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class RiskRule {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "account_id", nullable = false, unique = true)
    private Long accountId;

    @Column(name = "max_order_value", precision = 36, scale = 18)
    private BigDecimal maxOrderValue;

    @Column(name = "max_position_value_per_instrument", precision = 36, scale = 18)
    private BigDecimal maxPositionValuePerInstrument;

    @Column(name = "max_total_position_value", precision = 36, scale = 18)
    private BigDecimal maxTotalPositionValue;

    @Column(name = "max_orders_per_minute", nullable = false)
    private Integer maxOrdersPerMinute;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public RiskRule(Long accountId, Instant now) {
        this.accountId = accountId;
        this.maxOrderValue = new BigDecimal("10000");
        this.maxOrdersPerMinute = 10;
        this.updatedAt = now;
    }
}
