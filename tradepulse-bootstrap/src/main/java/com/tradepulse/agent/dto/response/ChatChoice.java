package com.tradepulse.agent.dto.response;

import com.tradepulse.agent.dto.request.ChatMessage;

public record ChatChoice(int index, ChatMessage message) {}
