package com.tradepulse.strategy.ladder;

import java.time.Instant;
import java.util.Collection;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

import lombok.RequiredArgsConstructor;

/**
 * 阶梯状态行的取用与写入（需求 §6.2）。
 *
 * <p>事务边界教训（批次 A / B 实踩）：惰性建行与全部写入都在 {@code REQUIRES_NEW} 独立事务里
 * 提交——外层事务（如下单评估）绝不先插入这一行，否则内层新事务会等外层未提交的主键而死锁。
 * 外层事务对这张表只读（经 {@link #stateOf}，同样是独立事务）。
 */
@Service
@RequiredArgsConstructor
public class StrategyLadderStateService {

    private final StrategyLadderStateRepository stateRepository;
    private final StrategyLadderEventRepository eventRepository;

    /**
     * 取或建阶梯状态行（默认 L0）。独立事务（REQUIRES_NEW）：评估入口在外层事务里取状态，
     * 后续 {@link #recordEvaluation} 是另一个 REQUIRES_NEW——建行必须先行提交，
     * 否则新账户首次记录会因「外层未提交的插入对新事务不可见」触发主键冲突。
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public StrategyLadderState stateOf(Long strategyId) {
        return stateRepository
                .findById(strategyId)
                .orElseGet(() -> stateRepository.save(StrategyLadderState.initial(strategyId, Instant.now())));
    }

    /**
     * 记录一次实盘评估计数（需求 §6.2 下单校验）：attempts + 1；被阶梯限额拦截时
     * blocks 与 consecutive_blocks + 1，放行则 consecutive_blocks 归零。
     * 只对 L1–L3 记录；状态行不存在或等级不符时静默跳过——计数失败不得影响评估结果，由调用方兜底日志。
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void recordEvaluation(Long strategyId, boolean ladderBlocked) {
        StrategyLadderState state = stateRepository.findById(strategyId).orElse(null);
        if (state == null || !state.levelEnum().liveAllowed()) {
            return;
        }
        state.setAttempts(state.getAttempts() + 1);
        if (ladderBlocked) {
            state.setBlocks(state.getBlocks() + 1);
            state.setConsecutiveBlocks(state.getConsecutiveBlocks() + 1);
        } else {
            state.setConsecutiveBlocks(0);
        }
        state.setUpdatedAt(Instant.now());
        stateRepository.save(state);
    }

    /**
     * 人工确认进入 L1（POST confirm）：进入时刻与三个计数归零、记录 confirmed_by / confirmed_at；
     * {@code consecutive_demotions} 不清零（只有自动晋升清零，进入 HALTED 时已归零）——
     * 否则「L1 降级 → 人工确认 → 再降级」凑不满「连续两次降级」。
     * 写一条 LADDER_PROMOTED 事件（INFO，原因「人工确认进入 L1」）。
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public StrategyLadderState confirmEnterL1(Long strategyId, Long userId, String reason) {
        StrategyLadderState state = stateOf(strategyId);
        // 事件的前一等级用实际值（confirm 允许从 L0 或 HALTED 进入 L1）
        LadderLevel from = state.levelEnum();
        Instant now = Instant.now();
        state.transitionTo(LadderLevel.L1, now, reason);
        state.setConfirmedBy(userId);
        state.setConfirmedAt(now);
        StrategyLadderState saved = stateRepository.save(state);
        recordEvent(strategyId, from, LadderLevel.L1, reason, now);
        return saved;
    }

    /** 写迁移事件（当前事务内；事件失败由调用方决定是否回滚）。 */
    public void recordEvent(Long strategyId, LadderLevel from, LadderLevel to, String reason, Instant now) {
        eventRepository.save(StrategyLadderEvent.of(strategyId, from, to, reason, now));
    }

    /** 批量读等级（策略列表 / 详情带出 ladderLevel）；没有状态行 → L0。 */
    @Transactional(readOnly = true)
    public Map<Long, String> levelsOf(Collection<Long> strategyIds) {
        if (strategyIds == null || strategyIds.isEmpty()) {
            return Map.of();
        }
        return stateRepository.findByStrategyIdIn(strategyIds).stream()
                .collect(Collectors.toMap(
                        StrategyLadderState::getStrategyId,
                        state -> state.levelEnum().name(),
                        (a, b) -> a));
    }

    /** 最近迁移事件（id 降序取前 N 条），供阶梯详情展示。 */
    @Transactional(readOnly = true)
    public List<StrategyLadderEvent> recentEvents(Long strategyId, int limit) {
        return eventRepository.findByStrategyIdOrderByIdDesc(
                strategyId, org.springframework.data.domain.Pageable.ofSize(limit));
    }
}
