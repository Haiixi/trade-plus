package com.tradepulse.strategy.ladder;

import java.util.Collection;
import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface StrategyLadderStateRepository extends JpaRepository<StrategyLadderState, Long> {

    Optional<StrategyLadderState> findByStrategyId(Long strategyId);

    /** 批量取阶梯状态（策略列表 / 详情带出 ladderLevel 用）。 */
    List<StrategyLadderState> findByStrategyIdIn(Collection<Long> strategyIds);

    /** 当前处于指定等级集合的状态（定时评估遍历 L1–L3）。 */
    @Query("select s from StrategyLadderState s where s.level in :levels")
    List<StrategyLadderState> findByLevelIn(@Param("levels") Collection<String> levels);
    void deleteByStrategyId(Long strategyId);
}
