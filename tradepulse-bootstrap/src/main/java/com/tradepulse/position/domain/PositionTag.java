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
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** 持仓的分仓标签（设计 §5.3 / §4.11.7 账本）。 */
@Entity
@Table(name = "position_tags")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class PositionTag {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "position_id", nullable = false, unique = true)
    private Long positionId;

    @Column(nullable = false, length = 16)
    private String layer;

    @Column(name = "strategy_role", length = 16)
    private String strategyRole;

    @Column(length = 16)
    private String period;

    @Column(name = "zone_public_id")
    private UUID zonePublicId;

    @Column(name = "permission_state", length = 32)
    private String permissionState;

    @Column(name = "risk_amount", precision = 36, scale = 18)
    private BigDecimal riskAmount;

    @Column(name = "risk_pct", precision = 9, scale = 4)
    private BigDecimal riskPct;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public Layer layerEnum() {
        return Layer.parse(layer);
    }

    public static PositionTag of(Long positionId, Layer layer) {
        PositionTag tag = new PositionTag();
        tag.positionId = positionId;
        tag.layer = layer.name();
        tag.createdAt = Instant.now();
        return tag;
    }
}
