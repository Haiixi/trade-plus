package com.tradepulse.position.service;

import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.List;

import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.execution.ExecutionModeLock;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.position.domain.ExecutionAudit;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.repo.ExecutionAuditRepository;
import com.tradepulse.position.repo.ExecutionModeRepository;

import lombok.extern.slf4j.Slf4j;

/**
 * 执行模式强制降级（需求 §6.1 第 5 / 6 条）：熔断、连续被风控拒绝时把 AUTO / AUTO_LIMITED
 * 压回 MANUAL，并逐行写 {@code FORCE_MANUAL} 审计。
 *
 * <p>写操作全部用独立事务（REQUIRES_NEW）：调用方（熔断链路 / 自动执行被拒）的外层事务
 * 会回滚或已提交，降级与审计必须先行保留。只做降级，不做恢复——人工 RESET 熔断
 * <b>不恢复</b>原来的模式（安全方向），用户需要自行重新开启 AUTO / AUTO_LIMITED。
 */
@Service
@Slf4j
public class ExecutionModeGuard {

    public static final String ACTION_FORCE_MANUAL = "FORCE_MANUAL";

    private static final DateTimeFormatter EVENT_KEY_MINUTE =
            DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmm").withZone(ZoneOffset.UTC);

    private final ExecutionModeRepository modeRepository;
    private final ExecutionAuditRepository auditRepository;
    private final AccountRepository accountRepository;
    private final AlertEventService alertEventService;
    private final ExecutionModeLock executionModeLock;
    /** 告警专用：REQUIRES_NEW 独立事务，告警失败只回滚告警本身，不得牵连降级与审计。 */
    private final TransactionTemplate alertTx;

    public ExecutionModeGuard(
            ExecutionModeRepository modeRepository,
            ExecutionAuditRepository auditRepository,
            AccountRepository accountRepository,
            AlertEventService alertEventService,
            ExecutionModeLock executionModeLock,
            PlatformTransactionManager transactionManager) {
        this.modeRepository = modeRepository;
        this.auditRepository = auditRepository;
        this.accountRepository = accountRepository;
        this.alertEventService = alertEventService;
        this.executionModeLock = executionModeLock;
        TransactionTemplate template = new TransactionTemplate(transactionManager);
        template.setPropagationBehavior(TransactionDefinition.PROPAGATION_REQUIRES_NEW);
        this.alertTx = template;
    }

