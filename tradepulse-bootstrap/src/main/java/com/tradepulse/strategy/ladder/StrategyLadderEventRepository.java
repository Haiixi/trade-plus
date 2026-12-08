package com.tradepulse.strategy.ladder;

import java.util.List;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

public interface StrategyLadderEventRepository extends JpaRepository<StrategyLadderEvent, Long> {

    /** 最近迁移历史（id 降序取前 N 条），供阶梯详情展示。 */
    List<StrategyLadderEvent> findByStrategyIdOrderByIdDesc(Long strategyId, Pageable pageable);
    void deleteByStrategyId(Long strategyId);
}
