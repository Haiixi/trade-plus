package com.tradepulse.strategy.ladder;

import java.time.Instant;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/**
 * 策略额度阶梯当前状态（V40 strategy_ladder_states）：一个策略一行，惰性创建（默认 L0）。
 *
 * <p>主键即 strategies.id（共享主键）。计数口径：
 * <ul>
 *   <li>{@code attempts} / {@code blocks}：当前阶段的实盘评估与被拦计数（拒绝率 = blocks / attempts）；</li>
 *   <li>{@code consecutiveBlocks}：连续被拦次数，放行一次即归零；达到阈值自动降级；</li>
 *   <li>{@code consecutiveDemotions}：连续自动降级次数，达到 2 → HALTED 并归零；
 *       自动晋升时归零，人工确认进入 L1 <b>不清零</b>（否则「降级 → 人工确认 → 再降级」凑不满两次）。</li>
 * </ul>
 */
@Entity
@Table(name = "strategy_ladder_states")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class StrategyLadderState {

    @Id
    @Column(name = "strategy_id")
    private Long strategyId;

    /** L0 | L1 | L2 | L3 | HALTED。 */
    @Column(nullable = false, length = 8)
    private String level;

    /** 进入当前等级的时刻：样本统计与阶段天数的起点。 */
    @Column(name = "entered_at", nullable = false)
    private Instant enteredAt;

    @Column(name = "consecutive_demotions", nullable = false)
    private int consecutiveDemotions;

    @Column(name = "consecutive_blocks", nullable = false)
    private int consecutiveBlocks;

    @Column(nullable = false)
    private int attempts;

    @Column(nullable = false)
    private int blocks;

    @Column(name = "last_demoted_at")
    private Instant lastDemotedAt;

    /** 人工确认进入 L1 的用户 id（users.id），审计用。 */
    @Column(name = "confirmed_by")
    private Long confirmedBy;

    @Column(name = "confirmed_at")
    private Instant confirmedAt;

    @Column(length = 500)
    private String note;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public static StrategyLadderState initial(Long strategyId, Instant now) {
        StrategyLadderState state = new StrategyLadderState();
        state.strategyId = strategyId;
        state.level = LadderLevel.L0.name();
        state.enteredAt = now;
        state.updatedAt = now;
        return state;
    }

    public LadderLevel levelEnum() {
        return LadderLevel.parse(level);
    }

    public void transitionTo(LadderLevel target, Instant now, String note) {
        this.level = target.name();
        this.enteredAt = now;
        this.attempts = 0;
        this.blocks = 0;
        this.consecutiveBlocks = 0;
        this.note = truncate(note);
        this.updatedAt = now;
    }

    private static String truncate(String value) {
        if (value == null) {
            return null;
        }
        return value.length() > 500 ? value.substring(0, 500) : value;
    }
}
