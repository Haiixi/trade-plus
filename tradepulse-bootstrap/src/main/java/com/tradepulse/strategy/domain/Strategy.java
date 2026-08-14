package com.tradepulse.strategy.domain;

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
@Table(name = "strategies")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class Strategy {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(nullable = false, length = 128)
    private String name;

    @Column(name = "asset_class", nullable = false, length = 32)
    private String assetClass;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    /** Drives on_bar cadence: 1d | 1w | 1M | 1y | 1h | … */
    @Column(name = "interval", nullable = false, length = 16)
    private String barInterval;

    /** DRAFT | ACTIVE | PAUSED | ERROR */
    @Column(nullable = false, length = 32)
    private String status;

    @Column(name = "error_count", nullable = false)
    private int errorCount;

    @Column(name = "last_error", columnDefinition = "text")
    private String lastError;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "execution_json", nullable = false, columnDefinition = "jsonb")
    private Map<String, Object> executionJson;

    public Strategy(
            UUID publicId,
            Long userId,
            String name,
            String assetClass,
            String instrumentId,
            String barInterval,
            String status,
            int errorCount,
            String lastError,
            Instant createdAt,
            Instant updatedAt) {
        this.publicId = publicId;
        this.userId = userId;
        this.name = name;
        this.assetClass = assetClass;
        this.instrumentId = instrumentId;
        this.barInterval = barInterval;
        this.status = status;
        this.errorCount = errorCount;
        this.lastError = lastError;
        this.createdAt = createdAt;
        this.updatedAt = updatedAt;
    }
}
