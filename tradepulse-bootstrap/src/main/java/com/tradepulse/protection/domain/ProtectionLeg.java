package com.tradepulse.protection.domain;

import java.math.BigDecimal;
import java.time.Instant;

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

/**
 * 保护腿（R28）：一个保护下同一类型（STOP_LOSS / TAKE_PROFIT）每代次一条。
 * Python 执行器驱动状态机，Java 侧只读展示与记录动作。
 */
@Entity
@Table(name = "protection_legs")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PUBLIC)
public class ProtectionLeg {

    public static final String LEG_TYPE_STOP_LOSS = "STOP_LOSS";
    public static final String LEG_TYPE_TAKE_PROFIT = "TAKE_PROFIT";

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "protection_id", nullable = false)
    private Long protectionId;

    @Column(name = "leg_type", nullable = false, length = 16)
    private String legType;

    @Column(name = "attempt_no", nullable = false)
    private Integer attemptNo;

    @Column(name = "client_order_id", nullable = false, unique = true, length = 20)
    private String clientOrderId;

    @Column(name = "order_id", unique = true)
    private Long orderId;

    @Column(name = "venue_order_id", length = 64)
    private String venueOrderId;

    @Column(name = "trigger_price", nullable = false, precision = 36, scale = 18)
    private BigDecimal triggerPrice;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal contracts;

    @Column(name = "base_quantity", nullable = false, precision = 36, scale = 18)
    private BigDecimal baseQuantity;

    @Column(nullable = false, length = 8)
    private String side;

    @Column(name = "pos_side", nullable = false, length = 8)
    private String posSide;

    @Column(nullable = false, length = 16)
    private String status;

    @Column(name = "filled_contracts", nullable = false, precision = 36, scale = 18)
    private BigDecimal filledContracts = BigDecimal.ZERO;

    @Column(name = "avg_fill_px", precision = 36, scale = 18)
    private BigDecimal avgFillPx;

    @Column(name = "fee_total", nullable = false, precision = 36, scale = 18)
    private BigDecimal feeTotal = BigDecimal.ZERO;

    @Column(name = "fee_ccy", length = 16)
    private String feeCcy;

    @Column(name = "realized_pnl", nullable = false, precision = 36, scale = 18)
    private BigDecimal realizedPnl = BigDecimal.ZERO;

    @Column(name = "error_code", length = 64)
    private String errorCode;

    @Column(name = "last_error", columnDefinition = "text")
    private String lastError;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "raw_last_response", columnDefinition = "jsonb")
    private String rawLastResponse;

    @Column(name = "submitted_at")
    private Instant submittedAt;

    @Column(name = "opened_at")
    private Instant openedAt;

    @Column(name = "triggered_at")
    private Instant triggeredAt;

    @Column(name = "filled_at")
    private Instant filledAt;

    @Column(name = "cancelled_at")
    private Instant cancelledAt;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;
}
