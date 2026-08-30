package com.tradepulse.paper.repo;

import java.util.List;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.paper.domain.Position;

public interface PositionRepository extends JpaRepository<Position, Long> {

    List<Position> findByAccountIdOrderByInstrumentIdAsc(Long accountId);

    java.util.Optional<Position> findByAccountIdAndInstrumentId(Long accountId, String instrumentId);

    boolean existsByAccountIdAndQuantityNot(Long accountId, java.math.BigDecimal quantity);
}
