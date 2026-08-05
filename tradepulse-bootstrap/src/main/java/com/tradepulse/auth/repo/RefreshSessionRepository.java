package com.tradepulse.auth.repo;

import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.auth.domain.RefreshSession;

public interface RefreshSessionRepository extends JpaRepository<RefreshSession, Long> {

    Optional<RefreshSession> findByTokenHash(String tokenHash);

    Optional<RefreshSession> findByTokenHashAndRevokedAtIsNull(String tokenHash);

    @Query("SELECT rs FROM RefreshSession rs WHERE rs.user.id = :userId AND rs.revokedAt IS NULL")
    List<RefreshSession> findByUserIdAndRevokedAtIsNull(@Param("userId") Long userId);
}
