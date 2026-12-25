package com.tradepulse.alert.repo;

import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.JpaSpecificationExecutor;

import com.tradepulse.alert.domain.AlertEvent;

public interface AlertEventRepository extends JpaRepository<AlertEvent, Long>, JpaSpecificationExecutor<AlertEvent> {

    List<AlertEvent> findByUserIdOrderByCreatedAtDesc(Long userId, Pageable pageable);

    List<AlertEvent> findByUserIdAndReadAtIsNullOrderByCreatedAtDesc(Long userId, Pageable pageable);

    List<AlertEvent> findByUserIdAndLevelOrderByCreatedAtDesc(Long userId, String level, Pageable pageable);

    Optional<AlertEvent> findByPublicIdAndUserId(UUID publicId, Long userId);

    List<AlertEvent> findByUserIdAndEventKeyAndCreatedAtAfterOrderByCreatedAtDesc(
            Long userId, String eventKey, Instant after);

    long countByUserIdAndReadAtIsNull(Long userId);

    long countByUserId(Long userId);
    long countByUserIdAndLevel(Long userId, String level);
}
