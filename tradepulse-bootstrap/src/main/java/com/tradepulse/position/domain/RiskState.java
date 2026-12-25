package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** 账户级风控状态：熔断、冷静期与权益跟踪（设计 §6）。 */
@Entity
@Table(name = "risk_states")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class RiskState {

    @Id
    @Column(name = "account_id")
    private Long accountId;

    @Column(name = "kill_triggered_at")
    private Instant killTriggeredAt;

    @Column(name = "kill_reason", length = 500)
    private String killReason;

    @Column(name = "cooldown_until")
    private Instant cooldownUntil;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    /** 权益峰值：最大回撤的水位线；人工 RESET（确认恢复）时重置为当前权益。 */
    @Column(name = "peak_equity", precision = 36, scale = 18)
    private BigDecimal peakEquity;

    /** 权益峰值出现时间。 */
    @Column(name = "peak_at")
    private Instant peakAt;

    /** 当日（UTC）首次观察到的权益：日亏损基线；人工 RESET 时重置为当前权益。 */
    @Column(name = "day_start_equity", precision = 36, scale = 18)
    private BigDecimal dayStartEquity;

    /** day_start_equity 所属的自然日（UTC）。 */
    @Column(name = "equity_day")
    private LocalDate equityDay;

    /** 连亏计数起点：只统计此后的平仓记录；人工 RESET 时置为当前时间。 */
    @Column(name = "streak_reset_at")
    private Instant streakResetAt;

    /** 上次观察到的风险等级（本批只写入，供后续监控使用）。 */
    @Column(name = "last_risk_tier", length = 16)
    private String lastRiskTier;

    public static RiskState initial(Long accountId) {
        RiskState state = new RiskState();
        state.accountId = accountId;
        state.updatedAt = Instant.now();
        return state;
    }

    public boolean killed() {
        return killTriggeredAt != null;
    }
}
