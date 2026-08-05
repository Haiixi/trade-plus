package com.tradepulse.marketdata.domain;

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
import jakarta.persistence.UniqueConstraint;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

@Entity
@Table(
        name = "indicator_series",
        uniqueConstraints =
                @UniqueConstraint(
                        columnNames = {
                            "instrument_id",
                            "interval",
                            "indicator",
                            "params_hash",
                            "open_time"
                        }))
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class IndicatorSeries {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    /** Candle interval: 1d | 1w | 1M | 1y */
    @Column(name = "interval", nullable = false, length = 16)
    private String barInterval;

    @Column(nullable = false, length = 32)
    private String indicator;

    @Column(name = "params_hash", nullable = false, length = 64)
    private String paramsHash;

    @Column(name = "open_time", nullable = false)
    private Instant openTime;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "values_json", nullable = false, columnDefinition = "jsonb")
    private Map<String, Object> valuesJson;

    @Column(nullable = false, length = 64)
    private String source;

    @Column(name = "as_of", nullable = false)
    private Instant asOf;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public IndicatorSeries(
            String instrumentId,
            String interval,
            String indicator,
            String paramsHash,
            Instant openTime,
            Map<String, Object> valuesJson,
            String source,
            Instant asOf,
            Instant createdAt) {
        this.instrumentId = instrumentId;
        this.barInterval = interval;
        this.indicator = indicator;
        this.paramsHash = paramsHash;
        this.openTime = openTime;
        this.valuesJson = valuesJson;
        this.source = source;
        this.asOf = asOf;
        this.createdAt = createdAt;
    }
}
