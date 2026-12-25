package com.tradepulse.strategy.repo;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.strategy.domain.StrategyEvaluation;
import com.tradepulse.strategy.domain.StrategyEvaluationId;

public interface StrategyEvaluationRepository
        extends JpaRepository<StrategyEvaluation, StrategyEvaluationId> {
}
