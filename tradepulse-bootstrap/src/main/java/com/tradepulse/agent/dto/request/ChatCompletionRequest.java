package com.tradepulse.agent.dto.request;

import java.util.List;
import java.util.UUID;

public record ChatCompletionRequest(
        String model, List<ChatMessage> messages, String accountPublicId, UUID sessionPublicId) {}
