package com.tradepulse.zone.domain;

import java.math.BigDecimal;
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

/** SMC 区域事实（B06）；由 Python 共享纯函数计算并幂等落库。 */
@Entity
@Table(name = "zones")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class Zone {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    @Column(name = "interval", nullable = false, length = 16)
    private String barInterval;

    @Column(name = "zone_type", nullable = false, length = 24)
    private String zoneType;

    @Column(nullable = false, length = 8)
    private String direction;

    @Column(nullable = false, precision = 28, scale = 10)
    private BigDecimal top;

    @Column(nullable = false, precision = 28, scale = 10)
    private BigDecimal bottom;

    @Column(name = "anchor_time", nullable = false)
    private Instant anchorTime;

    @Column(name = "confirmed_at", nullable = false)
    private Instant confirmedAt;

    @Column(nullable = false, length = 16)
    private String status;

    @Column(nullable = false, length = 24)
    private String source = "SMC";

    @Column(precision = 10, scale = 6)
    private BigDecimal strength;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(nullable = false, columnDefinition = "jsonb")
    private Map<String, Object> meta;

    @Column(name = "anchor_index")
    private Integer anchorIndex;

    @Column(name = "confirm_index")
    private Integer confirmIndex;

    @Column(name = "expires_at")
    private Instant expiresAt;

    @Column(name = "invalidated_at")
    private Instant invalidatedAt;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public static Zone create(UUID publicId, String instrumentId, String interval) {
        Zone zone = new Zone();
        zone.publicId = publicId;
        zone.instrumentId = instrumentId;
        zone.barInterval = interval;
        zone.meta = Map.of();
        zone.createdAt = Instant.now();
        zone.updatedAt = zone.createdAt;
        return zone;
    }

    public void touch() {
        this.updatedAt = Instant.now();
    }
}
