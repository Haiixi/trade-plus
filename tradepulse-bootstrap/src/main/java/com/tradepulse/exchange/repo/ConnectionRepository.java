package com.tradepulse.exchange.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.exchange.domain.Connection;

public interface ConnectionRepository extends JpaRepository<Connection, Long> {

    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select c from Connection c where c.id = :id")
    Optional<Connection> findByIdForShare(@Param("id") Long id);

    Optional<Connection> findByPublicId(UUID publicId);

    List<Connection> findByUserIdOrderByCreatedAtDesc(Long userId);

    /** 账户绑定的连接（V50）：实盘币圈账户与连接一对一。 */
    Optional<Connection> findByAccountId(Long accountId);
}
