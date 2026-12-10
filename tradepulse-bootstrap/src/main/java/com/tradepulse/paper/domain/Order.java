package com.tradepulse.paper.domain;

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

@Entity
@Table(name = "orders")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class Order {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "account_id", nullable = false)
    private Long accountId;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    @Column(nullable = false, length = 16)
    private String side;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal quantity;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal price;

    @Column(name = "order_type", nullable = false, length = 16)
    private String orderType = "MARKET";

    @Column(name = "limit_price", precision = 36, scale = 18)
    private BigDecimal limitPrice;

    @Column(nullable = false, length = 32)
    private String status;

    @Column(nullable = false, length = 16)
    private String mode;

    /**
     * 需求 §6.1 第 4 条：TRUE = 由 auto-execute（AUTO / AUTO_LIMITED）自动下单，
     * 便于事后追责与复盘；人工确认执行与直接下单为 FALSE。
     */
    @Column(name = "auto_executed", nullable = false)
    private boolean autoExecuted = false;

    @Column(name = "strategy_id")
    private Long strategyId;

    @Column(name = "book_id")
    private Long bookId;

    @Column(name = "client_order_id", nullable = false, unique = true, length = 64)
    private String clientOrderId;

    @Column(name = "connection_id")
    private Long connectionId;

    @jakarta.persistence.Column(name = "allocation_id")
    private Long allocationId;

    /** 归属交易 id（交易管理归因，V51；交易删除时置空，不建关联映射）。 */
    @jakarta.persistence.Column(name = "trade_task_id")
    private Long tradeTaskId;

    @Column(name = "venue_order_id", length = 64)
    private String venueOrderId;

    @Column(length = 32)
    private String venue;

    @Column(name = "reject_reason", columnDefinition = "text")
    private String rejectReason;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public Order(
            UUID publicId,
            Long accountId,
            String instrumentId,
            String side,
            BigDecimal quantity,
            BigDecimal price,
            String status,
            String mode,
            String clientOrderId,
            Instant createdAt,
            Instant updatedAt) {
        this.publicId = publicId;
        this.accountId = accountId;
        this.instrumentId = instrumentId;
        this.side = side;
        this.quantity = quantity;
        this.price = price;
        this.status = status;
        this.mode = mode;
        this.clientOrderId = clientOrderId;
        this.createdAt = createdAt;
        this.updatedAt = updatedAt;
    }
}
