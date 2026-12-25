package com.tradepulse.position.domain;

import java.time.Instant;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** 标的级时段/流动性闸门配置。 */
@Entity
@Table(name = "instrument_gates")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class InstrumentGate {

    @Id
    @Column(name = "instrument_id", length = 64)
    private String instrumentId;

    @Column(name = "trading_windows", nullable = false, length = 200)
    private String tradingWindows;

    @Column(name = "liquidity_enforced", nullable = false)
    private boolean liquidityEnforced;

    @Column(name = "min_turnover_ratio", nullable = false, precision = 18, scale = 6)
    private java.math.BigDecimal minTurnoverRatio;

    @Column(name = "max_spread_ratio", nullable = false, precision = 18, scale = 6)
    private java.math.BigDecimal maxSpreadRatio;

    @Column(name = "min_depth_multiple", nullable = false, precision = 18, scale = 6)
    private java.math.BigDecimal minDepthMultiple;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public static InstrumentGate of(String instrumentId) {
        InstrumentGate gate = new InstrumentGate();
        gate.instrumentId = instrumentId;
        gate.tradingWindows = "";
        gate.liquidityEnforced = false;
        gate.minTurnoverRatio = new java.math.BigDecimal("0.3");
        gate.maxSpreadRatio = new java.math.BigDecimal("3.0");
        gate.minDepthMultiple = new java.math.BigDecimal("3.0");
        gate.updatedAt = Instant.now();
        return gate;
    }

    public GateEvaluator.Gate toDomain() {
        return new GateEvaluator.Gate(true, tradingWindows, liquidityEnforced);
    }
}
