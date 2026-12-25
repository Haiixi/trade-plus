package com.tradepulse.strategy.dto.response;

import java.util.Map;
import java.util.UUID;

public record ExecutionConfigResponse(
        String mode, UUID accountPublicId, String qty, UUID connectionPublicId, UUID allocationPublicId,
        String maxNotional) {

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
        UUID connectionPublicId = null;
        Object connRaw = json.get("connectionPublicId");
        if (connRaw != null && !connRaw.toString().isBlank()) {
            connectionPublicId = UUID.fromString(connRaw.toString());
        }
        UUID allocationPublicId = null;
        Object allocRaw = json.get("allocationPublicId");
        if (allocRaw != null && !allocRaw.toString().isBlank()) {
            allocationPublicId = UUID.fromString(allocRaw.toString());
        }
        String maxNotional = null;
        Object maxRaw = json.get("maxNotional");
        if (maxRaw != null && !maxRaw.toString().isBlank()) {
            maxNotional = maxRaw.toString();
        }
        return new ExecutionConfigResponse(
                mode.toUpperCase(), accountPublicId, qty, connectionPublicId, allocationPublicId, maxNotional);
    }

    public static ExecutionConfigResponse off() {
        return new ExecutionConfigResponse(MODE_OFF, null, null, null, null, null);
    }
}
