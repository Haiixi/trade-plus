package com.tradepulse.agent.domain;

import java.time.Instant;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

@Entity
@Table(name = "user_agent_settings")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class UserAgentSettings {

    @Id
    @Column(name = "user_id")
    private Long userId;

    @Column(nullable = false)
    private boolean enabled;

    @Column(name = "base_url", length = 512)
    private String baseUrl;

    @Column(name = "api_key_enc", columnDefinition = "text")
    private String apiKeyEnc;

    @Column(length = 128)
    private String model;

    @Column(length = 256)
    private String path;

    @Column(name = "updated_at")
    private Instant updatedAt;

    public UserAgentSettings(
            Long userId,
            boolean enabled,
            String baseUrl,
            String apiKeyEnc,
            String model,
            String path,
            Instant updatedAt) {
        this.userId = userId;
        this.enabled = enabled;
        this.baseUrl = baseUrl;
        this.apiKeyEnc = apiKeyEnc;
        this.model = model;
        this.path = path;
        this.updatedAt = updatedAt;
    }
}
