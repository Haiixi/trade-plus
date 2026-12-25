package com.tradepulse.position.domain;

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

/** 执行模式配置：账户 × 策略 × 标的（设计 §9）。 */
@Entity
@Table(name = "execution_modes")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class ExecutionMode {

    public enum Mode {
        MANUAL,
        AUTO,
        AUTO_LIMITED
    }

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "account_id", nullable = false)
    private Long accountId;

    @Column(name = "strategy_id")
    private Long strategyId;

    @Column(name = "instrument_id", length = 64)
    private String instrumentId;

    @Column(nullable = false, length = 24)
    private String mode;

    @Column(name = "max_notional_per_order", precision = 36, scale = 18)
    private BigDecimal maxNotionalPerOrder;

    @Column(name = "max_auto_orders_per_day", nullable = false)
    private int maxAutoOrdersPerDay;

    @Column(name = "acknowledged_risk", nullable = false)
    private boolean acknowledgedRisk;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public static ExecutionMode of(Long accountId, Long strategyId, String instrumentId) {
        ExecutionMode entity = new ExecutionMode();
        entity.accountId = accountId;
        entity.strategyId = strategyId;
        entity.instrumentId = instrumentId;
        entity.mode = Mode.MANUAL.name();
        entity.maxAutoOrdersPerDay = 3;
        entity.acknowledgedRisk = false;
        entity.updatedAt = Instant.now();
        return entity;
    }

    public Mode modeEnum() {
        return Mode.valueOf(mode);
    }

    public int specificity() {
        int score = 0;
        if (strategyId != null) {
            score += 2;
        }
        if (instrumentId != null && !instrumentId.isBlank()) {
            score += 1;
        }
        return score;
    }
}
