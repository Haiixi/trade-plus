package com.tradepulse.position.domain;

import java.time.Instant;
import java.util.UUID;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** 仓位计划：计算快照 + 审批/执行状态（设计 API §1）。 */
@Entity
@Table(name = "position_plans")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class PositionPlan {

    public enum Status {
        DRAFT,
        APPROVED,
        EXECUTED,
        EXPIRED,
        REJECTED
    }

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(name = "account_id", nullable = false)
    private Long accountId;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    @Column(name = "stop_mode", nullable = false, length = 16)
    private String stopMode;

    @Column(name = "stop_trigger_mode", length = 24)
    private String stopTriggerMode;

    @Column(name = "zone_public_id")
    private UUID zonePublicId;

    /** 输入/计算/校验快照（JSONB）。 */
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(nullable = false, columnDefinition = "jsonb")
    private String input;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(nullable = false, columnDefinition = "jsonb")
    private String computed;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(nullable = false, columnDefinition = "jsonb")
    private String verdict;

    @Column(nullable = false, length = 16)
    private String status;

    @Column(name = "order_token", length = 64)
    private String orderToken;

    @Column(name = "order_public_id")
    private UUID orderPublicId;

    @Column(length = 500)
    private String note;

    /** 审批人用户 id；autoExecute 升级审批时为触发用户。 */
    @Column(name = "approved_by")
    private Long approvedBy;

    /** 审批时间：TTL 过期由此起算。 */
    @Column(name = "approved_at")
    private Instant approvedAt;

    /** 执行备注：订单被拒 / 取消回退为待执行时的原因记录。 */
    @Column(name = "execution_note", length = 500)
    private String executionNote;

    @Column(name = "expires_at")
    private Instant expiresAt;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public static PositionPlan draft(
            Long userId,
            Long accountId,
            String instrumentId,
            String stopMode,
            String input,
            String computed,
            String verdict) {
        PositionPlan plan = new PositionPlan();
        plan.publicId = UUID.randomUUID();
        plan.userId = userId;
        plan.accountId = accountId;
        plan.instrumentId = instrumentId;
        plan.stopMode = stopMode;
        plan.input = input;
        plan.computed = computed;
        plan.verdict = verdict;
        plan.status = Status.DRAFT.name();
        plan.createdAt = Instant.now();
        plan.updatedAt = plan.createdAt;
        return plan;
    }

    public Status statusEnum() {
        return Status.valueOf(status);
    }

    public void moveTo(Status next) {
        this.status = next.name();
        touch();
    }

    public void touch() {
        this.updatedAt = Instant.now();
    }
}
