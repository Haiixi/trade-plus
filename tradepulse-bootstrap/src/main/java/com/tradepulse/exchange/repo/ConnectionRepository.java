package com.tradepulse.exchange.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.exchange.domain.Connection;

public interface ConnectionRepository extends JpaRepository<Connection, Long> {

    Optional<Connection> findByPublicId(UUID publicId);

    List<Connection> findByUserIdOrderByCreatedAtDesc(Long userId);

    /** 账户绑定的连接（V50）：实盘币圈账户与连接一对一。 */
    Optional<Connection> findByAccountId(Long accountId);
}
