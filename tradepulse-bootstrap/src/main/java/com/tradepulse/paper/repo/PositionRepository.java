package com.tradepulse.paper.repo;

import java.util.List;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.paper.domain.Position;

/**
 * 持仓仓储（需求 A12）：逻辑键是「账户、标的、资金桶（可空）、方向」，同账户同标的
 * 可以有多行（不同资金桶、不同方向），因此不再提供只按账户 + 标的取单条的方法。
 */
public interface PositionRepository extends JpaRepository<Position, Long> {

    List<Position> findByAccountIdOrderByInstrumentIdAsc(Long accountId);

    /** 该账户该标的的全部持仓行（多桶 / 多方向）；旧式减仓判定取多头数量合计用。 */
    List<Position> findAllByAccountIdAndInstrumentId(Long accountId, String instrumentId);

    List<Position> findByAccountIdAndInstrumentIdAndDirection(Long accountId, String instrumentId, String direction);

    /** 默认桶（allocation_id 为空）的指定方向持仓。 */
    java.util.Optional<Position> findByAccountIdAndInstrumentIdAndAllocationIdIsNullAndDirection(
            Long accountId, String instrumentId, String direction);

    /** 指定资金桶的指定方向持仓。 */
    java.util.Optional<Position> findByAccountIdAndInstrumentIdAndAllocationIdAndDirection(
            Long accountId, String instrumentId, Long allocationId, String direction);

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
}
