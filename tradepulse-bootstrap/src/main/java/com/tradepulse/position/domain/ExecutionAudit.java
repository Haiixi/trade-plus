package com.tradepulse.position.domain;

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

/** 执行审计：模式切换与自动执行留痕（设计 §9）。 */
@Entity
@Table(name = "execution_audits")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class ExecutionAudit {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "account_id", nullable = false)
    private Long accountId;

    @Column(name = "plan_id")
    private Long planId;

    @Column(nullable = false, length = 32)
    private String action;

    @Column(length = 500)
    private String detail;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public static ExecutionAudit of(Long accountId, Long planId, String action, String detail) {
        ExecutionAudit audit = new ExecutionAudit();
        audit.accountId = accountId;
        audit.planId = planId;
        audit.action = action;
        audit.detail = detail;
        audit.createdAt = Instant.now();
        return audit;
    }
}
