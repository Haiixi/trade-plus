package com.tradepulse.backtest.domain;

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

@Entity
@Table(name = "backtest_jobs")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class BacktestJob {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(name = "strategy_id", nullable = false)
    private Long strategyId;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    @Column(name = "interval", nullable = false, length = 16)
    private String barInterval;

    @Column(name = "start_time", nullable = false)
    private Instant startTime;

    @Column(name = "end_time", nullable = false)
    private Instant endTime;

    @Column(name = "initial_cash", nullable = false, precision = 36, scale = 18)
    private BigDecimal initialCash;

    @Column(name = "allow_gaps", nullable = false)
    private boolean allowGaps;

    @Column(name = "follow_live", nullable = false)
    private boolean followLive;

    @Column(nullable = false, length = 32)
    private String status;

    @Column(name = "params_hash", nullable = false, length = 64)
    private String paramsHash;

    @Column(name = "data_as_of")
    private Instant dataAsOf;

    @Column(name = "bar_count")
    private Integer barCount;

    @Column(name = "cursor_time")
    private Instant cursorTime;

    @Column(name = "runner_id", length = 64)
    private String runnerId;

    @Column(name = "heartbeat_at")
    private Instant heartbeatAt;

    @Column(name = "error_message", columnDefinition = "text")
    private String errorMessage;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public BacktestJob(
            UUID publicId,
            Long userId,
            Long strategyId,
            String instrumentId,
            String barInterval,
            Instant startTime,
            Instant endTime,
            BigDecimal initialCash,
            boolean allowGaps,
            boolean followLive,
            String status,
            String paramsHash,
            Instant createdAt,
            Instant updatedAt) {
        this.publicId = publicId;
        this.userId = userId;
        this.strategyId = strategyId;
        this.instrumentId = instrumentId;
        this.barInterval = barInterval;
        this.startTime = startTime;
        this.endTime = endTime;
        this.initialCash = initialCash;
        this.allowGaps = allowGaps;
        this.followLive = followLive;
        this.status = status;
        this.paramsHash = paramsHash;
        this.createdAt = createdAt;
        this.updatedAt = updatedAt;
    }
}
