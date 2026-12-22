package com.tradepulse.protection.repo;

import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.protection.domain.ProtectionLeg;

public interface ProtectionLegRepository extends JpaRepository<ProtectionLeg, Long> {

    List<ProtectionLeg> findByProtectionIdOrderByIdAsc(Long protectionId);

    Optional<ProtectionLeg> findByProtectionIdAndLegTypeAndAttemptNo(
            Long protectionId, String legType, Integer attemptNo);

    Optional<ProtectionLeg> findByClientOrderId(String clientOrderId);
}
