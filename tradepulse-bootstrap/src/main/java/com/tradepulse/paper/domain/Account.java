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
import org.hibernate.annotations.DynamicUpdate;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

@Entity
@DynamicUpdate
@Table(name = "accounts")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class Account {

    /** 账户类别（需求 §2.1）：OWN 自有 / CRYPTO 币圈 / A_SHARE A股（暂未开放）。 */
    public static final String CATEGORY_OWN = "OWN";
    public static final String CATEGORY_CRYPTO = "CRYPTO";
    public static final String CATEGORY_A_SHARE = "A_SHARE";

    /** 账户状态（需求 §4.3）：ACTIVE 正常 / FROZEN 冻结。 */
    public static final String STATUS_ACTIVE = "ACTIVE";
    public static final String STATUS_FROZEN = "FROZEN";

    /** 余额来源：SYSTEM 系统账本 / MANUAL 手动录入（实盘）/ EXCHANGE 交易所同步（阶段三）。 */
    public static final String BALANCE_SOURCE_SYSTEM = "SYSTEM";
    public static final String BALANCE_SOURCE_MANUAL = "MANUAL";
    public static final String BALANCE_SOURCE_EXCHANGE = "EXCHANGE";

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

    @Column(nullable = false, length = 16)
    private String category = CATEGORY_OWN;

    @Column(nullable = false, length = 16)
    private String status = STATUS_ACTIVE;

    @Column(length = 32)
    private String venue;

    @Column(name = "balance_source", nullable = false, length = 16)
    private String balanceSource = BALANCE_SOURCE_SYSTEM;

    @Column(length = 500)
    private String notes;

    @Column(name = "frozen_at")
    private Instant frozenAt;

    @Column(name = "frozen_reason", length = 255)
    private String frozenReason;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    /**
     * 账户手续费率（每边，A02）：NULL = 未设置，估算回退默认 0.0005；
     * 只用于仓位 / 资金桶的估算，不真实扣现金、不回填历史成交。
     */
    @Column(name = "fee_rate", precision = 12, scale = 8)
    private BigDecimal feeRate;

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
        // 新字段合法默认值（需求 §2.5：存量与旧调用点都是系统内模拟账本 = 自有账户）
        this.category = CATEGORY_OWN;
        this.status = STATUS_ACTIVE;
        this.balanceSource = BALANCE_SOURCE_SYSTEM;
        this.updatedAt = createdAt;
    }
}
