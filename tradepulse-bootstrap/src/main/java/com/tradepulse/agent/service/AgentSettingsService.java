package com.tradepulse.agent.service;

import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Optional;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.agent.domain.UserAgentSettings;
import com.tradepulse.agent.dto.request.UpdateAgentSettingsRequest;
import com.tradepulse.agent.dto.response.AgentSettingsResponse;
import com.tradepulse.agent.dto.response.PromptPresetListResponse;
import com.tradepulse.agent.dto.response.PromptPresetResponse;
import com.tradepulse.agent.repo.UserAgentSettingsRepository;
import com.tradepulse.agent.service.AgentLlmClient.LlmEndpoint;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.config.TradePulseProperties;
import com.tradepulse.exchange.crypto.SecretCrypto;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class AgentSettingsService {

    static final String DEFAULT_MODEL = "gpt-4o-mini";
    static final String DEFAULT_PATH = "/v1/chat/completions";

    private static final List<PromptPresetResponse> PRESETS =
            List.of(
                    new PromptPresetResponse(
                            "advise_short",
                            "短线选策略",
                            "我有1万本金，短线打法，帮我选合适的策略和目标股票"),
                    new PromptPresetResponse(
                            "review_backtests",
                            "解读回测",
                            "根据我最近的回测结果，哪个策略更适合短线？说明理由"),
                    new PromptPresetResponse(
                            "paper_status",
                            "模拟盘建议",
                            "看看我的模拟账户资金和持仓，结合策略给一点操作建议"));

    private final UserAgentSettingsRepository repository;
    private final SecretCrypto secretCrypto;
    private final TradePulseProperties properties;

    @Transactional(readOnly = true)
    public AgentSettingsResponse get(AuthUserPrincipal principal) {
        return repository.findById(principal.getUserId()).map(this::toResponse).orElseGet(this::defaults);
    }

    @Transactional
    public AgentSettingsResponse update(AuthUserPrincipal principal, UpdateAgentSettingsRequest request) {
        UpdateAgentSettingsRequest body = request == null ? new UpdateAgentSettingsRequest(false, null, null, null, null) : request;
        Long userId = principal.getUserId();
        UserAgentSettings settings =
                repository
                        .findById(userId)
                        .orElseGet(
                                () ->
                                        new UserAgentSettings(
                                                userId, false, null, null, DEFAULT_MODEL, DEFAULT_PATH, Instant.now()));

        String baseUrl = resolveBaseUrl(body.baseUrl(), settings.getBaseUrl());
        String model = resolveModelField(body.model(), settings.getModel(), baseUrl);
        String path = resolveOptional(body.path(), settings.getPath(), DEFAULT_PATH, 256, "path");
        if (baseUrl != null && baseUrl.length() > 512) {
            throw validation("baseUrl must be <= 512 characters", "baseUrl 长度不能超过 512 个字符");
        }

        String apiKeyEnc = settings.getApiKeyEnc();
        String incomingKey = trimToNull(body.apiKey());
        if (incomingKey != null) {
            apiKeyEnc = secretCrypto.seal(incomingKey);
        }

        if (body.enabled()) {
            if (baseUrl == null) {
                throw validation("baseUrl is required when enabled", "启用后必须填写 baseUrl");
            }
            if (apiKeyEnc == null || apiKeyEnc.isBlank()) {
                throw validation("apiKey is required when enabled", "启用后必须填写 apiKey");
            }
        }

        settings.setEnabled(body.enabled());
        settings.setBaseUrl(baseUrl);
        settings.setApiKeyEnc(apiKeyEnc);
        settings.setModel(model);
        settings.setPath(path);
        settings.setUpdatedAt(Instant.now());
        return toResponse(repository.save(settings));
    }

    public PromptPresetListResponse listPresets() {
        return new PromptPresetListResponse(PRESETS);
    }

    @Transactional(readOnly = true)
    public Optional<LlmEndpoint> resolveChatEndpoint(Long userId) {
        if (userId == null) {
            return Optional.empty();
        }
        return repository
                .findById(userId)
                .filter(UserAgentSettings::isEnabled)
                .filter(settings -> !isBlank(settings.getBaseUrl()))
                .flatMap(this::toEndpoint);
    }

    private Optional<LlmEndpoint> toEndpoint(UserAgentSettings settings) {
        String apiKey = decrypt(settings.getApiKeyEnc());
        if (isBlank(apiKey)) {
            return Optional.empty();
        }
        String baseUrl = settings.getBaseUrl().trim();
        return Optional.of(
                new LlmEndpoint(
                        baseUrl,
                        apiKey,
                        AgentLlmClient.resolveModel(baseUrl, settings.getModel()),
                        blankToDefault(settings.getPath(), DEFAULT_PATH),
                        resolveTimeout()));
    }

    private Duration resolveTimeout() {
        Duration timeout = properties.agent().llm().timeout();
        return timeout != null ? timeout : Duration.ofSeconds(180);
    }

    private String decrypt(String sealed) {
        if (isBlank(sealed)) {
            return null;
        }
        try {
            return secretCrypto.open(sealed);
        } catch (RuntimeException ex) {
            return null;
        }
    }

    private AgentSettingsResponse toResponse(UserAgentSettings settings) {
        String baseUrl = settings.getBaseUrl() == null ? "" : settings.getBaseUrl();
        return new AgentSettingsResponse(
                settings.isEnabled(),
                baseUrl,
                AgentLlmClient.resolveModel(baseUrl, settings.getModel()),
                blankToDefault(settings.getPath(), DEFAULT_PATH),
                !isBlank(settings.getApiKeyEnc()));
    }

    private AgentSettingsResponse defaults() {
        return new AgentSettingsResponse(false, "", DEFAULT_MODEL, DEFAULT_PATH, false);
    }

    private static String resolveBaseUrl(String incoming, String existing) {
        if (incoming == null) {
            return trimToNull(existing);
        }
        return trimToNull(incoming);
    }

    /** Preserve non-blank saved/incoming model; blank → provider default for baseUrl. */
    private static String resolveModelField(String incoming, String existing, String baseUrl) {
        String candidate;
        if (incoming == null) {
            candidate = existing;
        } else if (incoming.isBlank()) {
            candidate = null;
        } else {
            candidate = incoming.trim();
        }
        String model = AgentLlmClient.resolveModel(baseUrl, candidate);
        if (model.length() > 128) {
            throw validation("model must be <= 128 characters", "model 长度不能超过 128 个字符");
        }
        return model;
    }

    private static String resolveOptional(
            String incoming, String existing, String fallback, int maxLen, String field) {
        String value;
        if (incoming == null) {
            value = blankToDefault(existing, fallback);
        } else if (incoming.isBlank()) {
            value = fallback;
        } else {
            value = incoming.trim();
        }
        if (value.length() > maxLen) {
            throw validation(
                    field + " must be <= " + maxLen + " characters",
                    field + " 长度不能超过 " + maxLen + " 个字符");
        }
        return value;
    }

    private static String blankToDefault(String value, String fallback) {
        return isBlank(value) ? fallback : value.trim();
    }

    private static String trimToNull(String value) {
        if (value == null) {
            return null;
        }
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    private static boolean isBlank(String value) {
        return value == null || value.isBlank();
    }

    private static ApiException validation(String message, String messageZh) {
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message)
                .withMessageZh(messageZh);
    }
}
