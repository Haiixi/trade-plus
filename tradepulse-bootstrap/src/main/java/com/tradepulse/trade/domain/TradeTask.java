package com.tradepulse.trade.domain;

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

/**
 * 交易（需求 §5.2）：让一个策略在一个账户上、对一个标的、按一个周期自动运行的配置单元。
 * 保存后默认未开启；开启时把订阅执行配置、资金桶、执行模式一次写好（TradeTaskService 编排），
 * 关闭时复位。运行状况（暂停原因等）读取时推导（TradeTaskStatusResolver），不落库。
 */
@Entity
@Table(name = "trade_tasks")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class TradeTask {

    public static final String ORIGIN_MANUAL = "MANUAL";
    public static final String ORIGIN_IMPORTED = "IMPORTED";

    /** 执行方式：AUTO 自动执行 | MANUAL 人工确认。 */
    public static final String MODE_AUTO = "AUTO";
    public static final String MODE_MANUAL = "MANUAL";

    /** 真实执行意图（V67）：SHADOW 影子（不发真实订单）| REAL 真实执行（需绑定执行连接）。 */
    public static final String EXECUTION_CHANNEL_SHADOW = "SHADOW";
    public static final String EXECUTION_CHANNEL_REAL = "REAL";

    /** 暂停原因代码（suspended_reason；与开启校验 code、状态推导 pauseReason 同一命名）。 */
    public static final String REASON_ACCOUNT_FROZEN = "ACCOUNT_FROZEN";
    public static final String REASON_STRATEGY_PAUSED = "STRATEGY_PAUSED";
    public static final String REASON_STRATEGY_ERROR = "STRATEGY_ERROR";
    public static final String REASON_AUTH_INVALID = "AUTH_INVALID";
    public static final String REASON_EXECUTION_OFF = "EXECUTION_OFF";
    public static final String REASON_EXECUTION_MODE_OFF = "EXECUTION_MODE_OFF";

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(nullable = false, length = 64)
    private String name;

    @Column(name = "account_id", nullable = false)
    private Long accountId;

    @Column(name = "strategy_id", nullable = false)
    private Long strategyId;

    @Column(name = "subscription_id", nullable = false)
    private Long subscriptionId;

    @Column(name = "allocation_id")
    private Long allocationId;

    /**
     * 占额方式（需求 §5.3）：TRUE 整桶型——不占子额度，上限=整个桶，开启时不写 maxNotional；
     * FALSE 子额度型——占 {@code amount} 的子额度，开启时 maxNotional=amount。
     * 账户×策略第一个建桶的交易是整桶型；金额被显式修改后转为子额度型。
     */
    @Column(name = "shared_bucket", nullable = false)
    private boolean sharedBucket;

    @Column(name = "instrument_id", nullable = false, length = 64)
    private String instrumentId;

    /** 对外字段名 interval；列名沿用订阅的 bar_interval。 */
    @Column(name = "bar_interval", nullable = false, length = 16)
    private String barInterval;

    /** 该交易的资金上限（> 0）。 */
    @Column(nullable = false, precision = 36, scale = 18)
    private BigDecimal amount;

    /** AUTO | MANUAL。 */
    @Column(name = "execution_mode", nullable = false, length = 16)
    private String executionMode;

    /**
     * 真实执行意图（V67）：NULL（升级前存量，一律影子）| SHADOW | REAL。
     * 只有显式选择 REAL 且服务端结构校验通过才写 REAL。
     */
    @Column(name = "execution_channel", length = 16)
    private String executionChannel;

    /** REAL 交易的执行连接 exchange_connections.id（须属主、同账户、DEEPCOIN、MAINNET、ACTIVE）。 */
    @Column(name = "execution_connection_id")
    private Long executionConnectionId;

    @Column(name = "risk_pct", precision = 10, scale = 4)
    private BigDecimal riskPct;

    @Column(name = "max_notional_per_order", precision = 36, scale = 18)
    private BigDecimal maxNotionalPerOrder;

    @Column(name = "max_auto_orders_per_day")
    private Integer maxAutoOrdersPerDay;

    /** 计划自动开启时间（仅模拟账户执行；实盘需手动开启）。 */
    @Column(name = "scheduled_start_at")
    private Instant scheduledStartAt;

    /** 有效期结束时间；到点自动关闭。 */
    @Column(name = "expires_at")
    private Instant expiresAt;

    /** 定时开启尝试时间，防止重复执行；修改计划时间时清空。 */
    @Column(name = "auto_start_attempted_at")
    private Instant autoStartAttemptedAt;

    @Column(nullable = false)
    private boolean enabled;

    @Column(name = "suspended_reason", length = 32)
    private String suspendedReason;

    @Column(nullable = false)
    private boolean archived;

    /** MANUAL 手动创建 | IMPORTED 存量订阅懒迁移。 */
    @Column(nullable = false, length = 16)
    private String origin;

    @Column(length = 500)
    private String notes;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public static TradeTask of(
            UUID publicId,
            Long userId,
            String name,
            Long accountId,
            Long strategyId,
            Long subscriptionId,
            String instrumentId,
            String barInterval,
            BigDecimal amount,
            String executionMode,
            String origin) {
        TradeTask task = new TradeTask();
        task.publicId = publicId;
        task.userId = userId;
        task.name = name;
        task.accountId = accountId;
        task.strategyId = strategyId;
        task.subscriptionId = subscriptionId;
        task.instrumentId = instrumentId;
        task.barInterval = barInterval;
        task.amount = amount;
        task.executionMode = executionMode;
        task.origin = origin;
        Instant now = Instant.now();
        task.createdAt = now;
        task.updatedAt = now;
        return task;
    }

    public void touch() {
        this.updatedAt = Instant.now();
    }
}
