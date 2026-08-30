package com.tradepulse.agent.dto.request;

import jakarta.validation.constraints.NotBlank;

public record AppendAgentMessageRequest(@NotBlank String role, @NotBlank String content) {}
