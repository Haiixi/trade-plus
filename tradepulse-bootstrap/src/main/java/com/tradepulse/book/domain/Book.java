package com.tradepulse.book.domain;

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
@Table(name = "strategy_books")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class Book {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "public_id", nullable = false, unique = true)
    private UUID publicId;

    @Column(name = "user_id", nullable = false)
    private Long userId;

    @Column(nullable = false, length = 128)
    private String name;

    @Column(name = "asset_class", nullable = false, length = 32)
    private String assetClass;

    @Column(name = "fusion_policy", nullable = false, length = 32)
    private String fusionPolicy;

    @Column(name = "execution_enabled", nullable = false)
    private boolean executionEnabled;

    @Column(name = "account_id")
    private Long accountId;

    @Column(name = "execution_mode", nullable = false, length = 16)
    private String executionMode = "PAPER";

    @Column(name = "connection_id")
    private Long connectionId;

    @Column(name = "created_at", nullable = false)
    private Instant createdAt;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public Book(
            UUID publicId,
            Long userId,
            String name,
            String assetClass,
            String fusionPolicy,
            Instant createdAt,
            Instant updatedAt) {
        this.publicId = publicId;
        this.userId = userId;
        this.name = name;
        this.assetClass = assetClass;
        this.fusionPolicy = fusionPolicy;
        this.executionEnabled = false;
        this.executionMode = "PAPER";
        this.createdAt = createdAt;
        this.updatedAt = updatedAt;
    }
}
