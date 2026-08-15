package com.tradepulse.agent.dto.request;

import java.util.List;

public record ChatCompletionRequest(
        String model, List<ChatMessage> messages, String accountPublicId) {}