    /**
     * 熔断降级：把该账户下所有 {@code mode <> MANUAL} 的执行模式行改为 MANUAL（更新 updated_at），
     * 每改一行写一条 {@code FORCE_MANUAL} 审计；没有需要改的行就不写审计。冷静期不走这里
     * （需求只约定「熔断期间」失效）。
     *
     * @return 实际降级的行数（仅用于日志）
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public int forceManualForAccount(Long accountId, String reason) {
        // F-29：与签发/消费共享账户级执行模式咨询锁，写者排他（REQUIRES_NEW 内同样在事务最前面）
        executionModeLock.lockExclusive(accountId);
        List<ExecutionMode> modes = modeRepository.findByAccountId(accountId);
        int changed = 0;
        for (ExecutionMode mode : modes) {
            if (mode.modeEnum() == ExecutionMode.Mode.MANUAL) {
                continue;
            }
            String from = mode.getMode();
            mode.setMode(ExecutionMode.Mode.MANUAL.name());
            mode.setUpdatedAt(Instant.now());
            modeRepository.save(mode);
            auditRepository.save(ExecutionAudit.of(
                    accountId,
                    null,
                    ACTION_FORCE_MANUAL,
                    "reason=" + safe(reason)
                            + ";from=" + from
                            + ";strategy=" + (mode.getStrategyId() == null ? "-" : mode.getStrategyId())
                            + ";instrument=" + blankToDash(mode.getInstrumentId())));
            changed++;
        }
        if (changed > 0) {
            log.info("kill-switch forced execution modes to MANUAL: accountId={}, rows={}", accountId, changed);
        }
        return changed;
    }

    /**
     * 连续被拒降级（需求 §6.1 第 6 条）：降级「让自动执行成为可能的那一行」——
     * 优先账户 + 标的行（存在且非 MANUAL），否则账户默认行（存在且非 MANUAL）；
     * 两者都已是 MANUAL 或都不存在则不做任何事。降级发生时发一条
     * {@code RISK_LIMIT_BREACH}（WARN）提醒给账户属主，发布失败只记日志。
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void forceManualForScope(
            Long accountId, String instrumentId, String reason,
            long consecutiveRejections, int threshold) {
        // F-29：与签发/消费共享账户级执行模式咨询锁，写者排他（REQUIRES_NEW 内同样在事务最前面）
        executionModeLock.lockExclusive(accountId);
        ExecutionMode target = modeRepository
                .findByAccountIdAndStrategyIdIsNullAndInstrumentId(accountId, instrumentId)
                .orElse(null);
        if (target == null || target.modeEnum() == ExecutionMode.Mode.MANUAL) {
            target = modeRepository
                    .findByAccountIdAndStrategyIdIsNullAndInstrumentIdIsNull(accountId)
                    .orElse(null);
        }
        if (target == null || target.modeEnum() == ExecutionMode.Mode.MANUAL) {
            return;
        }
        String from = target.getMode();
        target.setMode(ExecutionMode.Mode.MANUAL.name());
        target.setUpdatedAt(Instant.now());
        modeRepository.save(target);
        auditRepository.save(ExecutionAudit.of(
                accountId,
                null,
                ACTION_FORCE_MANUAL,
                "reason=" + safe(reason)
                        + ";from=" + from
                        + ";strategy=" + (target.getStrategyId() == null ? "-" : target.getStrategyId())
                        + ";instrument=" + blankToDash(target.getInstrumentId())));
        log.info("consecutive auto rejections forced execution mode to MANUAL: accountId={}, instrument={}, from={}",
                accountId, instrumentId, from);
        publishDowngradeAlert(accountId, instrumentId, reason, consecutiveRejections, threshold);
    }

    /**
     * 告警在自己的 REQUIRES_NEW 事务里发布：{@code publish} 是 REQUIRED，直接在本方法
     * （REQUIRES_NEW）事务里调用的话，一旦抛 RuntimeException 事务会被标记 rollback-only，
     * 降级与审计一起丢、并向外冒 {@code UnexpectedRollbackException} 顶掉原 422。
     * 告警失败只回滚告警本身，降级不受影响。
     */
    private void publishDowngradeAlert(
            Long accountId, String instrumentId, String reason,
            long consecutiveRejections, int threshold) {
        accountRepository.findById(accountId).ifPresent(account -> {
            try {
                alertTx.executeWithoutResult(status -> alertEventService.publish(
                        account.getUserId(),
                        "RISK_LIMIT_BREACH",
                        AlertLevel.WARN,
                        "自动执行已降级为 MANUAL：" + instrumentId,
                        "连续 " + consecutiveRejections + " 次自动单被风控拒绝（阈值 " + threshold
                                + "），最近一次原因：" + safe(reason) + "；已自动降级为 MANUAL，确认后可重新开启",
                        "{\"accountId\":" + accountId
                                + ",\"instrumentId\":\"" + instrumentId
                                + "\",\"consecutiveRejections\":" + consecutiveRejections
                                + ",\"lastReason\":\"" + safe(reason).replace("\"", "'")
                                + "\"}",
                        "auto-exec-manual:" + accountId + ":" + instrumentId
                                + ":" + EVENT_KEY_MINUTE.format(Instant.now())));
            } catch (RuntimeException ex) {
                log.warn("failed to publish auto-exec downgrade alert: accountId={}, instrument={}",
                        accountId, instrumentId, ex);
            }
        });
    }

    private static String safe(String reason) {
        return reason == null || reason.isBlank() ? "未记录" : reason;
    }

    private static String blankToDash(String value) {
        return value == null || value.isBlank() ? "-" : value;
    }
}
