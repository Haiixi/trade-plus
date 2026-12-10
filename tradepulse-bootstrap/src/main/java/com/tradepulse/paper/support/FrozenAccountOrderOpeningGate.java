package com.tradepulse.paper.support;

import java.math.BigDecimal;

import org.springframework.stereotype.Component;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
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
 * 复用 {@link OrderDirection#reducing}，口径与熔断闸门一致。
 */
@Component
@RequiredArgsConstructor
public class FrozenAccountOrderOpeningGate implements OrderOpeningGate {

    private final AccountRepository accountRepository;
    private final PositionRepository positionRepository;

    @Override
    public String blockReason(Long accountId, String instrumentId, String side, BigDecimal quantity) {
        Account account = accountId == null ? null : accountRepository.findById(accountId).orElse(null);
        if (account == null || !Account.STATUS_FROZEN.equals(account.getStatus())) {
            return null;
        }
        BigDecimal held = positionRepository
                .findByAccountIdAndInstrumentId(accountId, instrumentId)
                .map(Position::getQuantity)
                .orElse(BigDecimal.ZERO);
        if (OrderDirection.reducing(side, quantity, held)) {
            return null;
        }
        String reason = account.getFrozenReason() == null || account.getFrozenReason().isBlank()
                ? "未记录"
                : account.getFrozenReason();
        return "账户已冻结：" + reason + "，只允许减仓；请先解冻";
    }
}
