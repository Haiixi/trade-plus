package com.tradepulse.agent.api;

import java.util.Map;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.agent.dto.request.ChatCompletionRequest;
import com.tradepulse.agent.dto.request.UpdateAgentSettingsRequest;
import com.tradepulse.agent.dto.response.AgentSettingsResponse;
import com.tradepulse.agent.dto.response.ChatCompletionResponse;
import com.tradepulse.agent.dto.response.PromptPresetListResponse;
import com.tradepulse.agent.dto.response.ToolListResponse;
import com.tradepulse.agent.service.AgentChatService;
import com.tradepulse.agent.service.AgentSettingsService;
import com.tradepulse.agent.service.AgentToolService;
import com.tradepulse.auth.security.AuthUserPrincipal;

import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/agent")
@RequiredArgsConstructor
public class AgentController {

    private final AgentToolService agentToolService;
    private final AgentChatService agentChatService;
    private final AgentSettingsService agentSettingsService;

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

    @PostMapping("/chat/completions")
    public ResponseEntity<ChatCompletionResponse> chatCompletions(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody ChatCompletionRequest request) {
        return ResponseEntity.ok(agentChatService.complete(principal, request));
    }
}
