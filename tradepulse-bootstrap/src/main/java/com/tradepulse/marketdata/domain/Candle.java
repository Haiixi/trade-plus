package com.tradepulse.marketdata.domain;

import java.math.BigDecimal;
import java.time.Instant;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import jakarta.persistence.UniqueConstraint;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

@Entity
@Table(
        name = "candles",
        uniqueConstraints =
                @UniqueConstraint(columnNames = {"instrument_id", "venue", "interval", "open_time"}))
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class Candle {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    @Column(nullable = false, length = 32)
    private String venue;

    /** Candle interval: 5m | 15m | 1h | 4h | 1d | 1w | 1M | 1y */
    @Column(name = "interval", nullable = false, length = 16)
    private String barInterval;

    @Column(name = "open_time", nullable = false)
    private Instant openTime;

    @Column(name = "open", nullable = false, precision = 36, scale = 18)
    private BigDecimal open;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal high;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal low;

    @Column(name = "close", nullable = false, precision = 36, scale = 18)
    private BigDecimal close;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal volume;

    @Column(nullable = false, length = 64)
    private String source;

    @Column(name = "as_of", nullable = false)
    private Instant asOf;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public Candle(
            String instrumentId,
            String venue,
            String interval,
            Instant openTime,
            BigDecimal open,
            BigDecimal high,
            BigDecimal low,
            BigDecimal close,
            BigDecimal volume,
            String source,
            Instant asOf,
            Instant createdAt) {
        this.instrumentId = instrumentId;
        this.venue = venue;
        this.barInterval = interval;
        this.openTime = openTime;
        this.open = open;
        this.high = high;
        this.low = low;
        this.close = close;
        this.volume = volume;
        this.source = source;
        this.asOf = asOf;
        this.createdAt = createdAt;
    }
}
