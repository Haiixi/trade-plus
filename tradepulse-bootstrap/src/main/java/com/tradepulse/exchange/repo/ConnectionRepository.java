package com.tradepulse.exchange.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.exchange.domain.Connection;

public interface ConnectionRepository extends JpaRepository<Connection, Long> {

    Optional<Connection> findByPublicId(UUID publicId);

    List<Connection> findByUserIdOrderByCreatedAtDesc(Long userId);
}
