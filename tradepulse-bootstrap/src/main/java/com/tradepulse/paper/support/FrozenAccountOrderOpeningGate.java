package com.tradepulse.paper.support;

import java.math.BigDecimal;

import org.springframework.stereotype.Component;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.OrderDirection;

import lombok.RequiredArgsConstructor;

/**
 * 冻结账户开仓闸门（需求 §4.3）：账户被用户手动冻结后，拦截一切新开仓与自动交易，
 * 只保留查看和平仓（减仓）。
 *
 * <p>与熔断闸门（{@link com.tradepulse.position.service.KillSwitchOrderOpeningGate}）相互独立：
 * 解冻不清除熔断，复位也不解冻。实现只做只读判断，不产生副作用；开仓 / 减仓判定
 * 复用 {@link OrderDirection#reducing}（显式开平标记优先，旧式请求按多头数量合计），
 * 口径与熔断闸门一致。
 */
@Component
@RequiredArgsConstructor
public class FrozenAccountOrderOpeningGate implements OrderOpeningGate {

    private final AccountRepository accountRepository;
    private final PositionRepository positionRepository;

    @Override
    public String blockReason(
            Long accountId,
            String instrumentId,
            String side,
            BigDecimal quantity,
            String positionEffect,
            String direction) {
        Account account = accountId == null ? null : accountRepository.findById(accountId).orElse(null);
        if (account == null || !Account.STATUS_FROZEN.equals(account.getStatus())) {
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
        String reason = account.getFrozenReason() == null || account.getFrozenReason().isBlank()
                ? "未记录"
                : account.getFrozenReason();
        return "账户已冻结：" + reason + "，只允许减仓；请先解冻";
    }
}
