package com.tradepulse.backtest.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.backtest.domain.BacktestJob;

public interface BacktestJobRepository extends JpaRepository<BacktestJob, Long> {

    Optional<BacktestJob> findByPublicIdAndUserId(UUID publicId, Long userId);

    List<BacktestJob> findByUserIdOrderByCreatedAtDesc(Long userId);

    List<BacktestJob> findByUserIdAndStatusOrderByCreatedAtDesc(Long userId, String status);
    void deleteByStrategyId(Long strategyId);
}
