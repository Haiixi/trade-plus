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

import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/**
 * 影子订单（需求 §15.3 Q7）：信号到达但未真实下单（等待人工 / 自动执行被拒 / 暂不支持实盘 /
 * 长线档不自动）时的假设仓位。只做记录与假设盈亏统计，不写任何 orders / positions / accounts 数据。
 */
@Entity
@Table(name = "shadow_orders")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class ShadowOrder {

    /** 未真实下单的原因。 */
    public enum Reason {
        /** MANUAL 执行模式：计划停在 DRAFT 等待人工确认。 */
        MANUAL,
        /** 执行上下文是 LIVE：计划链路暂不支持实盘，只记录影子。 */
        LIVE_NOT_SUPPORTED,
        /** 自动执行被风控 / 限额拒绝（每个计划只尝试一次）。 */
        AUTO_REJECTED,
        /** 长线档（POSITION）不允许自动执行。 */
        POSITION_PERIOD,
        /** 仓位计划计算未通过（保存异常 / 无法确定止损），该信号不生成计划。 */
        PLAN_REJECTED
    }

    /** 影子订单状态。 */
    public enum Status {
        /** 持有中：尚未结算。 */
        OPEN,
        /** 已按后续 K 线结算（止损 / 止盈 / 持有到期）。 */
        CLOSED,
        /** 关联计划被人工确认执行，影子被真实仓位取代（不计盈亏）。 */
        REPLACED
    }

    /** 结算原因（CLOSED：STOP / TARGET / MAX_HOLDING；REPLACED：PLAN_EXECUTED）。 */
    public enum CloseReason {
        STOP,
        TARGET,
        MAX_HOLDING,
        PLAN_EXECUTED
    }

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(name = "account_id")
    private Long accountId;

    @Column(name = "strategy_id")
    private Long strategyId;

    @Column(name = "book_id")
    private Long bookId;

    /** 来源信号 id（唯一）：一个信号最多一条影子订单。 */
    @Column(name = "signal_id", nullable = false)
    private Long signalId;

    /** 关联的仓位计划（等待人工确认时）；计划被执行后本影子置 REPLACED。 */
    @Column(name = "plan_id")
    private Long planId;

    /** 归属交易 id（交易管理归因，V51；交易删除时置空，不建关联映射）。 */
    @Column(name = "trade_task_id")
    private Long tradeTaskId;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    @Column(name = "bar_interval", nullable = false, length = 16)
    private String barInterval;

    @Column(nullable = false, length = 16)
    private String period;

    /** LONG | SHORT */
    @Column(nullable = false, length = 8)
    private String side;

    @Column(name = "entry_price", nullable = false, precision = 36, scale = 18)
    private BigDecimal entryPrice;

    @Column(name = "stop_price", precision = 36, scale = 18)
    private BigDecimal stopPrice;

    @Column(name = "target_price", precision = 36, scale = 18)
    private BigDecimal targetPrice;

    /** 计划计算出的数量；无计划上下文（如 LIVE_NOT_SUPPORTED）时为空。 */
    @Column(precision = 36, scale = 18)
    private BigDecimal quantity;

    @Column(precision = 28, scale = 8)
    private BigDecimal notional;

    @Column(nullable = false, length = 32)
    private String reason;

    @Column(name = "reason_detail", length = 255)
    private String reasonDetail;

    @Column(nullable = false, length = 16)
    private String status = Status.OPEN.name();

    @Column(name = "opened_at", nullable = false)
    private Instant openedAt;

    @Column(name = "close_price", precision = 36, scale = 18)
    private BigDecimal closePrice;

    @Column(name = "closed_at")
    private Instant closedAt;

    @Column(name = "close_reason", length = 32)
    private String closeReason;

    /** 假设盈亏：(close − entry) × quantity × 方向符号；数量未知时为空。 */
    @Column(precision = 28, scale = 8)
    private BigDecimal pnl;

    /** 假设收益率（%）：(close − entry) / entry × 100 × 方向符号。 */
    @Column(name = "return_pct", precision = 18, scale = 8)
    private BigDecimal returnPct;

    public static ShadowOrder open(
            Long userId,
            Long accountId,
            Long strategyId,
            Long bookId,
            Long signalId,
            Long planId,
            String instrumentId,
            String barInterval,
            String period,
            Side side,
            BigDecimal entryPrice,
            BigDecimal stopPrice,
            BigDecimal targetPrice,
            BigDecimal quantity,
            BigDecimal notional,
            Reason reason,
            String reasonDetail) {
        ShadowOrder shadow = new ShadowOrder();
        shadow.publicId = UUID.randomUUID();
        shadow.userId = userId;
        shadow.accountId = accountId;
        shadow.strategyId = strategyId;
        shadow.bookId = bookId;
        shadow.signalId = signalId;
        shadow.planId = planId;
        shadow.instrumentId = instrumentId;
        shadow.barInterval = barInterval;
        shadow.period = period;
        shadow.side = side.name();
        shadow.entryPrice = entryPrice;
        shadow.stopPrice = stopPrice;
        shadow.targetPrice = targetPrice;
        shadow.quantity = quantity;
        shadow.notional = notional;
        shadow.reason = reason.name();
        shadow.reasonDetail = reasonDetail;
        shadow.status = Status.OPEN.name();
        shadow.openedAt = Instant.now();
        return shadow;
    }

    public Side sideEnum() {
        return Side.valueOf(side);
    }

    public Reason reasonEnum() {
        return Reason.valueOf(reason);
    }

    public Status statusEnum() {
        return Status.valueOf(status);
    }
}
