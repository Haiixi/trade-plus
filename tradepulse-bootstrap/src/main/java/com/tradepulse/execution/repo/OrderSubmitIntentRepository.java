package com.tradepulse.execution.repo;

import java.time.Instant;
import java.util.Collection;
import java.util.List;
import java.util.Optional;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.execution.domain.OrderSubmitIntent;

public interface OrderSubmitIntentRepository extends JpaRepository<OrderSubmitIntent, Long> {

    Optional<OrderSubmitIntent> findByOrderId(Long orderId);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select i from OrderSubmitIntent i where i.orderId = :orderId")
    Optional<OrderSubmitIntent> findByOrderIdForUpdate(@Param("orderId") Long orderId);

    List<OrderSubmitIntent> findByTradeTaskIdOrderByIdDesc(Long tradeTaskId);

    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select i from OrderSubmitIntent i where i.tradeTaskId = :taskId order by i.id desc")
    List<OrderSubmitIntent> findByTradeTaskIdForUpdate(@Param("taskId") Long taskId);

    List<OrderSubmitIntent> findByTradeTaskId(Long tradeTaskId);

    List<OrderSubmitIntent> findByAllocationId(Long allocationId);

    List<OrderSubmitIntent> findByAccountIdAndInstId(Long accountId, String instId);

    List<OrderSubmitIntent> findByConnectionId(Long connectionId);

    Optional<OrderSubmitIntent> findByClientOrderId(String clientOrderId);

    boolean existsByClientOrderId(String clientOrderId);

    Optional<OrderSubmitIntent> findByVenueOrderId(String venueOrderId);

    /** consume 前置发现（不加锁，仅标量）：按 orderId 取意图 id / 交易 id / 交易所 instId / 资金桶 id。 */
    @Query(
            value = "SELECT id, trade_task_id, inst_id, allocation_id FROM order_submit_intents WHERE order_id = :orderId",
            nativeQuery = true)
    List<Object[]> findConsumeIdentityByOrderIdUnlocked(@Param("orderId") Long orderId);

    /** 本交易非终态意图 id（issue/consume 合并锁定兄弟意图用；终态意图不参与加锁）。 */
    @Query(
            value = """
                    SELECT id FROM order_submit_intents
                    WHERE trade_task_id = :taskId
                      AND state NOT IN ('FILLED', 'CANCELED', 'REJECTED')
                    ORDER BY id
                    """,
            nativeQuery = true)
    List<Long> findNonTerminalIdsByTradeTaskId(@Param("taskId") Long taskId);

    /** 交易所未成交单 clOrdId 对应的本地意图 id（issue 合并锁定用于归属校验）。 */
    @Query("select i.id from OrderSubmitIntent i where i.clientOrderId in :clientOrderIds order by i.id")
    List<Long> findIdsByClientOrderIdIn(@Param("clientOrderIds") Collection<String> clientOrderIds);

    /**
     * 加锁前候选集合：同账户同 instId、其它交易的非终态意图（本交易自己的其它意图不计入
     * occupancy；按其获取的锁由 bucket 候选补足）。
     */
    @Query(
            value = """
                    SELECT id FROM order_submit_intents
                    WHERE account_id = :accountId
                      AND inst_id = :instId
                      AND state NOT IN ('FILLED', 'CANCELED', 'REJECTED')
                      AND (trade_task_id IS NULL OR trade_task_id <> :taskId)
                    ORDER BY id
                    """,
            nativeQuery = true)
    List<Long> findOtherActiveIntentIds(
            @Param("accountId") Long accountId,
            @Param("instId") String instId,
            @Param("taskId") Long taskId);

    /**
     * F-34 加锁前候选集合：同资金桶、非终态 OPEN、除本意图外的意图（bucket.usedMargin 口径）。
     * 只统计有交易归属（trade_task_id IS NOT NULL）的意图：显式 allocation_id = bucketId 计入；
     * allocation_id 为空时，仅当其 task 归属于该桶（同 account 且 task.allocationId = bucketId，
     * 或 task.allocationId 为空且 task.strategyId = bucket.strategyId）才计入。
     */
    @Query(
            value = """
                    SELECT i.id FROM order_submit_intents i
                    WHERE i.trade_task_id IS NOT NULL
                      AND i.state NOT IN ('FILLED', 'CANCELED', 'REJECTED')
                      AND UPPER(i.position_effect) = 'OPEN'
                      AND i.id <> :excludeIntentId
                      AND (
                            i.allocation_id = :bucketId
                            OR (
                                i.allocation_id IS NULL
                                AND EXISTS (
                                    SELECT t.id FROM trade_tasks t
                                    WHERE t.id = i.trade_task_id
                                      AND t.account_id = :bucketAccountId
                                      AND (
                                            t.allocation_id = :bucketId
                                            OR (t.allocation_id IS NULL AND t.strategy_id = :bucketStrategyId)
                                      )
                                )
                            )
                      )
                    ORDER BY i.id
                    """,
            nativeQuery = true)
    List<Long> findOpenBudgetIntentIds(
            @Param("bucketId") Long bucketId,
            @Param("bucketAccountId") Long bucketAccountId,
            @Param("bucketStrategyId") Long bucketStrategyId,
            @Param("excludeIntentId") Long excludeIntentId);

