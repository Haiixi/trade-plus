package com.tradepulse.trade.domain;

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
 * 交易运行日志（需求 §5.8 运行日志页签）：开启、关闭、暂停、恢复、导入等生命周期事件。
 * 明细页的统一时间线在查询侧把影子订单里的 AUTO_REJECTED / PLAN_REJECTED 记录合并进来
 * （见 TradeTaskQueryService），本表只写生命周期事件。
 */
@Entity
@Table(name = "trade_task_logs")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class TradeTaskLog {

    public static final String EVENT_CREATED = "CREATED";
    public static final String EVENT_ENABLED = "ENABLED";
    public static final String EVENT_DISABLED = "DISABLED";
    public static final String EVENT_RESUMED = "RESUMED";
    public static final String EVENT_SUSPENDED = "SUSPENDED";
    public static final String EVENT_UPDATED = "UPDATED";
    public static final String EVENT_ARCHIVED = "ARCHIVED";
    public static final String EVENT_UNARCHIVED = "UNARCHIVED";
    public static final String EVENT_IMPORTED = "IMPORTED";
    public static final String EVENT_SCHEDULED_START = "SCHEDULED_START";
    public static final String EVENT_SCHEDULED_EXPIRED = "SCHEDULED_EXPIRED";
    /** R35-1：信号计划在计划阶段按有效单笔最大名义收敛（记录层级、额度上限、收敛前后名义）。 */
    public static final String EVENT_PLAN_CONVERGED = "PLAN_CONVERGED";

    public static final String LEVEL_INFO = "INFO";
    public static final String LEVEL_WARN = "WARN";

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "trade_task_id", nullable = false)
    private Long tradeTaskId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(nullable = false, length = 32)
    private String event;

    /** INFO | WARN。 */
    @Column(nullable = false, length = 8)
    private String level;

    @Column(length = 1000)
    private String message;

    @Column(name = "ref_type", length = 16)
    private String refType;

    @Column(name = "ref_public_id")
    private UUID refPublicId;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public static TradeTaskLog of(Long tradeTaskId, Long userId, String event, String message) {
        TradeTaskLog log = new TradeTaskLog();
        log.tradeTaskId = tradeTaskId;
        log.userId = userId;
        log.event = event;
        log.level = LEVEL_INFO;
        log.message = message;
        log.createdAt = Instant.now();
        return log;
    }

    public static TradeTaskLog warn(Long tradeTaskId, Long userId, String event, String message) {
        TradeTaskLog log = of(tradeTaskId, userId, event, message);
        log.level = LEVEL_WARN;
        return log;
    }
}
