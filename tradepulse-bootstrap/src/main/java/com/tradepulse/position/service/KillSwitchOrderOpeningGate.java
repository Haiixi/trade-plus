package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.time.Instant;

import org.springframework.stereotype.Component;

import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.support.OrderOpeningGate;
import com.tradepulse.position.domain.OrderDirection;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.repo.RiskStateRepository;

import lombok.RequiredArgsConstructor;

/**
 * 熔断 / 冷静期开仓闸门（设计 §6）：只读查询风控状态与持仓，不产生副作用。
 *
 * <p>开仓 / 减仓判定共用 {@link OrderDirection}（需求 A12）：显式 {@code positionEffect}
 * 优先（CLOSE 放行、OPEN 拦截）；旧式请求保持「BUY 开仓、SELL 且数量不超过该账户该标的
 * 多头持有量合计时减仓」。账户未熔断且不在冷静期直接放行，不查持仓。
 * 只依赖仓储而不依赖 RiskStateService（stateOf 会建行）与 PaperService，避免 Bean 循环依赖。
 */
@Component
@RequiredArgsConstructor
public class KillSwitchOrderOpeningGate implements OrderOpeningGate {

    private final RiskStateRepository riskStateRepository;
    private final PositionRepository positionRepository;

    @Override
    public String blockReason(
            Long accountId,
            String instrumentId,
            String side,
            BigDecimal quantity,
            String positionEffect,
            String direction) {
        RiskState state = accountId == null ? null : riskStateRepository.findById(accountId).orElse(null);
        if (state == null || (!state.killed() && !inCooldown(state))) {
            return null;
        }
        // 显式 CLOSE 直接放行，不查持仓；旧式请求才需要持有量（所有资金桶多头之和）
        BigDecimal held = positionEffect == null || positionEffect.isBlank()
                ? OrderDirection.heldLongQuantity(
                        positionRepository.findAllByAccountIdAndInstrumentId(accountId, instrumentId))
                : BigDecimal.ZERO;
        if (OrderDirection.reducing(side, positionEffect, quantity, held)) {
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
}
