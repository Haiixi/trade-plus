package com.tradepulse.alert.repo;

import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.alert.domain.AlertRule;

public interface AlertRuleRepository extends JpaRepository<AlertRule, Long> {

    List<AlertRule> findByUserIdOrderByEventTypeAsc(Long userId);

    Optional<AlertRule> findByUserIdAndEventType(Long userId, String eventType);
}
