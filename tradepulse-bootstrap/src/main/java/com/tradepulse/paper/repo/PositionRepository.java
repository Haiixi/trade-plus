package com.tradepulse.paper.repo;

import java.util.List;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.paper.domain.Position;

public interface PositionRepository extends JpaRepository<Position, Long> {

    List<Position> findByAccountIdOrderByInstrumentIdAsc(Long accountId);

    java.util.Optional<Position> findByAccountIdAndInstrumentId(Long accountId, String instrumentId);

    boolean existsByAccountIdAndQuantityNot(Long accountId, java.math.BigDecimal quantity);

    /** 有持仓（数量 ≠ 0）的账户 id，供持仓中监控遍历。 */
    @org.springframework.data.jpa.repository.Query(
            "select distinct p.accountId from Position p where p.quantity <> 0")
    java.util.List<Long> findAccountIdsWithOpenPosition();
}
