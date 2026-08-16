package com.tradepulse.agent.dto.request;

public record UpdateAgentSettingsRequest(
        boolean enabled, String baseUrl, String apiKey, String model, String path) {}
