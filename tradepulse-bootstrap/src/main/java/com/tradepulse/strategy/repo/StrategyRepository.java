package com.tradepulse.strategy.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.strategy.domain.Strategy;

public interface StrategyRepository extends JpaRepository<Strategy, Long> {

    Optional<Strategy> findByPublicId(UUID publicId);

    Optional<Strategy> findByPublicIdAndUserId(UUID publicId, Long userId);

    List<Strategy> findByUserIdOrderByUpdatedAtDesc(Long userId);
}
