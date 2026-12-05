package com.tradepulse.strategy.repo;

import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.strategy.domain.StrategyVersion;

public interface StrategyVersionRepository extends JpaRepository<StrategyVersion, Long> {

    @Query(
            """
            SELECT sv FROM StrategyVersion sv
            WHERE sv.strategy.id = :strategyId
            ORDER BY sv.versionNo DESC
            LIMIT 1
            """)
    Optional<StrategyVersion> findTopByStrategyIdOrderByVersionNoDesc(
            @Param("strategyId") Long strategyId);

    /** 固定版本读取（图表只读源引用用）：策略 + 版本号唯一。 */
    Optional<StrategyVersion> findByStrategyIdAndVersionNo(Long strategyId, int versionNo);
    void deleteByStrategyId(Long strategyId);
}
