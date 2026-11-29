package com.tradepulse.position.repo;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.position.domain.RiskState;

public interface RiskStateRepository extends JpaRepository<RiskState, Long> {
}
