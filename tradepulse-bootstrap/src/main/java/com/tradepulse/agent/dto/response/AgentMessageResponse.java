package com.tradepulse.agent.dto.response;

import java.time.Instant;
import java.util.UUID;

import com.tradepulse.agent.domain.AgentChatMessage;

public record AgentMessageResponse(UUID publicId, String role, String content, Instant createdAt) {

    public static AgentMessageResponse from(AgentChatMessage message) {
        return new AgentMessageResponse(
                message.getPublicId(), message.getRole(), message.getContent(), message.getCreatedAt());
    }
}
