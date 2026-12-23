package com.tradepulse.protection.repo;

import java.time.Instant;
import java.util.Collection;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.protection.domain.PositionProtection;

public interface PositionProtectionRepository extends JpaRepository<PositionProtection, Long> {

    Optional<PositionProtection> findByPublicId(UUID publicId);

    Optional<PositionProtection> findByEntryOrderId(Long entryOrderId);

    List<PositionProtection> findByTradeTaskIdOrderByIdDesc(Long tradeTaskId);

    boolean existsByTradeTaskId(Long tradeTaskId);

    boolean existsByAccountId(Long accountId);

    boolean existsByConnectionId(Long connectionId);

    List<PositionProtection> findByTradeTaskIdAndStatusIn(Long tradeTaskId, Collection<String> statuses);

    List<PositionProtection> findByTradeTaskIdAndStatusNotIn(Long tradeTaskId, Collection<String> statuses);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select p from PositionProtection p where p.id = :id")
    Optional<PositionProtection> findByIdForUpdate(@Param("id") Long id);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select p from PositionProtection p where p.publicId = :publicId")
    Optional<PositionProtection> findByPublicIdForUpdate(@Param("publicId") UUID publicId);

    /**
     * 既有平仓链路（disable+close、账户/人工平仓、反向信号平仓、保护兜底平仓）创建平仓单成功的
     * 同一事务内，把该任务的非终态保护标记载止请求时间（幂等：已有值不覆盖）。
     */
    @Modifying(flushAutomatically = true)
    @Query("""
            update PositionProtection p
               set p.cancelRequestedAt = :now,
                   p.updatedAt = :now
             where p.tradeTaskId = :taskId
               and p.instrumentId = :instrumentId
               and upper(p.direction) = :direction
               and p.cancelRequestedAt is null
               and p.status not in ('CLOSED', 'VOIDED')
            """)
    int markCancelRequestedForDirection(
            @Param("taskId") Long taskId,
            @Param("instrumentId") String instrumentId,
            @Param("direction") String direction,
            @Param("now") Instant now);

    /**
     * R30 F-76：策略仍有关联的保护历史（该策略订阅下的任务或策略入场订单存在保护行）时
     * 删除策略应 409 PROTECTION_HISTORY_PRESENT，而不是被 V72 RESTRICT 抛 500。
     */
    @Query("""
            select count(p) from PositionProtection p
             where p.tradeTaskId in (
                       select t.id from TradeTask t
                        where t.strategyId = :strategyId
                           or t.subscriptionId in (
                               select s.id from StrategySubscription s
                                where s.strategyId = :strategyId))
                or p.entryOrderId in (
                       select o.id from Order o where o.strategyId = :strategyId)
            """)
    long countHistoryByStrategyId(@Param("strategyId") Long strategyId);
}
