package com.tradepulse.trade.service;

import java.time.Instant;
import java.util.List;
import java.util.stream.Collectors;

import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.domain.TradeTaskLog;
import com.tradepulse.trade.domain.TradeTaskSchedule;
import com.tradepulse.trade.dto.request.EnableTradeTaskRequest;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 交易定时开启与有效期（T13）：
 * <ul>
 *   <li>到达计划开启时间：仅模拟账户自动开启；实盘需手动开启（写一条警告日志，避免误导）；</li>
 *   <li>到达有效期：自动关闭交易（沿用单个关闭逻辑，撤销未成交挂单，持仓保留）。</li>
 * </ul>
 * 定时开启每个任务只尝试一次（auto_start_attempted_at），避免校验失败后每分钟重试刷屏；
 * 用户修改计划时间会清空该标记。单实例设计，与现有轮询任务一致。
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class TradeTaskScheduleJob {

    private final TradeTaskRepository taskRepository;
    private final TradeTaskLogRepository logRepository;
    private final AccountRepository accountRepository;
    private final UserRepository userRepository;
    private final TradeTaskService tradeTaskService;

    @Scheduled(fixedDelayString = "${tradepulse.trade.schedule-poll-millis:60000}")
    public void poll() {
        Instant now = Instant.now();
        for (TradeTask task : taskRepository
                .findByEnabledFalseAndArchivedFalseAndScheduledStartAtLessThanEqualAndAutoStartAttemptedAtIsNull(now)) {
            if (!TradeTaskSchedule.startDue(task, now)) {
                continue;
            }
            autoStart(task, now);
        }
        for (TradeTask task : taskRepository
                .findByEnabledTrueAndArchivedFalseAndExpiresAtLessThanEqual(now)) {
            if (!TradeTaskSchedule.expireDue(task, now)) {
                continue;
            }
            expire(task);
        }
    }

    private void autoStart(TradeTask task, Instant now) {
        Account account = accountRepository.findById(task.getAccountId()).orElse(null);
        if (account == null) {
            markAttempted(task, now);
            log.warn("定时开启跳过：交易 {} 的账户不存在", task.getPublicId());
            return;
        }
        if (!"PAPER".equals(account.getMode())) {
            markAttempted(task, now);
            logRepository.save(TradeTaskLog.warn(
                    task.getId(), task.getUserId(), TradeTaskLog.EVENT_SCHEDULED_START,
                    "定时开启未执行：实盘账户需手动开启交易"));
            return;
        }
        AuthUserPrincipal principal = principalOf(task);
        if (principal == null) {
            markAttempted(task, now);
            log.warn("定时开启跳过：交易 {} 的用户不存在", task.getPublicId());
            return;
        }
        try {
            EnableTradeTaskResponse response = tradeTaskService.enable(
                    principal, task.getPublicId().toString(), new EnableTradeTaskRequest(true));
            if (response.ok()) {
                logRepository.save(TradeTaskLog.of(
                        task.getId(), task.getUserId(), TradeTaskLog.EVENT_SCHEDULED_START,
                        "定时开启：到达计划时间，已自动开启"));
            } else {
                String reasons = response.failures().stream()
                        .map(EnableTradeTaskResponse.Failure::messageZh)
                        .filter(text -> text != null && !text.isBlank())
                        .collect(Collectors.joining("；"));
                logRepository.save(TradeTaskLog.warn(
                        task.getId(), task.getUserId(), TradeTaskLog.EVENT_SCHEDULED_START,
                        "定时开启失败：" + (reasons.isBlank() ? "未通过开启校验" : reasons)));
            }
        } catch (RuntimeException ex) {
            log.warn("定时开启失败：交易 {}：{}", task.getPublicId(), ex.getMessage());
            logRepository.save(TradeTaskLog.warn(
                    task.getId(), task.getUserId(), TradeTaskLog.EVENT_SCHEDULED_START,
                    "定时开启失败：" + abbreviate(ex.getMessage(), 200)));
        } finally {
            markAttempted(task, now);
        }
    }

    private void expire(TradeTask task) {
        AuthUserPrincipal principal = principalOf(task);
        if (principal == null) {
            log.warn("到期关闭跳过：交易 {} 的用户不存在", task.getPublicId());
            return;
        }
        try {
            tradeTaskService.disable(principal, task.getPublicId().toString(), false);
            logRepository.save(TradeTaskLog.of(
                    task.getId(), task.getUserId(), TradeTaskLog.EVENT_SCHEDULED_EXPIRED,
                    "有效期已到，自动关闭交易（持仓保留）"));
        } catch (RuntimeException ex) {
            log.warn("到期关闭失败：交易 {}：{}", task.getPublicId(), ex.getMessage());
        }
    }

    private AuthUserPrincipal principalOf(TradeTask task) {
        User user = userRepository.findById(task.getUserId()).orElse(null);
        return user == null
                ? null
                : new AuthUserPrincipal(user.getPublicId(), user.getId(), user.getRole(),
                        user.getTokenVersion());
    }

    /** 重新加载后写入尝试时间，避免覆盖 enable/disable 在同一事务里的其它字段。 */
    private void markAttempted(TradeTask task, Instant now) {
        taskRepository.findById(task.getId()).ifPresent(fresh -> {
            fresh.setAutoStartAttemptedAt(now);
            taskRepository.save(fresh);
        });
    }

    private static String abbreviate(String text, int max) {
        if (text == null) {
            return "未知错误";
        }
        return text.length() <= max ? text : text.substring(0, max) + "…";
    }
}
