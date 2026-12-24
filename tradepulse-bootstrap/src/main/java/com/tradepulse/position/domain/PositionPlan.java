package com.tradepulse.position.domain;

import java.math.BigDecimal;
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

    /** 计划来源：MANUAL 用户手动创建 / SIGNAL 信号自动生成（V43）。 */
    public enum Origin {
        MANUAL,
        SIGNAL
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

    /** 止损来源：ZONE | MANUAL | ATR（V54 / B19）。 */
    @Column(name = "stop_source", length = 16)
    private String stopSource;

    /** 生成计划时的权限状态快照（V56 / B32）。 */
    @Column(name = "permission_state", length = 24)
    private String permissionState;

    /** 生成计划时的权限仓位乘数快照（V56 / B32）。 */
    @Column(name = "permission_size_multiplier", precision = 9, scale = 4)
    private BigDecimal permissionSizeMultiplier;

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

    /** 来源信号 id；同一信号只允许一份计划（partial unique，V43）。 */
    @Column(name = "signal_id")
    private Long signalId;

    /** 来源策略 id（融合信号为 NULL）；执行模式解析与订单归因用。 */
    @Column(name = "strategy_id")
    private Long strategyId;

    /** 来源订阅 id（融合信号为 NULL）。 */
    @Column(name = "subscription_id")
    private Long subscriptionId;

    /** 来源融合组合 id（策略信号为 NULL）。 */
    @Column(name = "book_id")
    private Long bookId;

    @jakarta.persistence.Column(name = "allocation_id")
    private Long allocationId;

    /** 归属交易 id（交易管理归因，V51；交易删除时置空，不建关联映射）。 */
    @jakarta.persistence.Column(name = "trade_task_id")
    private Long tradeTaskId;

    /** 计划来源：MANUAL / SIGNAL。 */
    @Column(nullable = false, length = 16)
    private String origin = Origin.MANUAL.name();

    /** 生成时的执行上下文：PAPER / LIVE。 */
    @Column(name = "execution_mode", nullable = false, length = 16)
    private String executionMode = "PAPER";

    /** 自动执行已尝试时间；非空 = 不再重试（每个计划只尝试一次）。 */
    @Column(name = "auto_attempted_at")
    private Instant autoAttemptedAt;

    /**
     * R35-2 / V73：反向信号只平不开时生成、等待人工确认开新仓的草稿（结构化标记）。
     * TRUE 的计划不计入 B23 每日开仓计划上限；普通开仓计划为 FALSE。
     */
    @Column(name = "reversal_pending_confirmation", nullable = false)
    private boolean reversalPendingConfirmation = false;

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

    public Origin originEnum() {
        return Origin.valueOf(origin);
    }

    public void moveTo(Status next) {
        this.status = next.name();
        // R36-2 / F-104：反向等待确认标记只描述「停在 DRAFT」的草稿；一旦离开 DRAFT
        // （审批/执行/拒绝/过期/回退），标记即失效并清除，该计划重新计入每日上限。
        if (next != Status.DRAFT) {
            this.reversalPendingConfirmation = false;
        }
        touch();
    }

    public void touch() {
        this.updatedAt = Instant.now();
    }
}
