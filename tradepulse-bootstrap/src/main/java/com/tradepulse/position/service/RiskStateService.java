package com.tradepulse.position.service;

import java.time.Instant;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.repo.RiskStateRepository;

import lombok.RequiredArgsConstructor;

/** 熔断与冷静期（设计 §6）；熔断触发时同步发 CRITICAL 提醒。 */
@Service
@RequiredArgsConstructor
public class RiskStateService {

    private final RiskStateRepository repository;
    private final AccountRepository accountRepository;
    private final AlertEventService alertEventService;

    @Transactional
    public RiskState stateOf(Long accountId) {
        return repository.findById(accountId).orElseGet(() -> repository.save(RiskState.initial(accountId)));
    }

    @Transactional
    public RiskState trigger(Long accountId, String reason) {
        RiskState state = stateOf(accountId);
        boolean fresh = !state.killed();
        if (fresh) {
            state.setKillTriggeredAt(Instant.now());
            state.setKillReason(reason == null || reason.isBlank() ? "手动熔断" : reason);
        }
        state.setUpdatedAt(Instant.now());
        RiskState saved = repository.save(state);
        if (fresh) {
            publishKill(saved);
        }
        return saved;
    }

    @Transactional
    public RiskState reset(Long accountId) {
        RiskState state = stateOf(accountId);
        state.setKillTriggeredAt(null);
        state.setKillReason(null);
        state.setCooldownUntil(null);
        state.setUpdatedAt(Instant.now());
        return repository.save(state);
    }

    @Transactional
    public RiskState cooldown(Long accountId, Instant until) {
        RiskState state = stateOf(accountId);
        state.setCooldownUntil(until);
        state.setUpdatedAt(Instant.now());
        return repository.save(state);
    }

    public boolean inCooldown(RiskState state) {
        return state.getCooldownUntil() != null && state.getCooldownUntil().isAfter(Instant.now());
    }

    private void publishKill(RiskState state) {
        accountRepository.findById(state.getAccountId()).ifPresent(account -> {
            try {
                alertEventService.publish(
                        account.getUserId(),
                        "RISK_LIMIT_BREACH",
                        AlertLevel.CRITICAL,
                        "账户已熔断",
                        "原因：" + state.getKillReason() + "；当前只允许减仓，需人工 RESET",
                        "{\"accountId\":" + state.getAccountId() + "}",
                        "kill-switch:" + state.getAccountId() + ":" + state.getKillTriggeredAt());
            } catch (RuntimeException ex) {
                // 提醒失败不影响熔断本身
            }
        });
    }
}
