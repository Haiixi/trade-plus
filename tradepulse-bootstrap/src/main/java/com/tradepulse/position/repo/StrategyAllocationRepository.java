package com.tradepulse.position.repo;

import java.math.BigDecimal;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.position.domain.StrategyAllocation;

public interface StrategyAllocationRepository extends JpaRepository<StrategyAllocation, Long> {

    List<StrategyAllocation> findByUserIdOrderByCreatedAtDesc(Long userId);

    List<StrategyAllocation> findByAccountIdOrderByCreatedAtAsc(Long accountId);

    Optional<StrategyAllocation> findByPublicIdAndUserId(UUID publicId, Long userId);

    Optional<StrategyAllocation> findByAccountIdAndStrategyId(Long accountId, Long strategyId);

    @Query("select coalesce(sum(a.allocatedAmount), 0) from StrategyAllocation a "
            + "where a.accountId = :accountId and a.status <> 'CLOSED'")
    BigDecimal sumAllocatedByAccount(@Param("accountId") Long accountId);
}
