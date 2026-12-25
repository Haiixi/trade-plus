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

    /** 属主用户 id；平台内置策略为 NULL（isPlatform=TRUE）。 */
    @Column(name = "user_id")
    private Long userId;

    /** TRUE = 平台内置策略（所有用户可读，只读，不进订阅执行）。 */
    @Column(name = "is_platform", nullable = false)
    private boolean platform;

    /** 平台内置策略稳定键（SUPERTREND_SPECIAL_PATTERNS），非平台策略为 NULL。 */
    @Column(name = "builtin_key", length = 64)
    private String builtinKey;

    @Column(nullable = false, length = 128)
    private String name;

    @Column(name = "asset_class", nullable = false, length = 32)
    private String assetClass;

    @Column(name = "instrument_id", length = 64)
    private String instrumentId;

    /** Legacy display only; on_bar cadence lives on strategy_subscriptions. */
    @Column(name = "interval", length = 16)
    private String barInterval;

    /** 策略角色（V57 / B34）：TREND / STRUCTURE / TREND_STRUCTURE。 */
    @Column(name = "strategy_role", length = 24)
    private String strategyRole;

    /** 多周期策略组（V57 / B35）。 */
    @Column(name = "strategy_group", length = 64)
    private String strategyGroup;

    /** 组内周期角色（V57 / B35）：EXECUTION / MTF / HTF。 */
    @Column(name = "timeframe_role", length = 16)
    private String timeframeRole;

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

    /** 平台内置策略构造（user_id = NULL，isPlatform = TRUE）。 */
    public Strategy(
            UUID publicId,
            String builtinKey,
            String name,
            String assetClass,
            String status,
            Instant createdAt,
            Instant updatedAt) {
        this.publicId = publicId;
        this.userId = null;
        this.platform = true;
        this.builtinKey = builtinKey;
        this.name = name;
        this.assetClass = assetClass;
        this.instrumentId = null;
        this.barInterval = null;
        this.status = status;
        this.errorCount = 0;
        this.lastError = null;
        this.createdAt = createdAt;
        this.updatedAt = updatedAt;
    }
}
