package com.tradepulse.position.service;

import java.util.LinkedHashMap;
import java.util.Map;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.position.domain.RiskLimit;
import com.tradepulse.position.domain.RiskLimitItem;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.TieredLimit;
import com.tradepulse.position.repo.RiskLimitItemRepository;
import com.tradepulse.position.repo.RiskLimitRepository;

import lombok.RequiredArgsConstructor;

/**
 * 限额生效链：系统默认 ← 用户覆盖 ← 账户覆盖（逐键合并，后者优先）。
 */
@Service
@RequiredArgsConstructor
public class RiskLimitService {

    public static final String SCOPE_SYSTEM = "SYSTEM";
    public static final String SCOPE_USER = "USER";
    public static final String SCOPE_ACCOUNT = "ACCOUNT";

    private final RiskLimitRepository limitRepository;
    private final RiskLimitItemRepository itemRepository;

    @Transactional(readOnly = true)
    public RiskLimits effective(Long userId, Long accountId) {
        RiskLimits result = RiskLimits.defaults();
        result = result.merge(load(SCOPE_USER, userId));
        result = result.merge(load(SCOPE_ACCOUNT, accountId));
        return result;
    }

    /**
     * 覆盖项的上级基准（校验「覆盖只能更严」用）：USER 覆盖以系统默认为上级；
     * ACCOUNT 覆盖以「系统默认 ← 用户覆盖」合并后的结果为上级。
     */
    @Transactional(readOnly = true)
    public RiskLimits parentOf(String scope, Long userId) {
        RiskLimits base = RiskLimits.defaults();
        if (SCOPE_ACCOUNT.equals(scope)) {
            base = base.merge(load(SCOPE_USER, userId));
        }
        return base;
    }

    @Transactional
    public RiskLimits update(String scope, Long ownerId, Map<String, TieredLimit> overrides) {
        if (overrides == null || overrides.isEmpty()) {
            throw new IllegalArgumentException("覆盖项不能为空");
        }
        RiskLimit head = limitRepository.findByScopeAndOwnerId(scope, ownerId)
                .orElseGet(() -> limitRepository.save(RiskLimit.of(scope, ownerId)));
        itemRepository.deleteByLimitId(head.getId());
        itemRepository.flush();
        for (Map.Entry<String, TieredLimit> entry : overrides.entrySet()) {
            itemRepository.save(RiskLimitItem.of(head.getId(), entry.getKey(), entry.getValue()));
        }
        head.touch();
        limitRepository.save(head);
        return RiskLimits.defaults().merge(load(scope, ownerId));
    }

    private RiskLimits load(String scope, Long ownerId) {
        if (ownerId == null) {
            return new RiskLimits(Map.of());
        }
        return limitRepository.findByScopeAndOwnerId(scope, ownerId)
                .map(head -> {
                    Map<String, TieredLimit> map = new LinkedHashMap<>();
                    for (RiskLimitItem item : itemRepository.findByLimitId(head.getId())) {
                        map.put(item.getLimitKey(), item.toLimit());
                    }
                    return new RiskLimits(map);
                })
                .orElseGet(() -> new RiskLimits(Map.of()));
    }
}
