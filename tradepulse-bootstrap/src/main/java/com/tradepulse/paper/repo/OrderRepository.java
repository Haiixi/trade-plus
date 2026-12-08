package com.tradepulse.paper.repo;

import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.paper.domain.Order;

public interface OrderRepository extends JpaRepository<Order, Long> {

    Optional<Order> findByPublicId(UUID publicId);

    List<Order> findByPublicIdIn(java.util.Collection<UUID> publicIds);

    Optional<Order> findByClientOrderId(String clientOrderId);

    List<Order> findByAccountIdOrderByCreatedAtDesc(Long accountId);

    List<Order> findByAccountIdAndStatusOrderByCreatedAtAscIdAsc(Long accountId, String status);

    /** 按账户取某状态的订单，id 升序：平仓记录计算器（FIFO）要求输入严格按 id 排序。 */
    List<Order> findByAccountIdAndStatusOrderByIdAsc(Long accountId, String status);

    boolean existsByAccountIdAndStatus(Long accountId, String status);

    /** 同账户同标的同方向某状态订单是否已存在：平仓前防重复挂单（需求 §16.6）。 */
    boolean existsByAccountIdAndInstrumentIdAndSideAndStatus(
            Long accountId, String instrumentId, String side, String status);

    long countByAccountId(Long accountId);

    long countByAccountIdAndCreatedAtAfter(Long accountId, Instant createdAt);

    /** 昨日（UTC）创建过订单的账户 id（去重），供每日报告遍历。 */
    @org.springframework.data.jpa.repository.Query(
            "select distinct o.accountId from Order o where o.createdAt >= ?1 and o.createdAt < ?2")
    List<Long> findAccountIdsWithOrdersBetween(Instant from, Instant to);

    long countByAccountIdAndCreatedAtGreaterThanEqualAndCreatedAtLessThan(
            Long accountId, Instant from, Instant to);

    /** 策略今日（UTC）LIVE 订单数（status <> REJECTED），阶梯「每日笔数」限额用。 */
    long countByStrategyIdAndModeAndStatusNotAndCreatedAtAfter(
            Long strategyId, String mode, String status, Instant createdAtAfter);

    /** 策略全部 LIVE FILLED 订单（跨账户），id 升序：FIFO 平仓口径要求严格按 id 排序。 */
    List<Order> findByStrategyIdAndModeAndStatusOrderByIdAsc(Long strategyId, String mode, String status);

    /** 本账户内该策略的 LIVE FILLED 订单，id 升序：阶梯「单策略敞口」按账户计算。 */
    List<Order> findByAccountIdAndStrategyIdAndModeAndStatusOrderByIdAsc(
            Long accountId, Long strategyId, String mode, String status);

    void deleteByAccountId(Long accountId);

    java.util.List<Order> findByIdGreaterThanOrderByIdAsc(Long id, org.springframework.data.domain.Pageable pageable);

    /** 解除订单与交易所连接的绑定，便于删除连接（LIVE 订单保留，connection_id 置空）。 */
    @Modifying
    @Query("update Order o set o.connectionId = null where o.connectionId = :connectionId")
    int clearConnection(@Param("connectionId") Long connectionId);

    /** 解除订单与策略的绑定，便于删除策略（orders.strategy_id 无外键，交易记录保留，置空不留悬空 id）。 */
    @Modifying
    @Query("update Order o set o.strategyId = null where o.strategyId = :strategyId")
    int clearStrategy(@Param("strategyId") Long strategyId);

    /** 解除订单与组合的绑定，便于删除组合（orders.book_id 无外键，交易记录保留，置空不留悬空 id）。 */
    @Modifying
    @Query("update Order o set o.bookId = null where o.bookId = :bookId")
    int clearBook(@Param("bookId") Long bookId);

    @org.springframework.data.jpa.repository.Query(value = "select count(*) from orders where allocation_id = :allocationId", nativeQuery = true)
    long countByAllocation(@org.springframework.data.repository.query.Param("allocationId") Long allocationId);
    java.util.List<com.tradepulse.paper.domain.Order> findByAllocationIdOrderByCreatedAtAsc(Long allocationId);
}
