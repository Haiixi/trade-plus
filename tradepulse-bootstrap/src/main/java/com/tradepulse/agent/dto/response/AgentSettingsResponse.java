package com.tradepulse.agent.dto.response;

public record AgentSettingsResponse(
        boolean enabled, String baseUrl, String model, String path, boolean apiKeySet) {}
