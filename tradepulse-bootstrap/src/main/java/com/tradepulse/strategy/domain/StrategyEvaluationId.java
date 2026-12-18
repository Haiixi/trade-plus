package com.tradepulse.strategy.domain;

import java.io.Serializable;

import jakarta.persistence.Column;
import jakarta.persistence.Embeddable;
import lombok.AllArgsConstructor;
import lombok.EqualsAndHashCode;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** 按策略评估事实的复合主键：策略 × 标的 × 周期。 */
@Embeddable
@Getter
@Setter
@NoArgsConstructor
@AllArgsConstructor
@EqualsAndHashCode
public class StrategyEvaluationId implements Serializable {

    private static final long serialVersionUID = 1L;

    @Column(name = "strategy_id", nullable = false)
    private Long strategyId;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    @Column(name = "interval", nullable = false, length = 16)
    private String interval;
}
