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

    /** 需求 A12：LONG | SHORT。按设计文档的规划假设，旧持仓一律视为多头。 */
    @Column(nullable = false, length = 8)
    private String direction = "LONG";

    /** 需求 A12：杠杆 1..10；旧持仓默认 1。 */
    @Column(nullable = false)
    private Integer leverage = 1;

    /** 需求 A12：该持仓占用的保证金；旧持仓回填为数量×均价。 */
    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal margin = BigDecimal.ZERO;

    /** 需求 A12：强平价；NULL = 尚未计算。 */
    @Column(name = "liquidation_price", precision = 36, scale = 18)
    private BigDecimal liquidationPrice;

    /**
     * 归属交易 id（V66，D3「仅本交易」）：NULL = 归属未定（升级前存量行，或由无交易归属的订单形成）。
     * 不得按资金桶 / 策略 / 订阅 / 历史订单回填。
     */
    @Column(name = "trade_task_id")
    private Long tradeTaskId;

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
