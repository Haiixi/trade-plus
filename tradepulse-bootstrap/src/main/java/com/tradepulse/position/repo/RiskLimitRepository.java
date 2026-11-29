package com.tradepulse.position.repo;

import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.position.domain.RiskLimit;

public interface RiskLimitRepository extends JpaRepository<RiskLimit, Long> {

    Optional<RiskLimit> findByScopeAndOwnerId(String scope, Long ownerId);

    List<RiskLimit> findByScope(String scope);

    List<RiskLimit> findByScopeAndOwnerIdIsNull(String scope);
}
