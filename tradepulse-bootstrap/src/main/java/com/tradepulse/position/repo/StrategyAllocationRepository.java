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

    /**
     * F-34 R24-2：新意图写者在落库意图前排他锁定显式 allocationId 对应的资金桶行
     * （{@code SELECT ... FOR UPDATE}），与 issue/consume 的 {@code FOR SHARE} 串行，
     * 防止「目标复核完成 → 写者提交」窗口内绕过桶预算复算。
     */
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select a from StrategyAllocation a where a.id = :id")
    Optional<StrategyAllocation> findByIdForUpdate(@Param("id") Long id);

    /**
     * F-34 R24-2：任务没有显式 allocationId 时，新意图写者排他锁定同账户同策略的回退桶行
     * （{@code SELECT ... FOR UPDATE}），锁域与 issue/consume 的
     * {@link #findByAccountIdAndStrategyIdForShare} 相同。
     */
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select a from StrategyAllocation a where a.accountId = :accountId "
            + "and a.strategyId = :strategyId")
    Optional<StrategyAllocation> findByAccountIdAndStrategyIdForUpdate(
            @Param("accountId") Long accountId, @Param("strategyId") Long strategyId);

    List<StrategyAllocation> findByUserIdOrderByCreatedAtDesc(Long userId);

    List<StrategyAllocation> findByAccountIdOrderByCreatedAtAsc(Long accountId);

    Optional<StrategyAllocation> findByPublicIdAndUserId(UUID publicId, Long userId);

    Optional<StrategyAllocation> findByAccountIdAndStrategyId(Long accountId, Long strategyId);

    @Query("select coalesce(sum(a.allocatedAmount), 0) from StrategyAllocation a "
            + "where a.accountId = :accountId and a.status <> 'CLOSED'")
    BigDecimal sumAllocatedByAccount(@Param("accountId") Long accountId);
}
