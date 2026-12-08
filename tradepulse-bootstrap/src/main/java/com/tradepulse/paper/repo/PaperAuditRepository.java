package com.tradepulse.paper.repo;

import java.util.UUID;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.paper.domain.PaperAudit;

public interface PaperAuditRepository extends JpaRepository<PaperAudit, Long> {

    Page<PaperAudit> findByUserId(Long userId, Pageable pageable);

    Page<PaperAudit> findByUserIdAndAccountPublicId(Long userId, UUID accountPublicId, Pageable pageable);
}
