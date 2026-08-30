package com.tradepulse.agent.dto.response;

import java.util.List;
import java.util.UUID;

public record ChatCompletionResponse(
        String id, String object, List<ChatChoice> choices, UUID sessionPublicId) {}
