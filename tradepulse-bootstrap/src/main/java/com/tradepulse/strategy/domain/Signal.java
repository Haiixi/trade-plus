package com.tradepulse.strategy.domain;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Map;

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

/** Read-only fact table; written by strategy runner, not Java services. */
@Entity
@Table(name = "signals")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class Signal {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "strategy_id")
    private Long strategyId;

    @Column(name = "book_id")
    private Long bookId;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    @Column(name = "interval", nullable = false, length = 16)
    private String barInterval;

    /** BUY | SELL */
    @Column(nullable = false, length = 16)
    private String side;

    @Column(precision = 18, scale = 8)
    private BigDecimal strength;

    @Column(name = "bar_time", nullable = false)
    private Instant barTime;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(columnDefinition = "jsonb")
    private Map<String, Object> payload;

    @Column(name = "runner_id", length = 64)
    private String runnerId;

    /** 产生该信号的订阅；旧行可为 NULL（V22）。 */
    @Column(name = "subscription_id")
    private Long subscriptionId;

    /** 产生信号时引用的区域（V54）；payload.zone_id 为区域 public_id。 */
    @Column(name = "zone_id")
    private Long zoneId;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    /** 测试 / 信号消费方构造（写入方仍是 Python runner，不经此路径）。 */
    public Signal(
            Long strategyId,
            Long bookId,
            Long subscriptionId,
            String instrumentId,
            String barInterval,
            String side,
            BigDecimal strength,
            Instant barTime,
            Map<String, Object> payload,
            String runnerId,
            Instant createdAt) {
        this.strategyId = strategyId;
        this.bookId = bookId;
        this.subscriptionId = subscriptionId;
        this.instrumentId = instrumentId;
        this.barInterval = barInterval;
        this.side = side;
        this.strength = strength;
        this.barTime = barTime;
        this.payload = payload;
        this.runnerId = runnerId;
        this.createdAt = createdAt;
    }
}
