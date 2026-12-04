package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.time.Instant;

import org.springframework.stereotype.Component;

import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.support.OrderOpeningGate;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.repo.RiskStateRepository;

import lombok.RequiredArgsConstructor;

/**
 * 熔断 / 冷静期开仓闸门（设计 §6）：只读查询风控状态与持仓，不产生副作用。
 *
 * <p>BUY 一律视为开仓；SELL 在数量不超过该账户该标的持有量时视为减仓，否则视为开仓。
 * 账户未熔断且不在冷静期直接放行，不查持仓。
 * 只依赖仓储而不依赖 RiskStateService（stateOf 会建行）与 PaperService，避免 Bean 循环依赖。
 */
@Component
@RequiredArgsConstructor
public class KillSwitchOrderOpeningGate implements OrderOpeningGate {

    private static final String SIDE_SELL = "SELL";

    private final RiskStateRepository riskStateRepository;
    private final PositionRepository positionRepository;

    @Override
    public String blockReason(Long accountId, String instrumentId, String side, BigDecimal quantity) {
        RiskState state = accountId == null ? null : riskStateRepository.findById(accountId).orElse(null);
        if (state == null || (!state.killed() && !inCooldown(state))) {
            return null;
        }
        if (reducing(side, accountId, instrumentId, quantity)) {
            return null;
        }
        if (state.killed()) {
            String reason = state.getKillReason() == null || state.getKillReason().isBlank()
                    ? "未记录"
                    : state.getKillReason();
            return "账户已熔断：" + reason + "，只允许减仓";
        }
        return "账户处于冷静期至 " + state.getCooldownUntil() + "，禁止开新仓";
    }

    private static boolean inCooldown(RiskState state) {
        Instant cooldownUntil = state.getCooldownUntil();
        return cooldownUntil != null && cooldownUntil.isAfter(Instant.now());
    }

    /** 减仓判定：SELL 且数量不超过当前持有量（PAPER 撮合不做空，持仓数量非负）。 */
    private boolean reducing(String side, Long accountId, String instrumentId, BigDecimal quantity) {
        if (!SIDE_SELL.equals(side)) {
            return false;
        }
        BigDecimal held = positionRepository
                .findByAccountIdAndInstrumentId(accountId, instrumentId)
                .map(Position::getQuantity)
                .orElse(BigDecimal.ZERO);
        return quantity != null && quantity.compareTo(held) <= 0;
    }
}
