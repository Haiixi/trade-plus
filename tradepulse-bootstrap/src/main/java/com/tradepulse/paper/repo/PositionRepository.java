package com.tradepulse.paper.repo;

import java.util.List;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.paper.domain.Position;

public interface PositionRepository extends JpaRepository<Position, Long> {

    List<Position> findByAccountIdOrderByInstrumentIdAsc(Long accountId);

    java.util.Optional<Position> findByAccountIdAndInstrumentId(Long accountId, String instrumentId);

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
}
