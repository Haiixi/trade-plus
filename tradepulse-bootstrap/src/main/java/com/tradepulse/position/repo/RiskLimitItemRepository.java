package com.tradepulse.position.repo;

import java.util.List;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.position.domain.RiskLimitItem;

public interface RiskLimitItemRepository extends JpaRepository<RiskLimitItem, Long> {

    List<RiskLimitItem> findByLimitId(Long limitId);

    void deleteByLimitId(Long limitId);
}
