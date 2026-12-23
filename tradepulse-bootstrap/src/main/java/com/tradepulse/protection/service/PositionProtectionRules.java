package com.tradepulse.protection.service;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;

import com.tradepulse.protection.domain.PositionProtection;
import com.tradepulse.protection.domain.ProtectionLeg;

/**
 * 保护动作前置规则（R29 F-58）：GET allowedActions 与 POST 动作执行共用同一判定，
 * 保证「GET 显示可用 ⇒ POST 不会因前置条件 409」。
 *
 * <p>GET 规则只覆盖静态前置（状态、持仓、在途平仓/挂单/待核对意图、腿状态）；
 * 运行时前置（VENUE_POSITION_MISMATCH / POSITION_CHANGED / BUCKET_CHANGED /
 * MARK_PRICE_UNAVAILABLE / REAL_ADMISSION_FAILED 等需要交易所或现价的判断）GET 无法预判，
 * 仍由 POST 执行器返回 409/失败记录。
 */
public final class PositionProtectionRules {

    /** 无法从交易所确认是否已创建/撤销的腿：只能人工确认后收敛。 */
    public static final Set<String> UNKNOWN_LEG_STATUSES = Set.of(
            "SUBMITTING", "UNKNOWN", "CANCEL_UNKNOWN");

    /** MARK_RESOLVED 必须拒绝对其收敛的非终态腿（不可人工确认）。 */
    public static final Set<String> MARK_RESOLVED_BLOCKING_LEG_STATUSES = Set.of(
            "PENDING", "OPEN", "TRIGGERED", "CANCEL_PENDING");

    private PositionProtectionRules() {
    }

    public static boolean canRearm(
            String status,
            boolean hasPosition,
            boolean hasInFlightCloseOrder,
            boolean hasInFlightFallback,
            boolean hasUnknownLegs) {
        return PositionProtection.REARMABLE_STATUSES.contains(status)
                && hasPosition
                && !hasInFlightCloseOrder
                && !hasInFlightFallback
                && !hasUnknownLegs;
    }

    public static boolean canFallbackClose(
            String status, boolean hasPosition, boolean blockedByInFlightState) {
        return !PositionProtection.TERMINAL_STATUSES.contains(status)
                && hasPosition
                && !blockedByInFlightState;
    }

    public static boolean canAcceptAlertOnly(String status) {
        return !PositionProtection.TERMINAL_STATUSES.contains(status)
                && !PositionProtection.STATUS_FALLBACK_CLOSE.equals(status);
    }

    public static boolean canMarkResolved(String status, boolean hasPosition, List<ProtectionLeg> legs) {
        return !PositionProtection.TERMINAL_STATUSES.contains(status)
                && !hasPosition
                && !hasBlockingLegs(legs)
                && unknownLegs(legs).isEmpty();
    }

    public static boolean hasBlockingLegs(List<ProtectionLeg> legs) {
        if (legs == null) {
            return false;
        }
        return legs.stream().anyMatch(leg ->
                leg.getStatus() != null
                        && MARK_RESOLVED_BLOCKING_LEG_STATUSES.contains(leg.getStatus()));
    }

    public static List<ProtectionLeg> unknownLegs(List<ProtectionLeg> legs) {
        List<ProtectionLeg> result = new ArrayList<>();
        if (legs == null) {
            return result;
        }
        for (ProtectionLeg leg : legs) {
            if (leg.getStatus() != null && UNKNOWN_LEG_STATUSES.contains(leg.getStatus())) {
                result.add(leg);
            }
        }
        return result;
    }
}
