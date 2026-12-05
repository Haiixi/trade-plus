package com.tradepulse.position.repo;

import java.util.List;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.position.domain.ExecutionAudit;

public interface ExecutionAuditRepository extends JpaRepository<ExecutionAudit, Long> {

    long countByAccountIdAndActionAndCreatedAtAfter(
            Long accountId, String action, java.time.Instant after);

    List<ExecutionAudit> findByAccountIdAndActionOrderByCreatedAtAsc(Long accountId, String action);
}
