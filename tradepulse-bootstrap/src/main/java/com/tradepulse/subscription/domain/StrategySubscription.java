package com.tradepulse.subscription.domain;

import java.time.Instant;
import java.util.Map;
import java.util.UUID;

import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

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
@Table(name = "strategy_subscriptions")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class StrategySubscription {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "strategy_id", nullable = false)
    private Long strategyId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    @Column(name = "interval", nullable = false, length = 16)
    private String barInterval;

    /** ACTIVE | PAUSED */
    @Column(nullable = false, length = 32)
    private String status;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "execution_json", nullable = false, columnDefinition = "jsonb")
    private Map<String, Object> executionJson;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public StrategySubscription(
            UUID publicId,
            Long strategyId,
            Long userId,
            String instrumentId,
            String barInterval,
            String status,
            Map<String, Object> executionJson,
            Instant createdAt,
            Instant updatedAt) {
        this.publicId = publicId;
        this.strategyId = strategyId;
        this.userId = userId;
        this.instrumentId = instrumentId;
        this.barInterval = barInterval;
        this.status = status;
        this.executionJson = executionJson;
        this.createdAt = createdAt;
        this.updatedAt = updatedAt;
    }
}
