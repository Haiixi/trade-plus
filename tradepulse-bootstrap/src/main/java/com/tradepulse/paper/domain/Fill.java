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
