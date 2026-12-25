package com.tradepulse.strategy.ladder;

import java.time.Instant;

import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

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

/** 阶梯迁移历史（V40 strategy_ladder_events）：自动晋级 / 自动降级 / 人工确认进入 L1。 */
@Entity
@Table(name = "strategy_ladder_events")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class StrategyLadderEvent {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "strategy_id", nullable = false)
    private Long strategyId;

    @Column(name = "from_level", nullable = false, length = 8)
    private String fromLevel;

    @Column(name = "to_level", nullable = false, length = 8)
    private String toLevel;

    @Column(nullable = false, length = 500)
    private String reason;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(columnDefinition = "jsonb")
    private java.util.Map<String, Object> detail;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    public static StrategyLadderEvent of(
            Long strategyId, LadderLevel from, LadderLevel to, String reason, Instant now) {
        StrategyLadderEvent event = new StrategyLadderEvent();
        event.strategyId = strategyId;
        event.fromLevel = from.name();
        event.toLevel = to.name();
        event.reason = reason == null ? "" : (reason.length() > 500 ? reason.substring(0, 500) : reason);
        event.createdAt = now;
        return event;
    }
}
