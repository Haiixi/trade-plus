package com.tradepulse.strategy.domain;

import java.time.Instant;

import jakarta.persistence.Column;
import jakarta.persistence.EmbeddedId;
import jakarta.persistence.Entity;
import jakarta.persistence.Table;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** Read-only fact table; written by strategy runner, not Java services. */
@Entity
@Table(name = "strategy_evaluations")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class StrategyEvaluation {

    @EmbeddedId
    private StrategyEvaluationId id;

    /** 该策略最近一次真正尝试评估的 K 线开盘时间；只前进不回退。 */
    @Column(name = "last_bar_open_time", nullable = false)
    private Instant lastBarOpenTime;

    /** 该策略最近一次评估的结果：SUCCESS / ERROR / UNKNOWN（升级前既有行）。 */
    @Column(name = "last_result", nullable = false, length = 16)
    private String lastResult;

    @Column(name = "last_evaluated_at", nullable = false)
    private Instant lastEvaluatedAt;

    public StrategyEvaluation(
            StrategyEvaluationId id, Instant lastBarOpenTime, Instant lastEvaluatedAt) {
        this(id, lastBarOpenTime, "UNKNOWN", lastEvaluatedAt);
    }

    public StrategyEvaluation(
            StrategyEvaluationId id,
            Instant lastBarOpenTime,
            String lastResult,
            Instant lastEvaluatedAt) {
        this.id = id;
        this.lastBarOpenTime = lastBarOpenTime;
        this.lastResult = lastResult;
        this.lastEvaluatedAt = lastEvaluatedAt;
    }
}
