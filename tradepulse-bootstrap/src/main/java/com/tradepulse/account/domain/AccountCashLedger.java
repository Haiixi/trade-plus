package com.tradepulse.account.domain;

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

/**
 * 账户资金流水（需求 §4.4）：入金 / 出金 / 重置 / 期初，每笔记变动额与变动后余额。
 *
 * <p>type 取值见迁移 V50：OPENING 迁移期初 / INITIAL 创建期初 / DEPOSIT 入金 /
 * WITHDRAW 出金 / RESET 重置。
 */
@Entity
@Table(name = "account_cash_ledger")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class AccountCashLedger {

    public static final String TYPE_OPENING = "OPENING";
    public static final String TYPE_INITIAL = "INITIAL";
    public static final String TYPE_DEPOSIT = "DEPOSIT";
    public static final String TYPE_WITHDRAW = "WITHDRAW";
    public static final String TYPE_RESET = "RESET";

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "account_id", nullable = false)
    private Long accountId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(nullable = false, length = 16)
    private String type;

    /** 带符号的变动额；RESET 为新余额减旧余额。 */
    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal amount;

    @Column(name = "balance_after", nullable = false, precision = 36, scale = 18)
    private BigDecimal balanceAfter;

    @Column(length = 255)
    private String note;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public AccountCashLedger(
            Long accountId,
            Long userId,
            String type,
            BigDecimal amount,
            BigDecimal balanceAfter,
            String note,
            Instant createdAt) {
        this.accountId = accountId;
        this.userId = userId;
        this.type = type;
        this.amount = amount;
        this.balanceAfter = balanceAfter;
        this.note = note;
        this.createdAt = createdAt;
    }
}
