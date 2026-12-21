package com.tradepulse.paper.domain;

import java.math.BigDecimal;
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

@Entity
@Table(name = "fills")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class Fill {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "order_id", nullable = false)
    private Long orderId;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal quantity;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal price;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal fee;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    /** 需求 A12：成交方向 LONG | SHORT；历史成交为 NULL。 */
    @Column(length = 8)
    private String direction;

    /** 需求 A12：成交开平 OPEN | CLOSE；历史成交为 NULL。 */
    @Column(name = "position_effect", length = 8)
    private String positionEffect;

    /** 需求 A12：成交杠杆 1..10；历史成交为 NULL。 */
    @Column
    private Integer leverage;

    /** V68：交易所标识（真实成交为 DEEPCOIN）；历史成交为 NULL。 */
    @Column(length = 16)
    private String venue;

    /** V68：交易所成交编号（Deepcoin tradeId）；与 venue 组成部分唯一索引。 */
    @Column(name = "venue_trade_id", length = 64)
    private String venueTradeId;

    /** V68：手续费币种（仅支持 USDT）；历史成交为 NULL。 */
    @Column(name = "fee_ccy", length = 16)
    private String feeCcy;

    /** V68：成交张数（Deepcoin fillSz，单位=张）；历史成交为 NULL。 */
    @Column(precision = 36, scale = 18)
    private BigDecimal contracts;

    /** V68：该笔成交的已实现盈亏（仅平仓，gross PnL 不含手续费）；历史成交为 NULL。 */
    @Column(name = "realized_pnl", precision = 36, scale = 18)
    private BigDecimal realizedPnl;

    public Fill(
            Long orderId,
            BigDecimal quantity,
            BigDecimal price,
            BigDecimal fee,
            Instant createdAt) {
        this.orderId = orderId;
        this.quantity = quantity;
        this.price = price;
        this.fee = fee;
        this.createdAt = createdAt;
    }
}
