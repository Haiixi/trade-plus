package com.tradepulse.exchange.repo;

import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.exchange.domain.Secret;

public interface SecretRepository extends JpaRepository<Secret, Long> {

    Optional<Secret> findByConnectionId(Long connectionId);

    void deleteByConnectionId(Long connectionId);
}
