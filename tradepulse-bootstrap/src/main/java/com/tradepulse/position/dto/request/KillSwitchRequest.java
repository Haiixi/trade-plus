package com.tradepulse.position.dto.request;

/**
 * 熔断开关（设计 API §5）。
 *
 * <p>action：TRIGGER（熔断，禁止开新仓）/ RESET（确认恢复）/ COOLDOWN（人工设置冷静期）。
 * minutes 仅 COOLDOWN 使用：1–10080，缺省 240。
 */
public record KillSwitchRequest(String action, String reason, Integer minutes) {
}
