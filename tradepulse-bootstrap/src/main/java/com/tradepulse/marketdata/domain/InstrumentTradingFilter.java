package com.tradepulse.marketdata.domain;

import java.math.BigDecimal;
import java.time.Instant;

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

/**
 * 加密现货标的交易规则元数据（需求 A08，V57）：一个标的至多一行。
 *
 * <p>由交易所公开接口（Binance exchangeInfo / OKX public instruments）拉取后 upsert；
 * 仅用于仓位计算的最小下单量 / 数量步长 / 最小名义检查，不进入主数据表。
 */
@Entity
@Table(name = "instrument_trading_filters")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class InstrumentTradingFilter {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "instrument_id", nullable = false, unique = true, length = 64)
    private String instrumentId;

    @Column(name = "min_qty", nullable = false, precision = 36, scale = 18)
    private BigDecimal minQty;

    @Column(name = "qty_step", nullable = false, precision = 36, scale = 18)
    private BigDecimal qtyStep;

    @Column(name = "min_notional", precision = 28, scale = 8)
    private BigDecimal minNotional;

    @Column(nullable = false, length = 64)
    private String source;

    @Column(name = "synced_at", nullable = false)
    private Instant syncedAt;

    public InstrumentTradingFilter(
            String instrumentId,
            BigDecimal minQty,
            BigDecimal qtyStep,
            BigDecimal minNotional,
            String source,
            Instant syncedAt) {
        this.instrumentId = instrumentId;
        this.minQty = minQty;
        this.qtyStep = qtyStep;
        this.minNotional = minNotional;
        this.source = source;
        this.syncedAt = syncedAt;
    }
}
