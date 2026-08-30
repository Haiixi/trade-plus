package com.tradepulse.agent.api;

import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.core.context.SecurityContext;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

import com.tradepulse.agent.dto.request.AppendAgentMessageRequest;
import com.tradepulse.agent.dto.request.ChatCompletionRequest;
import com.tradepulse.agent.dto.request.CreateAgentSessionRequest;
import com.tradepulse.agent.dto.request.UpdateAgentSettingsRequest;
import com.tradepulse.agent.dto.response.AgentMessageListResponse;
import com.tradepulse.agent.dto.response.AgentMessageResponse;
import com.tradepulse.agent.dto.response.AgentSessionListResponse;
import com.tradepulse.agent.dto.response.AgentSessionResponse;
import com.tradepulse.agent.dto.response.AgentSettingsResponse;
import com.tradepulse.agent.dto.response.ChatCompletionResponse;
import com.tradepulse.agent.dto.response.PromptPresetListResponse;
import com.tradepulse.agent.dto.response.ToolListResponse;
import com.tradepulse.agent.service.AgentChatService;
import com.tradepulse.agent.service.AgentChatService.ChatStreamListener;
import com.tradepulse.agent.service.AgentSessionService;
import com.tradepulse.agent.service.AgentSettingsService;
import com.tradepulse.agent.service.AgentToolService;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.web.ApiException;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import tools.jackson.databind.json.JsonMapper;

@RestController
@RequestMapping("/api/v1/agent")
@RequiredArgsConstructor
public class AgentController {

    private static final JsonMapper MAPPER = JsonMapper.builder().build();
    private static final long SSE_TIMEOUT_MS = 10L * 60L * 1000L;
    private static final ExecutorService SSE_EXECUTOR =
            Executors.newVirtualThreadPerTaskExecutor();

    private final AgentToolService agentToolService;
    private final AgentChatService agentChatService;
    private final AgentSettingsService agentSettingsService;
    private final AgentSessionService agentSessionService;

    @GetMapping("/tools")
    public ResponseEntity<ToolListResponse> listTools() {
        return ResponseEntity.ok(new ToolListResponse(agentToolService.listTools()));
    }

    @PostMapping("/tools/{name}")
    public ResponseEntity<Object> invokeTool(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String name,
            @RequestBody(required = false) Map<String, Object> body) {
        return ResponseEntity.ok(agentToolService.invoke(principal, name, body));
    }

    @GetMapping("/settings")
    public ResponseEntity<AgentSettingsResponse> getSettings(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(agentSettingsService.get(principal));
    }

    @PutMapping("/settings")
    public ResponseEntity<AgentSettingsResponse> putSettings(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody UpdateAgentSettingsRequest request) {
        return ResponseEntity.ok(agentSettingsService.update(principal, request));
    }

    @GetMapping("/prompt-presets")
    public ResponseEntity<PromptPresetListResponse> listPromptPresets() {
        return ResponseEntity.ok(agentSettingsService.listPresets());
    }

    @GetMapping("/sessions")
    public ResponseEntity<AgentSessionListResponse> listSessions(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(agentSessionService.listSessions(principal.getUserId()));
    }

    @PostMapping("/sessions")
    public ResponseEntity<AgentSessionResponse> createSession(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody(required = false) CreateAgentSessionRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(agentSessionService.createSession(principal.getUserId(), request));
    }

    @DeleteMapping("/sessions/{publicId}")
    public ResponseEntity<Void> deleteSession(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable UUID publicId) {
        agentSessionService.deleteSession(principal.getUserId(), publicId);
        return ResponseEntity.noContent().build();
    }

    @GetMapping("/sessions/{publicId}/messages")
    public ResponseEntity<AgentMessageListResponse> listMessages(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable UUID publicId) {
        return ResponseEntity.ok(agentSessionService.listMessages(principal.getUserId(), publicId));
    }

    @PostMapping("/sessions/{publicId}/messages")
    public ResponseEntity<AgentMessageResponse> appendMessage(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable UUID publicId,
            @Valid @RequestBody AppendAgentMessageRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(agentSessionService.appendMessage(principal.getUserId(), publicId, request));
    }

    @PostMapping("/chat/completions")
    public ResponseEntity<ChatCompletionResponse> chatCompletions(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody ChatCompletionRequest request) {
        return ResponseEntity.ok(agentChatService.complete(principal, request));
    }

    @PostMapping(value = "/chat/completions/stream", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    public SseEmitter chatCompletionsStream(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody ChatCompletionRequest request) {
        SseEmitter emitter = new SseEmitter(SSE_TIMEOUT_MS);
        SecurityContext securityContext = SecurityContextHolder.getContext();
        SSE_EXECUTOR.execute(
                () -> {
                    SecurityContextHolder.setContext(securityContext);
                    try {
                        ChatStreamListener listener =
                                new ChatStreamListener() {
                                    @Override
                                    public void onSession(UUID sessionPublicId) {
                                        sendEvent(
                                                emitter,
                                                "session",
                                                Map.of("sessionPublicId", sessionPublicId.toString()));
                                    }

                                    @Override
                                    public void onProcess(String text) {
                                        sendEvent(emitter, "process", Map.of("text", text));
                                    }

                                    @Override
                                    public void onAnswerDelta(String delta) {
                                        sendEvent(emitter, "answer_delta", Map.of("delta", delta));
                                    }
                                };
                        ChatCompletionResponse response =
                                agentChatService.completeStreaming(principal, request, listener);
                        String content = firstAssistantContent(response);
                        sendEvent(
                                emitter,
                                "done",
                                Map.of(
                                        "id",
                                        response.id() == null ? "" : response.id(),
                                        "sessionPublicId",
                                        response.sessionPublicId() == null
                                                ? ""
                                                : response.sessionPublicId().toString(),
                                        "content",
                                        content));
                        emitter.complete();
                    } catch (ApiException ex) {
                        try {
                            sendEvent(
                                    emitter,
                                    "error",
                                    Map.of(
                                            "message",
                                            ex.getMessage() == null
                                                    ? "Agent request failed"
                                                    : ex.getMessage()));
                        } catch (Exception ignored) {
                            // client gone
                        }
                        emitter.complete();
                    } catch (Exception ex) {
                        try {
                            sendEvent(
                                    emitter,
                                    "error",
                                    Map.of(
                                            "message",
                                            ex.getMessage() == null
                                                    ? "Agent request failed"
                                                    : ex.getMessage()));
                        } catch (Exception ignored) {
                            // client gone
                        }
                        emitter.completeWithError(ex);
                    } finally {
                        SecurityContextHolder.clearContext();
                    }
                });
        return emitter;
    }

    private static String firstAssistantContent(ChatCompletionResponse response) {
        if (response == null || response.choices() == null || response.choices().isEmpty()) {
            return "";
        }
        var message = response.choices().get(0).message();
        return message == null || message.content() == null ? "" : message.content();
    }

    private static void sendEvent(SseEmitter emitter, String name, Object data) {
        try {
            emitter.send(
                    SseEmitter.event()
                            .name(name)
                            .data(MAPPER.writeValueAsString(data), MediaType.APPLICATION_JSON));
        } catch (Exception ex) {
            throw new IllegalStateException("SSE send failed", ex);
        }
    }
}
