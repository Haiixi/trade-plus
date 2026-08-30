package com.tradepulse.agent.service;

import java.time.Instant;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

import com.tradepulse.agent.domain.AgentChatMessage;
import com.tradepulse.agent.domain.AgentChatSession;
import com.tradepulse.agent.dto.request.AppendAgentMessageRequest;
import com.tradepulse.agent.dto.request.CreateAgentSessionRequest;
import com.tradepulse.agent.dto.response.AgentMessageListResponse;
import com.tradepulse.agent.dto.response.AgentMessageResponse;
import com.tradepulse.agent.dto.response.AgentSessionListResponse;
import com.tradepulse.agent.dto.response.AgentSessionResponse;
import com.tradepulse.agent.repo.AgentChatMessageRepository;
import com.tradepulse.agent.repo.AgentChatSessionRepository;

@Service
public class AgentSessionService {

    private static final String DEFAULT_TITLE = "新对话";
    private static final int TITLE_MAX = 64;

    private final AgentChatSessionRepository sessionRepository;
    private final AgentChatMessageRepository messageRepository;

    public AgentSessionService(
            AgentChatSessionRepository sessionRepository, AgentChatMessageRepository messageRepository) {
        this.sessionRepository = sessionRepository;
        this.messageRepository = messageRepository;
    }

    @Transactional(readOnly = true)
    public AgentSessionListResponse listSessions(Long userId) {
        List<AgentSessionResponse> items = sessionRepository.findByUserIdOrderByUpdatedAtDesc(userId).stream()
                .map(AgentSessionResponse::from)
                .toList();
        return new AgentSessionListResponse(items);
    }

    @Transactional
    public AgentSessionResponse createSession(Long userId, CreateAgentSessionRequest request) {
        Instant now = Instant.now();
        String title = normalizeTitle(request == null ? null : request.title());
        AgentChatSession session = new AgentChatSession(UUID.randomUUID(), userId, title, now, now);
        return AgentSessionResponse.from(sessionRepository.save(session));
    }

    @Transactional
    public void deleteSession(Long userId, UUID sessionPublicId) {
        AgentChatSession session = requireSession(userId, sessionPublicId);
        messageRepository.deleteBySessionId(session.getId());
        sessionRepository.delete(session);
    }

    @Transactional(readOnly = true)
    public AgentMessageListResponse listMessages(Long userId, UUID sessionPublicId) {
        AgentChatSession session = requireSession(userId, sessionPublicId);
        List<AgentMessageResponse> items =
                messageRepository.findBySessionIdOrderByCreatedAtAsc(session.getId()).stream()
                        .map(AgentMessageResponse::from)
                        .toList();
        return new AgentMessageListResponse(items);
    }

    @Transactional
    public AgentMessageResponse appendMessage(
            Long userId, UUID sessionPublicId, AppendAgentMessageRequest request) {
        AgentChatSession session = requireSession(userId, sessionPublicId);
        String role = normalizeRole(request.role());
        String content = request.content() == null ? "" : request.content().trim();
        if (content.isEmpty()) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "content is required");
        }
        Instant now = Instant.now();
        AgentChatMessage message =
                new AgentChatMessage(UUID.randomUUID(), session.getId(), role, content, now);
        messageRepository.save(message);
        if ("user".equals(role) && isDefaultTitle(session.getTitle())) {
            session.setTitle(titleFromUserMessage(content));
        }
        session.setUpdatedAt(now);
        sessionRepository.save(session);
        return AgentMessageResponse.from(message);
    }

    /**
     * Ensures a session exists for chat completion persistence. Creates one when publicId is null.
     */
    @Transactional
    public AgentChatSession resolveOrCreateSession(Long userId, UUID sessionPublicId, String firstUserText) {
        if (sessionPublicId != null) {
            return requireSession(userId, sessionPublicId);
        }
        Instant now = Instant.now();
        String title = titleFromUserMessage(firstUserText);
        AgentChatSession session = new AgentChatSession(UUID.randomUUID(), userId, title, now, now);
        return sessionRepository.save(session);
    }

    @Transactional
    public void persistTurn(Long userId, UUID sessionPublicId, String userContent, String assistantContent) {
        AgentChatSession session = requireSession(userId, sessionPublicId);
        Instant now = Instant.now();
        if (userContent != null && !userContent.isBlank()) {
            messageRepository.save(
                    new AgentChatMessage(
                            UUID.randomUUID(), session.getId(), "user", userContent.trim(), now));
            if (isDefaultTitle(session.getTitle())) {
                session.setTitle(titleFromUserMessage(userContent));
            }
        }
        if (assistantContent != null && !assistantContent.isBlank()) {
            Instant assistantAt = now.plusMillis(1);
            messageRepository.save(
                    new AgentChatMessage(
                            UUID.randomUUID(),
                            session.getId(),
                            "assistant",
                            assistantContent.trim(),
                            assistantAt));
        }
        session.setUpdatedAt(Instant.now());
        sessionRepository.save(session);
    }

    private AgentChatSession requireSession(Long userId, UUID sessionPublicId) {
        return sessionRepository
                .findByPublicIdAndUserId(sessionPublicId, userId)
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND, "session not found"));
    }

    private static String normalizeRole(String role) {
        if (role == null) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "role is required");
        }
        String normalized = role.trim().toLowerCase(Locale.ROOT);
        if (!"user".equals(normalized) && !"assistant".equals(normalized)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "role must be user or assistant");
        }
        return normalized;
    }

    private static String normalizeTitle(String title) {
        if (title == null || title.isBlank()) {
            return DEFAULT_TITLE;
        }
        String trimmed = title.trim();
        return trimmed.length() > TITLE_MAX ? trimmed.substring(0, TITLE_MAX) : trimmed;
    }

    private static boolean isDefaultTitle(String title) {
        return title == null || title.isBlank() || DEFAULT_TITLE.equals(title);
    }

    static String titleFromUserMessage(String content) {
        if (content == null || content.isBlank()) {
            return DEFAULT_TITLE;
        }
        String oneLine = content.trim().replaceAll("\\s+", " ");
        return oneLine.length() > TITLE_MAX ? oneLine.substring(0, TITLE_MAX) : oneLine;
    }
}
