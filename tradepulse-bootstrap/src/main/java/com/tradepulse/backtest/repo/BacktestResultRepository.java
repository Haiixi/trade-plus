package com.tradepulse.backtest.repo;

import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.backtest.domain.BacktestResult;

public interface BacktestResultRepository extends JpaRepository<BacktestResult, Long> {

    Optional<BacktestResult> findByJobId(Long jobId);
}
