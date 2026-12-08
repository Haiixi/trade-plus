package com.tradepulse.backtest.repo;

import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.backtest.domain.BacktestResult;

public interface BacktestResultRepository extends JpaRepository<BacktestResult, Long> {

    Optional<BacktestResult> findByJobId(Long jobId);

    /**
     * 策略删除时清理其回测任务的结果行：backtest_results.job_id 无 ON DELETE，
     * 必须先于任务删除（权益点由 backtest_equity_points 的库级 CASCADE 处理）。
     */
    @Modifying
    @Query(
            "delete from BacktestResult r where r.jobId in "
                    + "(select j.id from BacktestJob j where j.strategyId = :strategyId)")
    int deleteByStrategyId(@Param("strategyId") Long strategyId);
}
