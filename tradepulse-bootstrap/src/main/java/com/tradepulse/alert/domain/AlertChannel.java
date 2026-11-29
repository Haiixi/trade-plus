package com.tradepulse.alert.domain;

import java.time.Instant;
import java.util.UUID;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

/** 提醒渠道（设计 §8）。 */
@Entity
@Table(name = "alert_channels")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class AlertChannel {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(nullable = false, length = 24)
    private String kind;

    @Column(nullable = false, length = 64)
    private String name;

    @Column(nullable = false)
    private String config;

    @Column(nullable = false)
    private boolean enabled;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public static AlertChannel of(Long userId, String kind, String name, String config) {
        AlertChannel channel = new AlertChannel();
        channel.publicId = UUID.randomUUID();
        channel.userId = userId;
        channel.kind = kind;
        channel.name = name;
        channel.config = config;
        channel.enabled = true;
        channel.createdAt = Instant.now();
        channel.updatedAt = channel.createdAt;
        return channel;
    }

    public void touch() {
        this.updatedAt = Instant.now();
    }
}
