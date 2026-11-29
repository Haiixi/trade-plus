package com.tradepulse.alert.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.alert.domain.AlertChannel;

public interface AlertChannelRepository extends JpaRepository<AlertChannel, Long> {

    List<AlertChannel> findByUserIdOrderByCreatedAtDesc(Long userId);

    Optional<AlertChannel> findByPublicIdAndUserId(UUID publicId, Long userId);
}
