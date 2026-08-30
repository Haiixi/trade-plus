package com.tradepulse.agent.dto.response;

import java.time.Instant;
import java.util.UUID;

import com.tradepulse.agent.domain.AgentChatSession;

public record AgentSessionResponse(UUID publicId, String title, Instant createdAt, Instant updatedAt) {

    public static AgentSessionResponse from(AgentChatSession session) {
        return new AgentSessionResponse(
                session.getPublicId(), session.getTitle(), session.getCreatedAt(), session.getUpdatedAt());
    }
}
