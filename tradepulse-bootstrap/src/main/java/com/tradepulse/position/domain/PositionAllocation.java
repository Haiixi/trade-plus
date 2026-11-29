package com.tradepulse.position.domain;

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

/** 账户级分仓配置（设计 §5.3）。 */
@Entity
@Table(name = "position_allocations")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class PositionAllocation {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "account_id", nullable = false, unique = true)
    private Long accountId;

    @Column(name = "core_pct", nullable = false, precision = 5, scale = 2)
    private BigDecimal corePct;

    @Column(name = "satellite_pct", nullable = false, precision = 5, scale = 2)
    private BigDecimal satellitePct;

    @Column(name = "reserve_pct", nullable = false, precision = 5, scale = 2)
    private BigDecimal reservePct;

    @Column(nullable = false)
    private int leverage;

    @Column(name = "risk_tier", nullable = false, length = 16)
    private String riskTier;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public static PositionAllocation defaults(Long accountId, AllocationConfig config) {
        PositionAllocation entity = new PositionAllocation();
        entity.accountId = accountId;
        entity.apply(config);
        entity.updatedAt = Instant.now();
        return entity;
    }

    public void apply(AllocationConfig config) {
        this.corePct = config.corePct();
        this.satellitePct = config.satellitePct();
        this.reservePct = config.reservePct();
        this.leverage = config.leverage();
        this.riskTier = config.riskTier().name();
        this.updatedAt = Instant.now();
    }

    public AllocationConfig toConfig() {
        return new AllocationConfig(
                corePct,
                satellitePct,
                reservePct,
                leverage,
                RiskTier.valueOf(riskTier));
    }
}
