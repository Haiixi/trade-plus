package com.tradepulse.strategy.repo;

import java.util.List;
import java.util.Optional;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.strategy.domain.Signal;

public interface SignalRepository extends JpaRepository<Signal, Long> {

    List<Signal> findByStrategyIdOrderByBarTimeDesc(Long strategyId, Pageable pageable);

    List<Signal> findByBookIdOrderByBarTimeDesc(Long bookId, Pageable pageable);

    List<Signal> findByIdGreaterThanOrderByIdAsc(Long id, Pageable pageable);

    /** id 最大的信号：信号计划轮询游标初始化为当前最大 id（不回放历史）。 */
    Optional<Signal> findFirstByOrderByIdDesc();

    long countByStrategyId(Long strategyId);
    void deleteByStrategyId(Long strategyId);
}
