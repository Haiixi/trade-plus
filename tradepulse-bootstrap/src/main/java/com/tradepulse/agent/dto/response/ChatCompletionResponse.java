package com.tradepulse.agent.dto.response;

import java.util.List;

public record ChatCompletionResponse(String id, String object, List<ChatChoice> choices) {}