    /**
     * F-34（第 25 轮）：新写者/资格评估候选集合——桶内全部非终态 OPEN 意图（无排除意图）。
     */
    @Query(
            value = """
                    SELECT i.id FROM order_submit_intents i
                    WHERE i.trade_task_id IS NOT NULL
                      AND i.state NOT IN ('FILLED', 'CANCELED', 'REJECTED')
                      AND UPPER(i.position_effect) = 'OPEN'
                      AND (
                            i.allocation_id = :bucketId
                            OR (
                                i.allocation_id IS NULL
                                AND EXISTS (
                                    SELECT t.id FROM trade_tasks t
                                    WHERE t.id = i.trade_task_id
                                      AND t.account_id = :bucketAccountId
                                      AND (
                                            t.allocation_id = :bucketId
                                            OR (t.allocation_id IS NULL AND t.strategy_id = :bucketStrategyId)
                                      )
                                )
                            )
                      )
                    ORDER BY i.id
                    """,
            nativeQuery = true)
    List<Long> findOpenBudgetIntentIdsAll(
            @Param("bucketId") Long bucketId,
            @Param("bucketAccountId") Long bucketAccountId,
            @Param("bucketStrategyId") Long bucketStrategyId);

    /**
     * F-34 未锁路径（阶段 A checkBucket）：加载桶内非终态 OPEN 意图实体，口径与
     * {@link #findOpenBudgetIntentIds} 一致（显式 allocation_id 或 NULL allocation 且 task 归属于桶）。
     */
    @Query("""
            SELECT i FROM OrderSubmitIntent i
            WHERE i.tradeTaskId IS NOT NULL
              AND i.state NOT IN ('FILLED', 'CANCELED', 'REJECTED')
              AND UPPER(i.positionEffect) = 'OPEN'
              AND (
                    i.allocationId = :bucketId
                    OR (
                        i.allocationId IS NULL
                        AND EXISTS (
                            SELECT t.id FROM TradeTask t
                            WHERE t.id = i.tradeTaskId
                              AND t.accountId = :bucketAccountId
                              AND (
                                    t.allocationId = :bucketId
                                    OR (t.allocationId IS NULL AND t.strategyId = :bucketStrategyId)
                              )
                        )
                    )
              )
            ORDER BY i.id
            """)
    List<OrderSubmitIntent> findOpenBudgetIntentsByBucket(
            @Param("bucketId") Long bucketId,
            @Param("bucketAccountId") Long bucketAccountId,
            @Param("bucketStrategyId") Long bucketStrategyId);

    /**
     * consume 单一语句按 id 升序锁定本意图 + occupancy/bucket 候选意图（FOR UPDATE）；
     * 同一资金桶的两笔并发 consume 按相同 id 顺序加锁，避免环状等待。
     */
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select i from OrderSubmitIntent i where i.id in :ids order by i.id asc")
    List<OrderSubmitIntent> findByIdInForUpdateOrderById(@Param("ids") Collection<Long> ids);

    /** 不可逆 CAS：PENDING → SENDING，仅当未消费、未撤销；返回影响行数（应为 1）。 */
    @Modifying(clearAutomatically = true, flushAutomatically = true)
    @Query("""
            update OrderSubmitIntent i
               set i.state = 'SENDING',
                   i.sendAttempts = i.sendAttempts + 1,
                   i.lastSubmittedAt = :now,
                   i.admissionConsumedAt = :now,
                   i.updatedAt = :now
             where i.id = :id
               and i.state = 'PENDING'
               and i.admissionConsumedAt is null
               and i.admissionRevokedAt is null
            """)
    int claimPermitForSending(@Param("id") Long id, @Param("now") Instant now);

    /**
     * F-43：本地取消真实执行意图的条件 CAS：仅 PENDING → CANCELED。
     * 非 PENDING（SENDING/UNKNOWN/OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING/BOOKING_HELD/
     * MANUAL_REVIEW/FILLED/REJECTED/CANCELED）或已消费/已撤销返回 0，调用方必须失败关闭，
     * 不得本地伪撤销。
     */
    @Modifying
    @Query("""
            update OrderSubmitIntent i
               set i.state = 'CANCELED',
                   i.lastReason = :reason,
                   i.updatedAt = :now
             where i.id = :id
               and i.state = 'PENDING'
            """)
    int cancelPendingIntent(
            @Param("id") Long id, @Param("now") Instant now, @Param("reason") String reason);
}
