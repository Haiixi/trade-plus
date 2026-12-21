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

    /** 加锁前候选集合：同资金桶、非终态 OPEN、除本意图外的意图（bucket.usedMargin 口径）。 */
    @Query(
            value = """
                    SELECT id FROM order_submit_intents
                    WHERE allocation_id = :allocationId
                      AND state NOT IN ('FILLED', 'CANCELED', 'REJECTED')
                      AND position_effect = 'OPEN'
                      AND id <> :excludeIntentId
                    ORDER BY id
                    """,
            nativeQuery = true)
    List<Long> findOpenBudgetIntentIds(
            @Param("allocationId") Long allocationId,
            @Param("excludeIntentId") Long excludeIntentId);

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
}
