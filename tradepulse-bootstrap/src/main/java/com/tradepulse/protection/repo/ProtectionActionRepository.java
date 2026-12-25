package com.tradepulse.protection.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.protection.domain.ProtectionAction;

public interface ProtectionActionRepository extends JpaRepository<ProtectionAction, Long> {

    Optional<ProtectionAction> findByPublicId(UUID publicId);

    Optional<ProtectionAction> findByProtectionIdAndActionAndIdempotencyKey(
            Long protectionId, String action, String idempotencyKey);

    List<ProtectionAction> findByProtectionIdOrderByIdDesc(Long protectionId);
}
