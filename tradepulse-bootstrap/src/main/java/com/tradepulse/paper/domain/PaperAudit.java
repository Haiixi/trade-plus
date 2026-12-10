package com.tradepulse.paper.domain;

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
 * 模拟盘清理审计（需求 §16.6）：测试账户标记与强制删除留痕。
 *
 * <p>独立于 execution_audits：本表不引用账户 id（用 public_id 快照、无外键），
 * 账户删除后行保留，仍可回溯。
 */
@Entity
@Table(name = "paper_audits")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class PaperAudit {

    public static final String ACTION_TEST_ACCOUNT_MARK = "TEST_ACCOUNT_MARK";
    public static final String ACTION_TEST_ACCOUNT_UNMARK = "TEST_ACCOUNT_UNMARK";
    public static final String ACTION_POSITION_FORCE_DELETE = "POSITION_FORCE_DELETE";
    public static final String ACTION_ACCOUNT_FORCE_DELETE = "ACCOUNT_FORCE_DELETE";

    /** 账户管理动作（需求 §4）：冻结 / 解冻 / 金额变动 / 交易所授权更新。 */
    public static final String ACTION_FREEZE = "FREEZE";
    public static final String ACTION_UNFREEZE = "UNFREEZE";
    public static final String ACTION_CASH_DEPOSIT = "CASH_DEPOSIT";
    public static final String ACTION_CASH_WITHDRAW = "CASH_WITHDRAW";
    public static final String ACTION_CASH_RESET = "CASH_RESET";
    public static final String ACTION_AUTH_UPDATE = "AUTH_UPDATE";

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(name = "account_public_id", nullable = false)
    private UUID accountPublicId;

    @Column(name = "account_name", length = 64)
    private String accountName;

    @Column(nullable = false, length = 32)
    private String action;

    @Column(length = 1000)
    private String detail;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public static PaperAudit of(
            Long userId, UUID accountPublicId, String accountName, String action, String detail) {
        PaperAudit audit = new PaperAudit();
        audit.userId = userId;
        audit.accountPublicId = accountPublicId;
        audit.accountName = accountName;
        audit.action = action;
        audit.detail = detail;
        audit.createdAt = Instant.now();
        return audit;
    }
}
