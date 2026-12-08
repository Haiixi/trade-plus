package com.tradepulse.paper.domain;

import java.math.BigDecimal;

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
@Table(name = "positions")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class Position {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "account_id", nullable = false)
    private Long accountId;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal quantity;

    @Column(name = "avg_price", nullable = false, precision = 36, scale = 18)
    private BigDecimal avgPrice;

    @Column(name = "strategy_id")
    private Long strategyId;

    @jakarta.persistence.Column(name = "allocation_id")
    private Long allocationId;

    public Position(
            Long accountId,
            String instrumentId,
            BigDecimal quantity,
            BigDecimal avgPrice,
            Long strategyId) {
        this.accountId = accountId;
        this.instrumentId = instrumentId;
        this.quantity = quantity;
        this.avgPrice = avgPrice;
        this.strategyId = strategyId;
    }
}
