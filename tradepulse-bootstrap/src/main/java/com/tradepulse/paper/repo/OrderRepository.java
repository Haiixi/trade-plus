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

    List<Order> findByAccountIdAndStatus(Long accountId, String status);

    List<Order> findByAccountIdAndStatusOrderByCreatedAtAscIdAsc(Long accountId, String status);

    /** 按账户取某状态的订单，id 升序：平仓记录计算器（FIFO）要求输入严格按 id 排序。 */
    List<Order> findByAccountIdAndStatusOrderByIdAsc(Long accountId, String status);

    boolean existsByAccountIdAndStatus(Long accountId, String status);

    /** 同账户同标的同方向某状态订单是否已存在：平仓前防重复挂单（需求 §16.6）。 */
    boolean existsByAccountIdAndInstrumentIdAndSideAndStatus(
            Long accountId, String instrumentId, String side, String status);

    /** 同账户同标的同方向某状态订单（需求 A12）：平仓前按「方向 + 开平」判重。 */
    List<Order> findByAccountIdAndInstrumentIdAndDirectionAndStatus(
            Long accountId, String instrumentId, String direction, String status);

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

    /**
     * F-43：订单状态条件 CAS（仅 NEW → CANCELLED）。只更新状态与更新时间，不覆盖并发推进的其它状态；
     * 返回影响行数，调用方按 0 行失败关闭并在需要时 clear/重读最新行。
     */
    @Modifying
    @Query("update Order o set o.status = 'CANCELLED', o.updatedAt = :now "
            + "where o.id = :id and o.status = 'NEW'")
    int cancelNewOrder(@Param("id") Long id, @Param("now") Instant now);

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

    // —— 交易管理归因（V51）：订单按 trade_task_id 归到交易 ——

    /** 交易明细 · 订单页签：时间倒序分页。 */
    org.springframework.data.domain.Page<com.tradepulse.paper.domain.Order> findByTradeTaskId(
            Long tradeTaskId, org.springframework.data.domain.Pageable pageable);

    java.util.List<com.tradepulse.paper.domain.Order> findByTradeTaskId(Long tradeTaskId);

    /** 列表批量取订单，避免逐条交易查询。 */
    java.util.List<com.tradepulse.paper.domain.Order> findByTradeTaskIdIn(
            java.util.Collection<Long> tradeTaskIds);

    /** 交易盈亏统计（FIFO）：状态 FILLED，按 created_at、id 升序。 */
    java.util.List<com.tradepulse.paper.domain.Order> findByTradeTaskIdAndStatusOrderByCreatedAtAscIdAsc(
            Long tradeTaskId, String status);

    /** 交易的最新订单时间。 */
    java.util.Optional<com.tradepulse.paper.domain.Order> findFirstByTradeTaskIdOrderByCreatedAtDescIdDesc(
            Long tradeTaskId);

    /** 关闭交易：该交易名下 NEW 模拟挂单撤销。 */
    java.util.List<com.tradepulse.paper.domain.Order> findByTradeTaskIdAndStatusAndMode(
            Long tradeTaskId, String status, String mode);

    /** 交易订单数（不含影子）。 */
    long countByTradeTaskId(Long tradeTaskId);

    /** 删除交易前的运行记录守卫。 */
    boolean existsByTradeTaskId(Long tradeTaskId);

    /** 列表顶部汇总：今日订单数。 */
    long countByTradeTaskIdInAndCreatedAtGreaterThanEqual(
            java.util.Collection<Long> tradeTaskIds, java.time.Instant createdAtAfter);
}
