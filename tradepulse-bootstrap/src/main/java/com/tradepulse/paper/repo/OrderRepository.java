package com.tradepulse.paper.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.paper.domain.Order;

public interface OrderRepository extends JpaRepository<Order, Long> {

    Optional<Order> findByPublicId(UUID publicId);

    Optional<Order> findByClientOrderId(String clientOrderId);

    List<Order> findByAccountIdOrderByCreatedAtDesc(Long accountId);

    boolean existsByAccountIdAndStatus(Long accountId, String status);

    void deleteByAccountId(Long accountId);
}
