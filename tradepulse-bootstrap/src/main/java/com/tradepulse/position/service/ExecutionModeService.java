package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.execution.ExecutionModeLock;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.position.domain.ExecutionAudit;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.repo.ExecutionAuditRepository;
import com.tradepulse.position.repo.ExecutionModeRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/** 执行模式解析与配置（设计 §9）：账户 > 策略 > 标的 逐级回退，默认 MANUAL。 */
@Service
@RequiredArgsConstructor
public class ExecutionModeService {

    public static final String ACTION_SWITCH = "MODE_SWITCH";
    public static final String ACTION_AUTO_EXECUTE = "AUTO_EXECUTE";

    private final AccountRepository accountRepository;
    private final ExecutionModeRepository modeRepository;
    private final ExecutionAuditRepository auditRepository;
    private final ExecutionModeLock executionModeLock;

    @Transactional(readOnly = true)
    public ExecutionMode resolve(Long accountId, Long strategyId, String instrumentId) {
        if (strategyId != null && instrumentId != null) {
            var exact = modeRepository.findByAccountIdAndStrategyIdAndInstrumentId(
                    accountId, strategyId, instrumentId);
            if (exact.isPresent()) {
                return exact.get();
            }
        }
        if (strategyId != null) {
            var byStrategy = modeRepository.findByAccountIdAndStrategyIdAndInstrumentIdIsNull(
                    accountId, strategyId);
            if (byStrategy.isPresent()) {
                return byStrategy.get();
            }
        }
        if (instrumentId != null && !instrumentId.isBlank()) {
            var byInstrument = modeRepository.findByAccountIdAndStrategyIdIsNullAndInstrumentId(
                    accountId, instrumentId);
            if (byInstrument.isPresent()) {
                return byInstrument.get();
            }
        }
        return modeRepository.findByAccountIdAndStrategyIdIsNullAndInstrumentIdIsNull(accountId)
                .orElseGet(() -> ExecutionMode.of(accountId, null, null));
    }

    @Transactional(readOnly = true)
    public Account requireAccount(Long userId, String accountPublicId) {
        java.util.UUID id;
        try {
            id = java.util.UUID.fromString(accountPublicId);
        } catch (IllegalArgumentException | NullPointerException ex) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "accountPublicId 非法");
        }
        return accountRepository.findByPublicIdAndUserId(id, userId)
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "账户不存在或不属于当前用户"));
    }

    /** 兼容入口：未显式提供 maxNotionalPerOrder（null/空白）时保持旧值不清除。 */
    @Transactional
    public ExecutionMode upsert(
            Account account,
            Long strategyId,
            String instrumentId,
            String mode,
            String maxNotionalPerOrder,
            Integer maxAutoOrdersPerDay,
            Boolean acknowledgedRisk) {
        return upsert(account, strategyId, instrumentId, mode, maxNotionalPerOrder, false,
                maxAutoOrdersPerDay, acknowledgedRisk);
    }

    /**
     * 写入执行模式行。{@code clearMaxNotionalPerOrder} 区分「未提供上限」（false，保持旧值）与
     * 「显式清空」（true 且上限为 null/空白时把 maxNotionalPerOrder 置空，覆盖共享行残留旧值）。
     */
    @Transactional
    public ExecutionMode upsert(
            Account account,
            Long strategyId,
            String instrumentId,
            String mode,
            String maxNotionalPerOrder,
            boolean clearMaxNotionalPerOrder,
            Integer maxAutoOrdersPerDay,
            Boolean acknowledgedRisk) {
        // F-29：与签发/消费共享账户级执行模式咨询锁，写者排他
        executionModeLock.lockExclusive(account.getId());
        ExecutionMode.Mode parsed;
        try {
            parsed = ExecutionMode.Mode.valueOf(mode == null ? "" : mode.trim().toUpperCase());
        } catch (IllegalArgumentException ex) {
            throw bad("mode 仅支持 MANUAL / AUTO / AUTO_LIMITED");
        }
        if (parsed != ExecutionMode.Mode.MANUAL && !Boolean.TRUE.equals(acknowledgedRisk)) {
            throw bad("切换到 AUTO / AUTO_LIMITED 前必须勾选风险声明（acknowledgedRisk=true）");
        }
        String normalizedInstrument = instrumentId == null || instrumentId.isBlank()
                ? null
                : instrumentId.trim();
        ExecutionMode entity = modeRepository
                .findByAccountIdAndStrategyIdAndInstrumentId(
                        account.getId(), strategyId, normalizedInstrument)
                .orElseGet(() -> ExecutionMode.of(account.getId(), strategyId, normalizedInstrument));
        entity.setMode(parsed.name());
        if (maxNotionalPerOrder != null && !maxNotionalPerOrder.isBlank()) {
            try {
                entity.setMaxNotionalPerOrder(new BigDecimal(maxNotionalPerOrder.trim()));
            } catch (NumberFormatException ex) {
                throw bad("maxNotionalPerOrder 不是合法十进制数");
            }
        } else if (clearMaxNotionalPerOrder) {
            // R36-3 / F-105：显式 null/空串清空旧值，避免共享执行模式行残留上限造成计划/执行不一致。
            entity.setMaxNotionalPerOrder(null);
        }
        if (maxAutoOrdersPerDay != null) {
            entity.setMaxAutoOrdersPerDay(Math.max(0, maxAutoOrdersPerDay));
        }
        entity.setAcknowledgedRisk(Boolean.TRUE.equals(acknowledgedRisk));
        entity.setUpdatedAt(Instant.now());
        ExecutionMode saved = modeRepository.save(entity);
        auditRepository.save(ExecutionAudit.of(
                account.getId(),
                null,
                ACTION_SWITCH,
                "mode=" + parsed.name()
                        + ";strategy=" + strategyId
                        + ";instrument=" + normalizedInstrument));
        return saved;
    }

    @Transactional(readOnly = true)
    public List<ExecutionMode> list(Account account) {
        return modeRepository.findByAccountId(account.getId());
    }

    /** 当日已自动执行笔数（用于 AUTO_LIMITED 限额）。 */
    @Transactional(readOnly = true)
    public long autoExecutionsToday(Long accountId) {
        Instant dayStart = LocalDate.now(ZoneOffset.UTC).atStartOfDay().toInstant(ZoneOffset.UTC);
        return auditRepository.countByAccountIdAndActionAndCreatedAtAfter(
                accountId, ACTION_AUTO_EXECUTE, dayStart);
    }

    @Transactional
    public void auditAutoExecute(Long accountId, Long planId, String detail) {
        auditRepository.save(ExecutionAudit.of(accountId, planId, ACTION_AUTO_EXECUTE, detail));
    }

    private static ApiException bad(String message) {
        // 调用点传入的 message 均为中文文案，直接透传为中文消息
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message)
                .withMessageZh(message);
    }
}
