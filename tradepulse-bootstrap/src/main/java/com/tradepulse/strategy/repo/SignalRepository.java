package com.tradepulse.strategy.repo;

import java.util.List;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.strategy.domain.Signal;

public interface SignalRepository extends JpaRepository<Signal, Long> {

    List<Signal> findByStrategyIdOrderByBarTimeDesc(Long strategyId, Pageable pageable);

    List<Signal> findByBookIdOrderByBarTimeDesc(Long bookId, Pageable pageable);

    List<Signal> findByIdGreaterThanOrderByIdAsc(Long id, Pageable pageable);

    long countByStrategyId(Long strategyId);
    void deleteByStrategyId(Long strategyId);
}
