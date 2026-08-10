package com.tradepulse.strategy.dto.response;

import java.util.Map;
import java.util.UUID;

public record ExecutionConfigResponse(String mode, UUID accountPublicId, String qty) {

    private static final String MODE_OFF = "OFF";

    public static ExecutionConfigResponse fromJson(Map<String, Object> json) {
        if (json == null || json.isEmpty()) {
            return off();
        }
        Object modeRaw = json.get("mode");
        String mode = modeRaw == null ? MODE_OFF : modeRaw.toString();
        if (MODE_OFF.equalsIgnoreCase(mode)) {
            return off();
        }
        UUID accountPublicId = null;
        Object accountRaw = json.get("accountPublicId");
        if (accountRaw != null && !accountRaw.toString().isBlank()) {
            accountPublicId = UUID.fromString(accountRaw.toString());
        }
        String qty = null;
        Object qtyRaw = json.get("qty");
        if (qtyRaw != null) {
            qty = qtyRaw.toString();
        }
        return new ExecutionConfigResponse(mode.toUpperCase(), accountPublicId, qty);
    }

    public static ExecutionConfigResponse off() {
        return new ExecutionConfigResponse(MODE_OFF, null, null);
    }
}
