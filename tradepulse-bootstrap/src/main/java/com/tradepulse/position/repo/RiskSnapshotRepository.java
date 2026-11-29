package com.tradepulse.position.repo;

import java.util.List;

import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.position.domain.RiskSnapshot;

public interface RiskSnapshotRepository extends JpaRepository<RiskSnapshot, Long> {

    List<RiskSnapshot> findByAccountIdOrderByCreatedAtDesc(Long accountId, Pageable pageable);

    long countByAccountId(Long accountId);
}
