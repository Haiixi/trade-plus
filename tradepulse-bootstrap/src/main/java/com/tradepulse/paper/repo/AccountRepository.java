package com.tradepulse.paper.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.paper.domain.Account;

public interface AccountRepository extends JpaRepository<Account, Long> {

    Optional<Account> findByPublicIdAndUserId(UUID publicId, Long userId);

    Optional<Account> findByPublicId(UUID publicId);

    List<Account> findByUserIdOrderByCreatedAtDesc(Long userId);
}
