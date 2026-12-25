package com.tradepulse.position.repo;

import java.util.Collection;
import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.position.domain.PositionTag;

public interface PositionTagRepository extends JpaRepository<PositionTag, Long> {

    Optional<PositionTag> findByPositionId(Long positionId);

    List<PositionTag> findByPositionIdIn(Collection<Long> positionIds);
}
