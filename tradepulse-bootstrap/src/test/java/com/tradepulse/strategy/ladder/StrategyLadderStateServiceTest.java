package com.tradepulse.strategy.ladder;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.time.Duration;
import java.time.Instant;
import java.util.Optional;

import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

/** 阶梯状态行写入（需求 §6.2）：评估计数口径与人工确认事件的 from 等级。 */
class StrategyLadderStateServiceTest {

    private static final long STRATEGY_ID = 7L;
    private static final long USER_ID = 1L;

    private final StrategyLadderStateRepository stateRepository = mock(StrategyLadderStateRepository.class);
    private final StrategyLadderEventRepository eventRepository = mock(StrategyLadderEventRepository.class);

    private final StrategyLadderStateService service =
            new StrategyLadderStateService(stateRepository, eventRepository);

    private StrategyLadderState stateAt(String level, int attempts, int blocks, int consecutiveBlocks) {
        StrategyLadderState state = StrategyLadderState.initial(
                STRATEGY_ID, Instant.now().minus(Duration.ofDays(30)));
        state.setLevel(level);
        state.setAttempts(attempts);
        state.setBlocks(blocks);
        state.setConsecutiveBlocks(consecutiveBlocks);
        when(stateRepository.findById(STRATEGY_ID)).thenReturn(Optional.of(state));
        return state;
    }

    /** 被拦：attempts / blocks / consecutive_blocks 各 +1。 */
    @Test
    void recordEvaluationBlockedIncrementsCounters() {
        StrategyLadderState state = stateAt("L1", 1, 0, 0);

        service.recordEvaluation(STRATEGY_ID, true);

        assertThat(state.getAttempts()).isEqualTo(2);
        assertThat(state.getBlocks()).isEqualTo(1);
        assertThat(state.getConsecutiveBlocks()).isEqualTo(1);
        verify(stateRepository).save(state);
    }

    /** 放行：attempts + 1、consecutive_blocks 归零。 */
    @Test
    void recordEvaluationPassedResetsConsecutiveBlocks() {
        StrategyLadderState state = stateAt("L1", 1, 2, 2);

        service.recordEvaluation(STRATEGY_ID, false);

        assertThat(state.getAttempts()).isEqualTo(2);
        assertThat(state.getBlocks()).isEqualTo(2);
        assertThat(state.getConsecutiveBlocks()).isZero();
    }

    /** L0 / 无状态行：不计数（只有 L1–L3 记录实盘评估）。 */
    @Test
    void recordEvaluationSkipsNonLiveLevels() {
        StrategyLadderState state = stateAt("L0", 0, 0, 0);

        service.recordEvaluation(STRATEGY_ID, true);

        verify(stateRepository, never()).save(any());
        assertThat(state.getAttempts()).isZero();
    }

    /** 人工确认从 L0 进入 L1：计数归零、confirmed_by/at 记录、事件 fromLevel=L0。 */
    @Test
    void confirmFromL0WritesEventWithL0Origin() {
        StrategyLadderState state = stateAt("L0", 0, 0, 0);
        state.setConsecutiveDemotions(0);

        service.confirmEnterL1(STRATEGY_ID, USER_ID, "人工确认进入 L1");

        assertThat(state.getLevel()).isEqualTo("L1");
        assertThat(state.getConfirmedBy()).isEqualTo(USER_ID);
        assertThat(state.getConfirmedAt()).isNotNull();
        assertThat(state.getAttempts()).isZero();
        assertThat(state.getBlocks()).isZero();
        assertThat(state.getConsecutiveBlocks()).isZero();
        ArgumentCaptor<StrategyLadderEvent> event = ArgumentCaptor.forClass(StrategyLadderEvent.class);
        verify(eventRepository).save(event.capture());
        assertThat(event.getValue().getFromLevel()).isEqualTo("L0");
        assertThat(event.getValue().getToLevel()).isEqualTo("L1");
        assertThat(event.getValue().getReason()).isEqualTo("人工确认进入 L1");
    }

    /** HALTED → confirm：事件 fromLevel=HALTED（迁移历史不失真）。 */
    @Test
    void confirmFromHaltedWritesEventWithHaltedOrigin() {
        StrategyLadderState state = stateAt("HALTED", 0, 0, 0);

        service.confirmEnterL1(STRATEGY_ID, USER_ID, "人工确认进入 L1");

        assertThat(state.getLevel()).isEqualTo("L1");
        ArgumentCaptor<StrategyLadderEvent> event = ArgumentCaptor.forClass(StrategyLadderEvent.class);
        verify(eventRepository).save(event.capture());
        assertThat(event.getValue().getFromLevel()).isEqualTo("HALTED");
        assertThat(event.getValue().getToLevel()).isEqualTo("L1");
    }

    /** consecutive_demotions 不被人工确认清零：HALTED（已归零）→ L1 → 再降级 1 次后为 1，再降级 1 次才 HALTED。 */
    @Test
    void confirmKeepsConsecutiveDemotionsCounter() {
        StrategyLadderState state = stateAt("L1", 0, 0, 0);
        state.setConsecutiveDemotions(1);

        service.confirmEnterL1(STRATEGY_ID, USER_ID, "人工确认进入 L1");

        assertThat(state.getConsecutiveDemotions()).isEqualTo(1);
    }
}
