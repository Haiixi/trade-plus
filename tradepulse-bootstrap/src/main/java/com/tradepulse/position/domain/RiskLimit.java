package com.tradepulse.position.domain;

import java.time.Instant;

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

/** 风控限额覆盖的头部（SYSTEM / USER / ACCOUNT）。 */
@Entity
@Table(name = "risk_limits")
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class RiskLimit {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(nullable = false, length = 16)
    private String scope;

    @Column(name = "owner_id")
    private Long ownerId;

    @Column(name = "updated_at", nullable = false)
    private Instant updatedAt;

    public static RiskLimit of(String scope, Long ownerId) {
        RiskLimit entity = new RiskLimit();
        entity.scope = scope;
        entity.ownerId = ownerId;
        entity.updatedAt = Instant.now();
        return entity;
    }

    public void touch() {
        this.updatedAt = Instant.now();
    }
}
