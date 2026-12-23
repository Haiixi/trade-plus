package com.tradepulse.protection;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

import com.tradepulse.execution.support.DeepcoinTestServer;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.dto.request.ClosePositionRequest;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.paper.service.PaperPositionService;
import com.tradepulse.protection.domain.PositionProtection;
import com.tradepulse.protection.repo.PositionProtectionRepository;

/**
 * R30 F-67 并发集成测试：真实双线程（各自独立事务）在首单未成交前对两行持仓各下一张全平单，
 * 两单都提交后保护行 cancel_requested_at 必须置位。
 */
@SpringBootTest
@Import(RealExecutionFixtureService.class)
class PositionProtectionCancelLatchConcurrencyIntegrationTest {

    private static final String BTC = RealExecutionFixtureService.BTC;
    private static final String DEEPCOIN_BTC = "BTC-USDT-SWAP";
    private static final String POS_1000_LONG =
            "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"1000\",\"posSide\":\"long\"}]";
    private static final DeepcoinTestServer DEEPCOIN = new DeepcoinTestServer().start();

    @DynamicPropertySource
    static void properties(DynamicPropertyRegistry registry) {
        registry.add("tradepulse.deepcoin.base-url", () -> DEEPCOIN.baseUrl());
        registry.add("tradepulse.deepcoin.real-submit-armed", () -> "true");
    }

    @AfterAll
    static void shutdownServer() {
        DEEPCOIN.shutdown();
    }

    @Autowired
    private RealExecutionFixtureService fixtures;
    @Autowired
    private PaperPositionService paperPositionService;
    @Autowired
    private OrderRepository orderRepository;
    @Autowired
    private PositionRepository positionRepository;
    @Autowired
    private PositionProtectionRepository protectionRepository;

    @BeforeEach
    void resetServer() {
        DEEPCOIN.reset();
    }

    private PositionProtection seedProtection(Fixture f) {
        Instant now = Instant.now();
        Order entry = new Order(
                UUID.randomUUID(),
                f.account().getId(),
                f.task().getInstrumentId(),
                "BUY",
                new BigDecimal("0.01"),
                new BigDecimal("100000"),
                "FILLED",
                "LIVE",
                "entry-" + UUID.randomUUID(),
                now,
                now);
        entry.setOrderType("MARKET");
        entry.setAutoExecuted(false);
        entry.setDirection("LONG");
        entry.setPositionEffect("OPEN");
        entry.setLeverage(5);
        entry.setOrderSource("PLAN");
        entry.setAllocationId(f.allocation().getId());
        entry.setTradeTaskId(f.task().getId());
        entry.setConnectionId(f.connection().getId());
        entry.setVenue("DEEPCOIN");
        entry.setStrategyId(f.strategy().getId());
        entry = orderRepository.saveAndFlush(entry);

        PositionProtection protection = new PositionProtection();
        protection.setPublicId(UUID.randomUUID());
        protection.setAccountId(f.account().getId());
        protection.setTradeTaskId(f.task().getId());
        protection.setAllocationId(f.allocation().getId());
        protection.setEntryOrderId(entry.getId());
        protection.setConnectionId(f.connection().getId());
        protection.setInstrumentId(f.task().getInstrumentId());
        protection.setInstId(DEEPCOIN_BTC);
        protection.setVenue("DEEPCOIN");
        protection.setDirection("LONG");
        protection.setEntryPrice(new BigDecimal("100000"));
        protection.setStopPrice(new BigDecimal("90000"));
        protection.setTakeProfitPrice(new BigDecimal("120000"));
        protection.setPlannedQuantity(new BigDecimal("0.01"));
        protection.setContracts(new BigDecimal("10"));
        protection.setContractValue(new BigDecimal("0.001"));
        protection.setLeverage(5);
        protection.setStatus("ATTACHED");
        protection.setFallbackMode("FULL_CLOSE");
        protection.setRetryCount(0);
        protection.setMaxRetries(3);
        protection.setCreatedAt(now);
        protection.setUpdatedAt(now);
        return protectionRepository.saveAndFlush(protection);
    }

    @Test
    void concurrentTwoRowFullClose_bothCommitted_setsCancelRequested() throws Exception {
        Fixture f = fixtures.newRealFixture(BTC, "100000", "60000", true, true);
        fixtures.prepareFreshCandle(BTC, "1h", new BigDecimal("100000"));
        Position row1 = fixtures.seedPositionForTask(
                f, f.task(), f.allocation().getId(), "LONG", "0.5", "100000", 5, "200");
        Position row2 = fixtures.seedPositionForTask(
                f, f.task(), null, "LONG", "0.5", "100000", 5, "200");
        PositionProtection protection = seedProtection(f);
        DEEPCOIN.setPositionsJson(POS_1000_LONG);

        CountDownLatch ready = new CountDownLatch(2);
        CountDownLatch start = new CountDownLatch(1);
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<OrderResponse> first = pool.submit(() -> {
                ready.countDown();
                if (!start.await(15, TimeUnit.SECONDS)) {
                    throw new IllegalStateException("start latch timeout");
                }
                return paperPositionService.closePosition(
                        f.principal(),
                        f.account().getPublicId().toString(),
                        BTC,
                        new ClosePositionRequest(null, "0.5", "LONG", null, row1.getId()));
            });
            Future<OrderResponse> second = pool.submit(() -> {
                ready.countDown();
                if (!start.await(15, TimeUnit.SECONDS)) {
                    throw new IllegalStateException("start latch timeout");
                }
                return paperPositionService.closePosition(
                        f.principal(),
                        f.account().getPublicId().toString(),
                        BTC,
                        new ClosePositionRequest(null, "0.5", "LONG", null, row2.getId()));
            });
            assertThat(ready.await(15, TimeUnit.SECONDS)).isTrue();
            start.countDown();
            OrderResponse r1 = first.get(60, TimeUnit.SECONDS);
            OrderResponse r2 = second.get(60, TimeUnit.SECONDS);
            assertThat(r1).isNotNull();
            assertThat(r2).isNotNull();
        } finally {
            pool.shutdownNow();
        }

        List<Order> closes = orderRepository.findByTradeTaskId(f.task().getId()).stream()
                .filter(o -> "CLOSE".equals(o.getPositionEffect()))
                .filter(o -> !"PROTECTION".equalsIgnoreCase(o.getOrderSource()))
                .toList();
        assertThat(closes).hasSize(2);
        assertThat(closes.stream().map(Order::getQuantity)
                .reduce(BigDecimal.ZERO, BigDecimal::add)).isEqualByComparingTo("1");
        assertThat(protectionRepository.findById(protection.getId()).orElseThrow()
                .getCancelRequestedAt()).isNotNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(positionRepository.findByAccountIdAndInstrumentIdAndTradeTaskIdOrderByIdAsc(
                f.account().getId(), BTC, f.task().getId())).hasSize(2);
    }
}
