package com.tradepulse.paper.repo;

import java.util.List;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.paper.domain.Position;

/**
 * 持仓仓储（需求 A12 / V66 D3）：逻辑键是「账户、标的、资金桶（可空）、方向、交易归属（可空）」，
 * 同账户同标的可以有多行（不同资金桶、不同方向、不同交易归属），因此不提供按 4 键取单条的
 * Optional 方法——需要单行时由调用方在 List 结果上按交易归属过滤并显式处理多行。
 */
public interface PositionRepository extends JpaRepository<Position, Long> {

    List<Position> findByAccountIdOrderByInstrumentIdAsc(Long accountId);

    /** 该账户该标的的全部持仓行（多桶 / 多方向）；旧式减仓判定取多头数量合计用。 */
    List<Position> findAllByAccountIdAndInstrumentId(Long accountId, String instrumentId);

    List<Position> findByAccountIdAndInstrumentIdAndDirection(Long accountId, String instrumentId, String direction);

    /** 默认桶（allocation_id 为空）的指定方向持仓（可能多行：共享桶下分属不同交易 / 归属未定）。 */
    List<Position> findAllByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection(
            Long accountId, String instrumentId, String direction);

    /** 指定资金桶的指定方向持仓（可能多行：同桶分属不同交易）。 */
    List<Position> findAllByAccountIdAndInstrumentIdAndAllocationIdAndDirection(
            Long accountId, String instrumentId, Long allocationId, String direction);

    /** 指定交易份额行（V66）：交易详情持仓页签与交易统计用。 */
    List<Position> findByAccountIdAndInstrumentIdAndTradeTaskIdOrderByIdAsc(
            Long accountId, String instrumentId, Long tradeTaskId);

