package com.tradepulse.subscription.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.subscription.domain.StrategySubscription;

public interface StrategySubscriptionRepository extends JpaRepository<StrategySubscription, Long> {

    Optional<StrategySubscription> findByPublicId(UUID publicId);

    List<StrategySubscription> findByUserIdOrderByUpdatedAtDesc(Long userId);

    List<StrategySubscription> findByUserIdAndStrategyIdOrderByUpdatedAtDesc(
            Long userId, Long strategyId);

    List<StrategySubscription> findByStrategyIdOrderByCreatedAtAsc(Long strategyId);

    boolean existsByStrategyIdAndInstrumentIdAndBarInterval(
            Long strategyId, String instrumentId, String barInterval);
    void deleteByStrategyId(Long strategyId);
}
