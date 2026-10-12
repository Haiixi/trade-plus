package com.tradepulse.indicator.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.indicator.domain.CustomIndicator;

public interface CustomIndicatorRepository extends JpaRepository<CustomIndicator, Long> {

    List<CustomIndicator> findByUserIdOrderByUpdatedAtDesc(Long userId);

    Optional<CustomIndicator> findByUserIdAndPublicId(Long userId, UUID publicId);
}
