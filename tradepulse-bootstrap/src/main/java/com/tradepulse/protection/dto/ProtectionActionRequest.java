package com.tradepulse.protection.dto;

public record ProtectionActionRequest(
        String action,
        String reason,
        Boolean acknowledgeUnknownLegs) {

    public ProtectionActionRequest(String action, String reason) {
        this(action, reason, null);
    }

    /** 未提供时默认 false（R29 C4）。 */
    public boolean acknowledgesUnknownLegs() {
        return Boolean.TRUE.equals(acknowledgeUnknownLegs);
    }
}
