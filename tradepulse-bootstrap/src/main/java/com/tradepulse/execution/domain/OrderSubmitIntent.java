package com.tradepulse.execution.domain;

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
 * 真实执行订单的耐久提交意图（V68）：一个 orders 行至多一条。
 * 客户单号在发外部请求之前落库；状态机由 Python 执行引擎推进，
 * Java 侧负责创建（PENDING）与本地取消，不发送任何交易所写请求。
 */
@Entity
@Table(name = "order_submit_intents")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class OrderSubmitIntent {

    public static final String STATE_PENDING = "PENDING";
    public static final String STATE_SENDING = "SENDING";
    public static final String STATE_UNKNOWN = "UNKNOWN";
    public static final String STATE_OPEN = "OPEN";
    public static final String STATE_PARTIAL = "PARTIAL";
    public static final String STATE_FILLED = "FILLED";
    public static final String STATE_CANCELED = "CANCELED";
    public static final String STATE_REJECTED = "REJECTED";
    public static final String STATE_CANCEL_PENDING = "CANCEL_PENDING";
    public static final String STATE_CANCEL_SENDING = "CANCEL_SENDING";
    public static final String STATE_BOOKING_HELD = "BOOKING_HELD";
    /** F-37 人工处置终态：本地准备提交与外部已开始提交无法判定时进入，按待核对状态处理。 */
    public static final String STATE_MANUAL_REVIEW = "MANUAL_REVIEW";

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "order_id", nullable = false, unique = true)
    private Long orderId;

    @Column(name = "client_order_id", nullable = false, unique = true, length = 20)
    private String clientOrderId;

    @Column(name = "account_id", nullable = false)
    private Long accountId;

    @Column(name = "trade_task_id")
    private Long tradeTaskId;

    @Column(name = "allocation_id")
    private Long allocationId;

    @Column(name = "connection_id", nullable = false)
    private Long connectionId;

    @Column(nullable = false, length = 16)
    private String venue;

    @Column(name = "inst_id", nullable = false, length = 32)
    private String instId;

    @Column(name = "market_instrument_id", nullable = false, length = 64)
    private String marketInstrumentId;

    @Column(nullable = false, length = 8)
    private String direction;

    @Column(name = "position_effect", nullable = false, length = 8)
    private String positionEffect;

    @Column(name = "order_type", nullable = false, length = 16)
    private String orderType;

    @Column(nullable = false)
    private Integer leverage;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal contracts;

    @Column(name = "contract_value", nullable = false, precision = 36, scale = 18)
    private BigDecimal contractValue;

    @Column(name = "planned_base_qty", nullable = false, precision = 36, scale = 18)
    private BigDecimal plannedBaseQty;

    @Column(name = "limit_price", precision = 36, scale = 18)
    private BigDecimal limitPrice;

    /** 建单准入时使用的参考价（行情标的最新收盘价）。 */
    @Column(name = "ref_price", precision = 36, scale = 18)
    private BigDecimal refPrice;

    /** 建单时估算的初始保证金（名义/杠杆）。 */
    @Column(name = "est_margin", precision = 36, scale = 18)
    private BigDecimal estMargin;

    /** 建单时的合约规格快照 JSON。 */
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "spec_json", nullable = false, columnDefinition = "jsonb")
    private String specJson;

    @Column(nullable = false, length = 24)
    private String state;

    @Column(name = "venue_order_id", length = 64)
    private String venueOrderId;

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

    @Column(name = "send_attempts", nullable = false)
    private Integer sendAttempts = 0;

    @Column(name = "last_submitted_at")
    private Instant lastSubmittedAt;

    @Column(name = "cancel_requested_at")
    private Instant cancelRequestedAt;

    @Column(name = "cancel_sent_at")
    private Instant cancelSentAt;

    @Column(name = "last_reason", length = 64)
    private String lastReason;

    @Column(name = "last_detail", columnDefinition = "text")
    private String lastDetail;

    /** 最近一次交易所原始回执 JSON；只在内部状态与对账中使用，不返回给前端。 */
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "raw_last_response", columnDefinition = "jsonb")
    private String rawLastResponse;

    /** 短期授权令牌（32 位大写 hex）；Python 发单前原子复核并消费。 */
    @Column(name = "admission_token", length = 64)
    private String admissionToken;

    @Column(name = "admission_issued_at")
    private Instant admissionIssuedAt;

    @Column(name = "admission_expires_at")
    private Instant admissionExpiresAt;

    @Column(name = "admission_consumed_at")
    private Instant admissionConsumedAt;

    @Column(name = "admission_revoked_at")
    private Instant admissionRevokedAt;

    @Column(name = "admission_revoked_reason", length = 64)
    private String admissionRevokedReason;

    /** 签发短期授权时的 gate 快照 JSON。 */
    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "admission_snapshot", columnDefinition = "jsonb")
    private String admissionSnapshot;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    /** 创建一条新的提交意图：初始状态 PENDING、累计量清零。 */
    public OrderSubmitIntent(
            Long orderId,
            String clientOrderId,
            Long accountId,
            Long tradeTaskId,
            Long allocationId,
            Long connectionId,
            String venue,
            String instId,
            String marketInstrumentId,
            String direction,
            String positionEffect,
            String orderType,
            Integer leverage,
            BigDecimal contracts,
            BigDecimal contractValue,
            BigDecimal plannedBaseQty,
            BigDecimal limitPrice,
            String specJson) {
        this.orderId = orderId;
        this.clientOrderId = clientOrderId;
        this.accountId = accountId;
        this.tradeTaskId = tradeTaskId;
        this.allocationId = allocationId;
        this.connectionId = connectionId;
        this.venue = venue;
        this.instId = instId;
        this.marketInstrumentId = marketInstrumentId;
        this.direction = direction;
        this.positionEffect = positionEffect;
        this.orderType = orderType;
        this.leverage = leverage;
        this.contracts = contracts;
        this.contractValue = contractValue;
        this.plannedBaseQty = plannedBaseQty;
        this.limitPrice = limitPrice;
        this.specJson = specJson;
        this.state = STATE_PENDING;
        this.filledContracts = BigDecimal.ZERO;
        this.feeTotal = BigDecimal.ZERO;
        this.realizedPnl = BigDecimal.ZERO;
        this.sendAttempts = 0;
        Instant now = Instant.now();
        this.createdAt = now;
        this.updatedAt = now;
    }
}
