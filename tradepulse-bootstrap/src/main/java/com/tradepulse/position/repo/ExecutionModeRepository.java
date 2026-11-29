package com.tradepulse.position.repo;

import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.position.domain.ExecutionMode;

public interface ExecutionModeRepository extends JpaRepository<ExecutionMode, Long> {

    List<ExecutionMode> findByAccountId(Long accountId);

    Optional<ExecutionMode> findByAccountIdAndStrategyIdAndInstrumentId(
            Long accountId, Long strategyId, String instrumentId);

    Optional<ExecutionMode> findByAccountIdAndStrategyIdIsNullAndInstrumentIdIsNull(Long accountId);

    Optional<ExecutionMode> findByAccountIdAndStrategyIdAndInstrumentIdIsNull(
            Long accountId, Long strategyId);

    Optional<ExecutionMode> findByAccountIdAndStrategyIdIsNullAndInstrumentId(
            Long accountId, String instrumentId);
}
