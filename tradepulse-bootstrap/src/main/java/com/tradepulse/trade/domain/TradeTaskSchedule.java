package com.tradepulse.trade.domain;

import java.time.Instant;

import org.springframework.http.HttpStatus;

import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

/**
 * 交易定时开启与有效期（T13）的规则：
 * <ul>
 *   <li>计划开启时间与有效期可单独设置；同时设置时有效期必须晚于开启时间；</li>
 *   <li>有效期必须是未来时间，避免创建即过期；</li>
 *   <li>定时开启只对模拟账户自动执行，实盘需手动开启；到期关闭对两类账户都执行。</li>
 * </ul>
 */
public final class TradeTaskSchedule {

    private TradeTaskSchedule() {
    }

    public static void validate(Instant scheduledStartAt, Instant expiresAt, Instant now) {
        if (scheduledStartAt != null && expiresAt != null
                && !expiresAt.isAfter(scheduledStartAt)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "expiresAt must be after scheduledStartAt")
                    .withMessageZh("有效期必须晚于定时开启时间");
        }
        if (expiresAt != null && !expiresAt.isAfter(now)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "expiresAt must be in the future")
                    .withMessageZh("有效期必须晚于当前时间");
        }
    }

    /** 是否到达定时开启时间（仅未开启、未尝试过、未过期）。 */
    public static boolean startDue(TradeTask task, Instant now) {
        return task.getScheduledStartAt() != null
                && task.getAutoStartAttemptedAt() == null
                && !task.isEnabled()
                && !task.isArchived()
                && !task.getScheduledStartAt().isAfter(now)
                && (task.getExpiresAt() == null || task.getExpiresAt().isAfter(now));
    }

    /** 是否到达有效期。 */
    public static boolean expireDue(TradeTask task, Instant now) {
        return task.getExpiresAt() != null
                && task.isEnabled()
                && !task.isArchived()
                && !task.getExpiresAt().isAfter(now);
    }
}
