package com.tradepulse.position.service;

import java.time.Instant;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.repo.RiskStateRepository;

import lombok.RequiredArgsConstructor;

/** 熔断与冷静期（设计 §6）。 */
@Service
@RequiredArgsConstructor
public class RiskStateService {

    private final RiskStateRepository repository;

    @Transactional
    public RiskState stateOf(Long accountId) {
        return repository.findById(accountId).orElseGet(() -> repository.save(RiskState.initial(accountId)));
    }

    @Transactional
    public RiskState trigger(Long accountId, String reason) {
        RiskState state = stateOf(accountId);
        if (!state.killed()) {
            state.setKillTriggeredAt(Instant.now());
            state.setKillReason(reason == null || reason.isBlank() ? "手动熔断" : reason);
        }
        state.setUpdatedAt(Instant.now());
        return repository.save(state);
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
}
