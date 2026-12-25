package com.tradepulse.protection.domain;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Set;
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
 * 持仓保护（R28）：真实开仓订单所在同一事务登记，由 Python 保护执行器挂止损/止盈触发单。
 * 表结构见 V71__position_protection.sql；状态机与 Python 侧共用。
 */
@Entity
@Table(name = "position_protections")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PUBLIC)
public class PositionProtection {

    public static final String STATUS_PENDING = "PENDING";
    public static final String STATUS_ATTACHING = "ATTACHING";
    public static final String STATUS_ATTACHED = "ATTACHED";
    public static final String STATUS_TRIGGERED = "TRIGGERED";
    public static final String STATUS_RETRY_WAIT = "RETRY_WAIT";
    public static final String STATUS_RETRY_EXHAUSTED = "RETRY_EXHAUSTED";
    public static final String STATUS_FALLBACK_CLOSE = "FALLBACK_CLOSE";
    public static final String STATUS_MANUAL_REVIEW = "MANUAL_REVIEW";
    public static final String STATUS_ALERT_ONLY = "ALERT_ONLY";
    public static final String STATUS_CLOSED = "CLOSED";
    public static final String STATUS_VOIDED = "VOIDED";

    public static final String FALLBACK_MODE_FULL_CLOSE = "FULL_CLOSE";
    public static final String FALLBACK_MODE_ALERT_ONLY = "ALERT_ONLY";

    public static final String DIRECTION_LONG = "LONG";
    public static final String DIRECTION_SHORT = "SHORT";

    public static final Set<String> TERMINAL_STATUSES = Set.of(STATUS_CLOSED, STATUS_VOIDED);
    public static final Set<String> REARMABLE_STATUSES =
            Set.of(STATUS_MANUAL_REVIEW, STATUS_ALERT_ONLY, STATUS_RETRY_EXHAUSTED);

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "account_id", nullable = false)
    private Long accountId;

    @Column(name = "trade_task_id", nullable = false)
    private Long tradeTaskId;

    @Column(name = "allocation_id")
    private Long allocationId;

    @Column(name = "entry_order_id", nullable = false, unique = true)
    private Long entryOrderId;

    @Column(name = "connection_id", nullable = false)
    private Long connectionId;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    @Column(name = "inst_id", nullable = false, length = 32)
    private String instId;

    @Column(nullable = false, length = 16)
    private String venue = "DEEPCOIN";

    @Column(nullable = false, length = 8)
    private String direction;

    @Column(name = "entry_price", nullable = false, precision = 36, scale = 18)
    private BigDecimal entryPrice;

    @Column(name = "stop_price", precision = 36, scale = 18)
    private BigDecimal stopPrice;

    @Column(name = "take_profit_price", precision = 36, scale = 18)
    private BigDecimal takeProfitPrice;

    @Column(name = "planned_quantity", nullable = false, precision = 36, scale = 18)
    private BigDecimal plannedQuantity;

    @Column(precision = 36, scale = 18)
    private BigDecimal contracts;

    @Column(name = "contract_value", precision = 36, scale = 18)
    private BigDecimal contractValue;

    @Column(nullable = false)
    private Integer leverage;

    @Column(nullable = false, length = 24)
    private String status;

    @Column(name = "fallback_mode", nullable = false, length = 16)
    private String fallbackMode = FALLBACK_MODE_FULL_CLOSE;

    @Column(name = "retry_count", nullable = false)
    private Integer retryCount = 0;

    @Column(name = "max_retries", nullable = false)
    private Integer maxRetries = 3;

    @Column(name = "next_retry_at")
    private Instant nextRetryAt;

    @Column(name = "naked_since")
    private Instant nakedSince;

    @Column(name = "last_naked_alert_at")
    private Instant lastNakedAlertAt;

    @Column(name = "cancel_requested_at")
    private Instant cancelRequestedAt;

    @Column(name = "fallback_order_id")
    private Long fallbackOrderId;

    @Column(name = "fallback_requested_at")
    private Instant fallbackRequestedAt;

    @Column(name = "closed_at")
    private Instant closedAt;

    @Column(name = "last_error", length = 64)
    private String lastError;

    @Column(name = "last_detail", columnDefinition = "text")
    private String lastDetail;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;
}
