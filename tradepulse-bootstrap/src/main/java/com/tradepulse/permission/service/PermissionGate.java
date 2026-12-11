package com.tradepulse.permission.service;

import java.math.BigDecimal;

import org.springframework.stereotype.Service;

import com.tradepulse.permission.domain.PermissionPayload;
import com.tradepulse.position.domain.Side;

/**
 * 入场权限闸门（B31/B32）：预检与执行共用同一套判定。
 *
 * <p>旧信号 {@code permission == null} 必须放行（Track A payload 兼容契约）；
 * 有权限块时，方向禁止返回 {@code DIRECTION_VETOED}，状态不可交易 / 仓位为 0
 * 返回 {@code MTF_PERMISSION}。放行时把 0..1 的仓位乘数交给计划侧。
 */
@Service
public class PermissionGate {

    public record Decision(
            boolean allowed,
            String code,
            String reason,
            String state,
            BigDecimal sizeMultiplier) {

        public static Decision allow(PermissionPayload permission) {
            return new Decision(
                    true,
                    null,
                    permission == null ? null : permission.reason(),
                    permission == null ? null : permission.state(),
                    permission == null ? BigDecimal.ONE : permission.sizeMultiplier());
        }

        public static Decision deny(String code, String reason, PermissionPayload permission) {
            return new Decision(
                    false,
                    code,
                    reason,
                    permission == null ? null : permission.state(),
                    permission == null ? BigDecimal.ZERO : permission.sizeMultiplier());
        }
    }

    public Decision evaluate(PermissionPayload permission, Side side) {
        if (permission == null) {
            return Decision.allow(null);
        }
        boolean longSide = side == Side.LONG;
        if (!permission.allows(longSide)) {
            String code = "VETO_LONG".equals(permission.state()) || "VETO_SHORT".equals(permission.state())
                    ? "DIRECTION_VETOED"
                    : "MTF_PERMISSION";
            return Decision.deny(
                    code,
                    permission.state() + "："
                            + (longSide ? "禁止做多" : "禁止做空")
                            + (permission.reason() == null ? "" : "；" + permission.reason()),
                    permission);
        }
        if (permission.sizeMultiplier() == null || permission.sizeMultiplier().signum() <= 0) {
            return Decision.deny(
                    "MTF_PERMISSION",
                    permission.state() + "：仓位乘数为 0，只观察",
                    permission);
        }
        if ("OBSERVE".equals(permission.state())) {
            return Decision.deny("MTF_PERMISSION", "OBSERVE：只观察", permission);
        }
        return Decision.allow(permission);
    }
}
