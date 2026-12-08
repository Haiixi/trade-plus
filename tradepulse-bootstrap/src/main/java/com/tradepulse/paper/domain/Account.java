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
@Table(name = "accounts")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class Account {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(nullable = false, length = 16)
    private String mode;

    @Column(name = "asset_class", nullable = false, length = 32)
    private String assetClass;

    @Column(nullable = false, length = 16)
    private String currency;

    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal cash;

    @Column(nullable = false, length = 64)
    private String name = "";

    /** 需求 §16.6：测试账户标记——为 TRUE 时允许强制删除持仓、连同持仓删除账户。 */
    @Column(name = "test_account", nullable = false)
    private boolean testAccount = false;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public Account(
            UUID publicId,
            Long userId,
            String mode,
            String assetClass,
            String currency,
            BigDecimal cash,
            String name,
            Instant createdAt) {
        this.publicId = publicId;
        this.userId = userId;
        this.mode = mode;
        this.assetClass = assetClass;
        this.currency = currency;
        this.cash = cash;
        this.name = name == null ? "" : name;
        this.createdAt = createdAt;
    }
}
