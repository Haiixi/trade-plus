package com.tradepulse.paper.repo;

import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.paper.domain.Order;

public interface OrderRepository extends JpaRepository<Order, Long> {

    Optional<Order> findByPublicId(UUID publicId);

    Optional<Order> findByClientOrderId(String clientOrderId);

    List<Order> findByAccountIdOrderByCreatedAtDesc(Long accountId);

    List<Order> findByAccountIdAndStatusOrderByCreatedAtAscIdAsc(Long accountId, String status);

    /** 按账户取某状态的订单，id 升序：平仓记录计算器（FIFO）要求输入严格按 id 排序。 */
    List<Order> findByAccountIdAndStatusOrderByIdAsc(Long accountId, String status);

    boolean existsByAccountIdAndStatus(Long accountId, String status);

    long countByAccountIdAndCreatedAtAfter(Long accountId, Instant createdAt);

    void deleteByAccountId(Long accountId);

    java.util.List<Order> findByIdGreaterThanOrderByIdAsc(Long id, org.springframework.data.domain.Pageable pageable);
}
