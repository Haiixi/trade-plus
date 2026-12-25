package com.tradepulse.exchange.domain;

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

@Entity
@Table(name = "exchange_connections")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class Connection {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(nullable = false, length = 32)
    private String venue;

    @Column(nullable = false, length = 16)
    private String network;

    @Column(length = 128)
    private String label;

    @Column(nullable = false, length = 128)
    private String permissions;

    @Column(nullable = false, length = 32)
    private String status;

    /** 最近一次校验结果码（V67）：INVALID_API_KEY / NETWORK_UNREACHABLE 等；ACTIVE 时清空。 */
    @Column(name = "status_reason", length = 64)
    private String statusReason;

    @Column(name = "last_verified_at")
    private Instant lastVerifiedAt;

    @Column(name = "last_error", columnDefinition = "text")
    private String lastError;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    /** 绑定的账户 id（V50，Q-8 一对一）：NULL = 未绑定账户的用户级连接（设置页）。 */
    @Column(name = "account_id")
    private Long accountId;

    public Connection(
            UUID publicId,
            Long userId,
            String venue,
            String network,
            String label,
            String permissions,
            String status,
            Instant lastVerifiedAt,
            String lastError,
            Instant createdAt) {
        this.publicId = publicId;
        this.userId = userId;
        this.venue = venue;
        this.network = network;
        this.label = label;
        this.permissions = permissions;
        this.status = status;
        this.lastVerifiedAt = lastVerifiedAt;
        this.lastError = lastError;
        this.createdAt = createdAt;
    }
}
