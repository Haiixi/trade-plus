package com.tradepulse.position.repo;

import java.math.BigDecimal;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.position.domain.StrategyAllocation;

public interface StrategyAllocationRepository extends JpaRepository<StrategyAllocation, Long> {

    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select a from StrategyAllocation a where a.id = :id")
    Optional<StrategyAllocation> findByIdForShare(@Param("id") Long id);

    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select a from StrategyAllocation a where a.id in :ids order by a.id asc")
    List<StrategyAllocation> findByIdInForShare(@Param("ids") java.util.Collection<Long> ids);

    /** 任务没有 allocationId 时的回退桶：同账户同策略的既有资金桶 FOR SHARE。 */
    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select a from StrategyAllocation a where a.accountId = :accountId "
            + "and a.strategyId = :strategyId")
    Optional<StrategyAllocation> findByAccountIdAndStrategyIdForShare(
            @Param("accountId") Long accountId, @Param("strategyId") Long strategyId);

    List<StrategyAllocation> findByUserIdOrderByCreatedAtDesc(Long userId);

    List<StrategyAllocation> findByAccountIdOrderByCreatedAtAsc(Long accountId);

    Optional<StrategyAllocation> findByPublicIdAndUserId(UUID publicId, Long userId);

    Optional<StrategyAllocation> findByAccountIdAndStrategyId(Long accountId, Long strategyId);

    @Query("select coalesce(sum(a.allocatedAmount), 0) from StrategyAllocation a "
            + "where a.accountId = :accountId and a.status <> 'CLOSED'")
    BigDecimal sumAllocatedByAccount(@Param("accountId") Long accountId);
}
