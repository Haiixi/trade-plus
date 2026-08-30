package com.tradepulse.paper.repo;

import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.paper.domain.RiskRule;

public interface RiskRuleRepository extends JpaRepository<RiskRule, Long> {

    Optional<RiskRule> findByAccountId(Long accountId);
}
