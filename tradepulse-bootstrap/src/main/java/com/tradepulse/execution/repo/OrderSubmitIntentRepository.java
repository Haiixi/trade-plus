package com.tradepulse.execution.repo;

import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.execution.domain.OrderSubmitIntent;

public interface OrderSubmitIntentRepository extends JpaRepository<OrderSubmitIntent, Long> {

    Optional<OrderSubmitIntent> findByOrderId(Long orderId);

    List<OrderSubmitIntent> findByTradeTaskIdOrderByIdDesc(Long tradeTaskId);

    List<OrderSubmitIntent> findByTradeTaskId(Long tradeTaskId);

    List<OrderSubmitIntent> findByAllocationId(Long allocationId);

    List<OrderSubmitIntent> findByAccountIdAndInstId(Long accountId, String instId);

    List<OrderSubmitIntent> findByConnectionId(Long connectionId);

    Optional<OrderSubmitIntent> findByClientOrderId(String clientOrderId);

    boolean existsByClientOrderId(String clientOrderId);

    Optional<OrderSubmitIntent> findByVenueOrderId(String venueOrderId);
}
