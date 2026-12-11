package com.tradepulse.strategy.service;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.dto.response.StrategyGroupViews;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;

import lombok.RequiredArgsConstructor;

/**
 * B35：策略组可观测 + 三周期完整性判断。
 * 组内一个周期角色只能有一个策略（创建时已校验），这里解析每个槽的实际 K 线周期。
 */
@Service
@RequiredArgsConstructor
public class StrategyGroupService {

    private static final List<String> ROLE_ORDER = List.of("EXECUTION", "MTF", "HTF");
    private static final Set<String> ALL_ROLES = Set.copyOf(ROLE_ORDER);

    private final StrategyRepository strategyRepository;
    private final StrategySubscriptionRepository subscriptionRepository;

    @Transactional(readOnly = true)
    public StrategyGroupViews.GroupList list(Long userId) {
        List<Strategy> strategies =
                strategyRepository.findByUserIdOrPlatformTrueOrderByPlatformAscUpdatedAtDesc(userId);
        Map<String, List<Strategy>> grouped = new LinkedHashMap<>();
        for (Strategy strategy : strategies) {
            if (strategy.getStrategyGroup() == null
                    || strategy.getStrategyGroup().isBlank()
                    || strategy.getTimeframeRole() == null) {
                continue;
            }
            grouped.computeIfAbsent(strategy.getStrategyGroup(), key -> new ArrayList<>())
                    .add(strategy);
        }
        List<StrategyGroupViews.Group> items = grouped.entrySet().stream()
                .map(entry -> toGroup(entry.getKey(), entry.getValue()))
                .toList();
        return new StrategyGroupViews.GroupList(items);
    }

    private StrategyGroupViews.Group toGroup(String group, List<Strategy> strategies) {
        List<StrategyGroupViews.Member> members = strategies.stream()
                .sorted(Comparator.comparingInt(
                        strategy -> {
                            int index = ROLE_ORDER.indexOf(strategy.getTimeframeRole());
                            return index < 0 ? ROLE_ORDER.size() : index;
                        }))
                .map(strategy -> new StrategyGroupViews.Member(
                        strategy.getTimeframeRole(),
                        strategy.getPublicId(),
                        strategy.getName(),
                        strategy.getStrategyRole(),
                        resolveInterval(strategy),
                        strategy.getStatus()))
                .toList();
        Set<String> roles = strategies.stream()
                .map(Strategy::getTimeframeRole)
                .filter(ALL_ROLES::contains)
                .collect(java.util.stream.Collectors.toSet());
        return new StrategyGroupViews.Group(group, roles.containsAll(ALL_ROLES), members);
    }

    private String resolveInterval(Strategy strategy) {
        if (strategy.getBarInterval() != null && !strategy.getBarInterval().isBlank()) {
            return strategy.getBarInterval();
        }
        List<StrategySubscription> subscriptions =
                subscriptionRepository.findByStrategyIdOrderByCreatedAtAsc(strategy.getId());
        for (int i = subscriptions.size() - 1; i >= 0; i--) {
            StrategySubscription subscription = subscriptions.get(i);
            if ("ACTIVE".equalsIgnoreCase(subscription.getStatus())) {
                return subscription.getBarInterval();
            }
        }
        return null;
    }
}
