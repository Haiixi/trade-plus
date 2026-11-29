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

/** 账户级风控状态：熔断与冷静期（设计 §6）。 */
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
