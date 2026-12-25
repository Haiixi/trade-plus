package com.tradepulse.protection.repo;

import java.util.List;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.protection.domain.ProtectionEvent;

public interface ProtectionEventRepository extends JpaRepository<ProtectionEvent, Long> {

    List<ProtectionEvent> findTop20ByProtectionIdOrderByIdDesc(Long protectionId);

    List<ProtectionEvent> findByProtectionIdOrderByIdAsc(Long protectionId);
}
