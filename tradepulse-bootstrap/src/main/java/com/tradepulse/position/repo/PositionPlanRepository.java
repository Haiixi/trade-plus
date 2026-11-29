package com.tradepulse.position.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.position.domain.PositionPlan;

public interface PositionPlanRepository extends JpaRepository<PositionPlan, Long> {

    Optional<PositionPlan> findByPublicIdAndUserId(UUID publicId, Long userId);

    List<PositionPlan> findByUserIdOrderByCreatedAtDesc(Long userId, Pageable pageable);

    List<PositionPlan> findByUserIdAndStatusOrderByCreatedAtDesc(Long userId, String status, Pageable pageable);

    List<PositionPlan> findByAccountIdAndInstrumentIdAndStatusOrderByCreatedAtDesc(
            Long accountId, String instrumentId, String status, Pageable pageable);
}
