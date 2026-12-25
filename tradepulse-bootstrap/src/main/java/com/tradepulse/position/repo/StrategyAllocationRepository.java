package com.tradepulse.position.repo;

import java.math.BigDecimal;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.position.domain.StrategyAllocation;

/**
 * 策略资金桶仓储。
 *
 * <p>F-34（第 25 轮）：资金桶行不再作为串行门（原 {@code FOR SHARE} / {@code FOR UPDATE}
 * 方法已移除）；所有参与者统一通过 {@code ExecutionBucketGate} 按规范键 {@code (accountId,
 * strategyId)} 取得事务级咨询门后再做门内普通读取/短写。
 */
public interface StrategyAllocationRepository extends JpaRepository<StrategyAllocation, Long> {

    List<StrategyAllocation> findByUserIdOrderByCreatedAtDesc(Long userId);

    List<StrategyAllocation> findByAccountIdOrderByCreatedAtAsc(Long accountId);

    List<StrategyAllocation> findByStrategyId(Long strategyId);

    Optional<StrategyAllocation> findByPublicIdAndUserId(UUID publicId, Long userId);

    Optional<StrategyAllocation> findByAccountIdAndStrategyId(Long accountId, Long strategyId);

    @Query("select coalesce(sum(a.allocatedAmount), 0) from StrategyAllocation a "
            + "where a.accountId = :accountId and a.status <> 'CLOSED'")
    BigDecimal sumAllocatedByAccount(@Param("accountId") Long accountId);
}
