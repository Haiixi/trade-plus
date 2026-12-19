package com.tradepulse.paper.repo;

import java.time.Instant;
import java.util.Collection;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.paper.domain.Fill;

public interface FillRepository extends JpaRepository<Fill, Long> {

    @Modifying(clearAutomatically = true)
    @Query("delete from Fill f where f.orderId in :orderIds")
    void deleteByOrderIdIn(@Param("orderIds") Collection<Long> orderIds);

    /**
     * 某账户某标的的成交统计（需求 §16.4 持仓增强：来源与成交时间）。
     * fills 经 orders 关联到账户与标的；无成交时返回单行 count=0、时间为 null。
     */
    @Query(
            """
            select count(f) as fillCount, min(f.createdAt) as firstAt, max(f.createdAt) as lastAt
            from Fill f
            where f.orderId in (
                select o.id from Order o
                where o.accountId = :accountId and o.instrumentId = :instrumentId)
            """)
    FillSummary summarizeByAccountAndInstrument(
            @Param("accountId") Long accountId, @Param("instrumentId") String instrumentId);

    /**
     * 某账户某标的某方向的成交统计（需求 A12：多空并存时按方向分开统计）。
     * orders.direction 缺省为 LONG，旧成交自然归入多头；无成交时返回单行 count=0。
     */
    @Query(
            """
            select count(f) as fillCount, min(f.createdAt) as firstAt, max(f.createdAt) as lastAt
            from Fill f
            where f.orderId in (
                select o.id from Order o
                where o.accountId = :accountId and o.instrumentId = :instrumentId
                  and o.direction = :direction)
            """)
    FillSummary summarizeByAccountAndInstrumentAndDirection(
            @Param("accountId") Long accountId,
            @Param("instrumentId") String instrumentId,
            @Param("direction") String direction);

    /**
     * 某账户某标的某方向、限定同一交易归属的成交统计（V66 D3）：只统计归因到该交易的订单成交。
     * 无成交时返回单行 count=0、时间为 null。
     */
    @Query(
            """
            select count(f) as fillCount, min(f.createdAt) as firstAt, max(f.createdAt) as lastAt
            from Fill f
            where f.orderId in (
                select o.id from Order o
                where o.accountId = :accountId and o.instrumentId = :instrumentId
                  and o.direction = :direction and o.tradeTaskId = :tradeTaskId)
            """)
    FillSummary summarizeByAccountAndInstrumentAndDirectionAndTradeTask(
            @Param("accountId") Long accountId,
            @Param("instrumentId") String instrumentId,
            @Param("direction") String direction,
            @Param("tradeTaskId") Long tradeTaskId);

    /** 聚合投影：成交条数与首末成交时间。 */
    interface FillSummary {

        long getFillCount();

        Instant getFirstAt();

        Instant getLastAt();
    }

    // —— 交易管理归因（V51）：成交经订单归到交易 ——

    /** 交易明细 · 成交页签：取该交易订单的成交（数量小，内存过滤分页）。 */
    java.util.List<Fill> findByOrderIdIn(java.util.Collection<Long> orderIds);
}
