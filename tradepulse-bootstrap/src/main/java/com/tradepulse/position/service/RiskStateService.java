package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;

import org.springframework.context.ApplicationEventPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.repo.RiskStateRepository;

import lombok.RequiredArgsConstructor;

/**
 * 熔断与冷静期（设计 §6）；熔断触发时同步发 CRITICAL 提醒，自动冷静期发 WARN 提醒。
 *
 * <p>{@link #trigger} 与 {@link #cooldown} 用独立事务（REQUIRES_NEW）：下单链路在
 * {@code @Transactional} 事务里评估并被拒时外层会回滚，风控动作必须先行提交生效。
 */
@Service
@RequiredArgsConstructor
public class RiskStateService {

    private final RiskStateRepository repository;
    private final AccountRepository accountRepository;
    private final AlertEventService alertEventService;
    private final ApplicationEventPublisher eventPublisher;

    /**
     * 取或建风控状态行。独立事务（REQUIRES_NEW）：评估入口在外层事务里先取状态，
     * 随后的权益跟踪 / 自动触发都是 REQUIRES_NEW 写同一行——建行必须先行提交，
     * 否则新账户首次评估会因「外层未提交的插入对新事务不可见」触发主键冲突。
     *
     * <p>并发建行（A09）：持仓监控与下单链路可能同时为新账户建行，改用
     * {@code INSERT ... ON CONFLICT (account_id) DO NOTHING} 后重新读取，
     * 不再依赖「先查再插」的竞态窗口。
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public RiskState stateOf(Long accountId) {
        return repository
                .findById(accountId)
                .orElseGet(
                        () -> {
                            repository.insertIfAbsent(accountId);
                            return repository
                                    .findById(accountId)
                                    .orElseThrow(
                                            () ->
                                                    new IllegalStateException(
                                                            "风控状态行创建失败：accountId=" + accountId));
                        });
    }

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public RiskState trigger(Long accountId, String reason) {
        return trigger(accountId, reason, true).state();
    }

    /** 触发结果：落库后的状态 + 本次是否「从无到有」首次触发（供告警只在新触发时发送）。 */
    public record TriggerOutcome(RiskState state, boolean fresh) {
    }

    /**
     * 触发熔断；{@code notify = false} 时不发 {@code RISK_LIMIT_BREACH} 事件
     * （监控链路统一发 {@code DRAWDOWN_ALERT}，由调用方自行发布，避免同一次超限双告警）。
     *
     * <p>首次触发（fresh）时发布 {@link KillSwitchTriggeredEvent}：提交后由监听器把该账户
     * 执行模式强制降级为 MANUAL（需求 §6.1 第 5 条）；已熔断账户重复 TRIGGER 不发布。
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public TriggerOutcome trigger(Long accountId, String reason, boolean notify) {
        RiskState state = stateOf(accountId);
        boolean fresh = !state.killed();
        if (fresh) {
            state.setKillTriggeredAt(Instant.now());
            state.setKillReason(reason == null || reason.isBlank() ? "手动熔断" : reason);
        }
        state.setUpdatedAt(Instant.now());
        RiskState saved = repository.save(state);
        if (fresh) {
            eventPublisher.publishEvent(new KillSwitchTriggeredEvent(
                    accountId, saved.getKillReason(), saved.getKillTriggeredAt()));
        }
        if (fresh && notify) {
            publishKill(saved);
        }
        return new TriggerOutcome(saved, fresh);
    }

    /**
     * 人工 RESET = 确认恢复：清空熔断与冷静期之外，同时把跟踪水位对齐当前权益——
     * 峰值与当日基线重置为当前权益、连亏计数起点置为当前时间。否则亏损仍然超限时，
     * 恢复后的下一次评估会立刻再次触发，RESET 形同虚设。
     *
     * @param currentEquity 当前权益（峰值 / 当日基线的新值；为空时跳过水位重置，只清状态）
     */
    @Transactional
    public RiskState reset(Long accountId, BigDecimal currentEquity) {
        RiskState state = stateOf(accountId);
        state.setKillTriggeredAt(null);
        state.setKillReason(null);
        state.setCooldownUntil(null);
        if (currentEquity != null) {
            Instant now = Instant.now();
            state.setPeakEquity(currentEquity);
            state.setPeakAt(now);
            state.setDayStartEquity(currentEquity);
            state.setEquityDay(LocalDate.now(ZoneOffset.UTC));
            state.setStreakResetAt(now);
        }
        state.setUpdatedAt(Instant.now());
        return repository.save(state);
    }

    /**
     * 设置冷静期：已有更晚的 {@code cooldown_until} 时保留更晚的（不覆盖长冷静期）；
     * 落库后发一条 WARN 提醒（eventKey {@code cooldown:{accountId}:{cooldownUntil}}），
     * 提醒失败不影响状态写入。
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public RiskState cooldown(Long accountId, Instant until, String reason) {
        RiskState state = stateOf(accountId);
        Instant effective = until;
        if (state.getCooldownUntil() != null
                && (effective == null || state.getCooldownUntil().isAfter(effective))) {
            effective = state.getCooldownUntil();
        }
        state.setCooldownUntil(effective);
        state.setUpdatedAt(Instant.now());
        RiskState saved = repository.save(state);
        publishCooldown(saved, reason);
        return saved;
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

    private void publishCooldown(RiskState state, String reason) {
        accountRepository.findById(state.getAccountId()).ifPresent(account -> {
            try {
                alertEventService.publish(
                        account.getUserId(),
                        "RISK_LIMIT_BREACH",
                        AlertLevel.WARN,
                        "账户进入冷静期",
                        "原因：" + (reason == null || reason.isBlank() ? "未记录" : reason)
                                + "；冷静期至 " + state.getCooldownUntil() + "，期间禁止开新仓",
                        "{\"accountId\":" + state.getAccountId() + "}",
                        "cooldown:" + state.getAccountId() + ":" + state.getCooldownUntil());
            } catch (RuntimeException ex) {
                // 提醒失败不影响冷静期写入
            }
        });
    }
}
