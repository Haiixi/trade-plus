package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** 风控快照：预检/下单时的账户状态留痕（设计 §6）。 */
@Entity
@Table(name = "risk_snapshots")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class RiskSnapshot {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "account_id", nullable = false)
    private Long accountId;

    @Column(name = "order_id")
    private Long orderId;

    @Column(name = "position_id")
    private Long positionId;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal equity;

    @Column(name = "margin_usage_pct", precision = 9, scale = 4)
    private BigDecimal marginUsagePct;

    @Column(name = "exposure_multiple", precision = 18, scale = 6)
    private BigDecimal exposureMultiple;

    @Column(name = "risk_pct", precision = 9, scale = 4)
    private BigDecimal riskPct;

    @Column(name = "risk_tier", length = 16)
    private String riskTier;

    @Column(name = "zone_public_id")
    private UUID zonePublicId;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(nullable = false, columnDefinition = "jsonb")
    private String payload;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public static RiskSnapshot of(Long accountId, BigDecimal equity, String payload) {
        RiskSnapshot snapshot = new RiskSnapshot();
        snapshot.accountId = accountId;
        snapshot.equity = equity;
        snapshot.payload = payload;
        snapshot.createdAt = Instant.now();
        return snapshot;
    }
}