    /**
     * consume 门禁：本交易 localPositions 与 occupancy 其它交易持仓行一次查出并 FOR SHARE
     * （quantity>0 且 trade_task_id 非空），按 id 升序；不属于任何交易的存量行不参与。
     */
    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select p from Position p where p.accountId = :accountId "
            + "and p.instrumentId = :instrumentId and p.quantity > 0 "
            + "and p.tradeTaskId is not null order by p.id asc")
    List<Position> findOpenTaskPositionsForShare(
            @Param("accountId") Long accountId,
            @Param("instrumentId") String instrumentId);

    /**
     * issue/consume 门禁：本账户本标的全部正数量交易持仓（localPositions/occupancy 用）
     * 与指定资金桶下的全部持仓行（桶预算 position.margin 口径，可含其它标的/零数量行）
     * 合并成一条按 id 升序的 FOR SHARE 语句；调用方保证 allocationIds 非空（无桶时传哨兵 -1）。
     */
    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select p from Position p where ((p.accountId = :accountId "
            + "and p.instrumentId = :instrumentId and p.quantity > 0 "
            + "and p.tradeTaskId is not null) or p.allocationId in :allocationIds) "
            + "order by p.id asc")
    List<Position> findGatePositionsForShare(
            @Param("accountId") Long accountId,
            @Param("instrumentId") String instrumentId,
            @Param("allocationIds") java.util.Collection<Long> allocationIds);

    /**
     * F-34 issue/consume 门禁（当前存在资金桶时）：除本账户本标的交易持仓与显式桶持仓外，
     * 追加 allocation_id 为空但 task 归属于当前桶的持仓（跨合约共享回退桶也要锁到）。
     * 调用方保证 bucketId/bucketAccountId/bucketStrategyId 非空。
     */
    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select p from Position p where ((p.accountId = :accountId "
            + "and p.instrumentId = :instrumentId and p.quantity > 0 "
            + "and p.tradeTaskId is not null) "
            + "or p.allocationId in :allocationIds "
            + "or (p.allocationId is null and p.tradeTaskId is not null and exists ("
            + "select t.id from TradeTask t where t.id = p.tradeTaskId "
            + "and t.accountId = :bucketAccountId "
            + "and (t.allocationId = :bucketId "
            + "or (t.allocationId is null and t.strategyId = :bucketStrategyId))))) "
            + "order by p.id asc")
    List<Position> findGatePositionsForShareWithBucket(
            @Param("accountId") Long accountId,
            @Param("instrumentId") String instrumentId,
            @Param("allocationIds") java.util.Collection<Long> allocationIds,
            @Param("bucketId") Long bucketId,
            @Param("bucketAccountId") Long bucketAccountId,
            @Param("bucketStrategyId") Long bucketStrategyId);

    /**
     * F-34 未锁路径（阶段 A checkBucket）：按桶口径加载持仓，显式 allocation_id = bucketId，
     * 或 allocation_id 为空且 task 归属于该桶（同 account 且 task.allocationId = bucketId，
     * 或 task.allocationId 为空且 task.strategyId = bucket.strategyId）。
     */
    @Query("select p from Position p where p.tradeTaskId is not null and ("
            + "p.allocationId = :bucketId "
            + "or (p.allocationId is null and exists ("
            + "select t.id from TradeTask t where t.id = p.tradeTaskId "
            + "and t.accountId = :bucketAccountId "
            + "and (t.allocationId = :bucketId "
            + "or (t.allocationId is null and t.strategyId = :bucketStrategyId))))) "
            + "order by p.id asc")
    List<Position> findByBucketAttribution(
            @Param("bucketId") Long bucketId,
            @Param("bucketAccountId") Long bucketAccountId,
            @Param("bucketStrategyId") Long bucketStrategyId);

    boolean existsByAccountIdAndQuantityNot(Long accountId, java.math.BigDecimal quantity);

    /** 有持仓（数量 ≠ 0）的条数：删除账户 409 文案需展示持仓数量（需求 §16.6）。 */
    long countByAccountIdAndQuantityNot(Long accountId, java.math.BigDecimal quantity);

    /** 有持仓（数量 ≠ 0）的账户 id，供持仓中监控遍历。 */
    @org.springframework.data.jpa.repository.Query(
            "select distinct p.accountId from Position p where p.quantity <> 0")
    java.util.List<Long> findAccountIdsWithOpenPosition();

    /** 解除持仓与策略的绑定，便于删除策略（positions.strategy_id 无外键，行保留，置空不留悬空 id）。 */
    @org.springframework.data.jpa.repository.Modifying
    @org.springframework.data.jpa.repository.Query(
            "update Position p set p.strategyId = null where p.strategyId = :strategyId")
    int clearStrategy(@org.springframework.data.repository.query.Param("strategyId") Long strategyId);

    @org.springframework.data.jpa.repository.Query(value = "select coalesce(sum(quantity * avg_price), 0) from positions where allocation_id = :allocationId", nativeQuery = true)
    java.math.BigDecimal usedNotionalByAllocation(@org.springframework.data.repository.query.Param("allocationId") Long allocationId);

    @org.springframework.data.jpa.repository.Query(value = "select count(*) from positions where allocation_id = :allocationId and quantity <> 0", nativeQuery = true)
    long countOpenByAllocation(@org.springframework.data.repository.query.Param("allocationId") Long allocationId);
    @org.springframework.data.jpa.repository.Query(value = "select coalesce(sum(quantity * avg_price), 0) from positions where allocation_id = :allocationId and instrument_id = :instrumentId", nativeQuery = true)
    java.math.BigDecimal usedNotionalByAllocationAndInstrument(@org.springframework.data.repository.query.Param("allocationId") Long allocationId, @org.springframework.data.repository.query.Param("instrumentId") String instrumentId);
    java.util.List<com.tradepulse.paper.domain.Position> findByAllocationId(Long allocationId);

    @org.springframework.data.jpa.repository.Query(value = "select close from candles where instrument_id = :instrumentId order by open_time desc limit 1", nativeQuery = true)
    java.math.BigDecimal latestClose(@org.springframework.data.repository.query.Param("instrumentId") String instrumentId);

    /**
     * 持仓标签对账候选（按主键键集分页）：有交易归属的持仓（不论是否已有标签，需要核对/纠正）
     * 与尚无标签的持仓（有归属或无归属旧持仓）。
     */
    @org.springframework.data.jpa.repository.Query(
            "select p from Position p where p.id > :lastId"
                    + " and (p.tradeTaskId is not null or not exists"
                    + " (select t.id from PositionTag t where t.positionId = p.id))"
                    + " order by p.id")
    List<Position> findTagReconcileCandidatesAfter(
            @org.springframework.data.repository.query.Param("lastId") Long lastId,
            org.springframework.data.domain.Pageable pageable);
}
