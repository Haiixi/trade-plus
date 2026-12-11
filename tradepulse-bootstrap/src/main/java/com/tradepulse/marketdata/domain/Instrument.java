package com.tradepulse.marketdata.domain;

import java.time.Instant;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.EnumType;
import jakarta.persistence.Enumerated;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

@Entity
@Table(name = "instruments")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class Instrument {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "instrument_id", nullable = false, unique = true, length = 64)
    private String instrumentId;

    @Enumerated(EnumType.STRING)
    @Column(name = "asset_class", nullable = false, length = 32)
    private AssetClass assetClass;

    @Column(nullable = false, length = 32)
    private String venue;

    @Column(nullable = false, length = 64)
    private String symbol;

    @Column(nullable = false, length = 128)
    private String name;

    @Column(name = "base_currency", length = 32)
    private String baseCurrency;

    @Column(name = "quote_currency", length = 32)
    private String quoteCurrency;

    @Column(name = "product_type", nullable = false, length = 32)
    private String productType;

    @Column(nullable = false, length = 32)
    private String status;

    /** B14：最小价格变动单位（V55），由行情同步/内部接口回填。 */
    @Column(name = "tick_size", precision = 28, scale = 10)
    private java.math.BigDecimal tickSize;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public Instrument(
            String instrumentId,
            AssetClass assetClass,
            String venue,
            String symbol,
            String name,
            String baseCurrency,
            String quoteCurrency,
            String productType,
            String status,
            Instant createdAt,
            Instant updatedAt) {
        this.instrumentId = instrumentId;
        this.assetClass = assetClass;
        this.venue = venue;
        this.symbol = symbol;
        this.name = name;
        this.baseCurrency = baseCurrency;
        this.quoteCurrency = quoteCurrency;
        this.productType = productType;
        this.status = status;
        this.createdAt = createdAt;
        this.updatedAt = updatedAt;
    }
}
