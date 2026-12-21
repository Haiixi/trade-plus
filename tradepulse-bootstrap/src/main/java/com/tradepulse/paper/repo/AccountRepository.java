package com.tradepulse.paper.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import jakarta.persistence.LockModeType;

import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Lock;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

import com.tradepulse.paper.domain.Account;

public interface AccountRepository extends JpaRepository<Account, Long> {

    @Lock(LockModeType.PESSIMISTIC_READ)
    @Query("select a from Account a where a.id = :id")
    Optional<Account> findByIdForShare(@Param("id") Long id);

    /** 分仓更新协议：先对账户行加排他锁，与 issue/consume 的 accounts FOR SHARE 串行。 */
    @Lock(LockModeType.PESSIMISTIC_WRITE)
    @Query("select a from Account a where a.id = :id")
    Optional<Account> findByIdForUpdate(@Param("id") Long id);

    Optional<Account> findByPublicIdAndUserId(UUID publicId, Long userId);

    Optional<Account> findByPublicId(UUID publicId);

    List<Account> findByUserIdOrderByCreatedAtDesc(Long userId);
}
