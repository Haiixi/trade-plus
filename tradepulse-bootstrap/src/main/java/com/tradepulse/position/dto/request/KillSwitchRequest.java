package com.tradepulse.position.dto.request;

/** 熔断开关（设计 API §5）。 */
public record KillSwitchRequest(String action, String reason) {
}
