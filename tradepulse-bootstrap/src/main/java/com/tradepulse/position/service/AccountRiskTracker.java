package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.repo.RiskStateRepository;

import lombok.RequiredArgsConstructor;

/**
 * 账户权益跟踪（设计 §6）：每次风控评估时更新 risk_states 的峰值与当日基线。
 *
 * <p>独立事务（REQUIRES_NEW，与 {@link RiskSnapshotWriter} 同理）：直接下单被拒时外层事务回滚，
 * 权益水位与触发的风控动作仍须落库。取或建直接走仓储，把行创建与水位更新放在同一事务里
 * （评估入口取状态的 {@link RiskStateService#stateOf} 已先行提交建行，此处只会命中已有行）。
 */
@Service
@RequiredArgsConstructor
public class AccountRiskTracker {

    private final RiskStateRepository repository;

    /** 只读观察结果：日亏损基线与权益峰值（供违规检测计算占比）。 */
    public record Observation(BigDecimal dayStartEquity, BigDecimal peakEquity, Instant peakAt) {
    }

    /**
     * 取或建 risk_states 行并更新跟踪水位：
     * <ul>
     *   <li>{@code equity_day} 不是今天（UTC）→ 当日基线重置为本次权益（新的一天重新起算）；</li>
     *   <li>{@code peak_equity} 为空或本次权益更大 → 更新峰值与 {@code peak_at}；</li>
     *   <li>写 {@code last_risk_tier}（只写不读，供后续监控使用）。</li>
     * </ul>
     * 连亏起点 {@code streak_reset_at} 只由人工 RESET 维护，这里不改动。
     *
     * <p>并发建行（A09）：持仓监控可能在下单链路已提交建行之前也走到这里，改用
     * {@code INSERT ... ON CONFLICT (account_id) DO NOTHING} 后重新读取，避免主键冲突。
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public Observation observe(Account account, BigDecimal equity, RiskTier tier) {
        RiskState state = repository
                .findById(account.getId())
                .orElseGet(
                        () -> {
                            repository.insertIfAbsent(account.getId());
                            return repository
                                    .findById(account.getId())
                                    .orElseThrow(
                                            () ->
                                                    new IllegalStateException(
                                                            "风控状态行创建失败：accountId="
                                                                    + account.getId()));
                        });
        Instant now = Instant.now();
        LocalDate today = LocalDate.now(ZoneOffset.UTC);

        BigDecimal dayStart = today.equals(state.getEquityDay()) && state.getDayStartEquity() != null
                ? state.getDayStartEquity()
                : equity;
        BigDecimal peak = state.getPeakEquity() == null || equity.compareTo(state.getPeakEquity()) > 0
                ? equity
                : state.getPeakEquity();
        Instant peakAt = state.getPeakEquity() == null || equity.compareTo(state.getPeakEquity()) > 0
                ? now
                : state.getPeakAt();

        state.setDayStartEquity(dayStart);
        state.setEquityDay(today);
        state.setPeakEquity(peak);
        state.setPeakAt(peakAt);
        state.setLastRiskTier(tier == null ? null : tier.name());
        state.setUpdatedAt(now);
        repository.save(state);
        return new Observation(dayStart, peak, peakAt);
    }
}
