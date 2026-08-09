package com.tradepulse.backtest.repo;

import java.time.Instant;
import java.util.List;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.backtest.domain.BacktestEquityPoint;

public interface BacktestEquityPointRepository extends JpaRepository<BacktestEquityPoint, Long> {

    List<BacktestEquityPoint> findByJobIdOrderByTsAsc(Long jobId, Pageable pageable);

    List<BacktestEquityPoint> findByJobIdAndTsGreaterThanEqualAndTsLessThanEqualOrderByTsAsc(
            Long jobId, Instant from, Instant to, Pageable pageable);

    List<BacktestEquityPoint> findByJobIdAndTsGreaterThanEqualOrderByTsAsc(
            Long jobId, Instant from, Pageable pageable);

    List<BacktestEquityPoint> findByJobIdAndTsLessThanEqualOrderByTsAsc(
            Long jobId, Instant to, Pageable pageable);
}
