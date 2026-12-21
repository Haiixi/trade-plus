package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.domain.UserStatus;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Fill;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.dto.response.AccountAllocationsResponse;
import com.tradepulse.position.dto.response.AllocationStats;
import com.tradepulse.position.dto.response.AllocationView;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;

/**
 * 资金桶费用按账户费率（A02）：账户费率设置后 fees / realized / totalFees 按新费率，
 * 未设置回退默认 0.0005。独立测试用户，前后清理，不污染共享 Testcontainers 库。
 */
@SpringBootTest
class StrategyAllocationFeeRateTest {

    private static final String CLASS_EMAIL = "allocation-fee-rate@test.local";

    @Autowired
    private StrategyAllocationService service;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private StrategyAllocationRepository allocationRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private FillRepository fillRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private org.springframework.transaction.support.TransactionTemplate transactionTemplate;

    private Long userId;

    @BeforeEach
    void setUp() {
        cleanup();
        Instant now = Instant.now();
        User user = userRepository.save(new User(
                UUID.randomUUID(), CLASS_EMAIL,
                "$2a$10$allocationfeeratefixturehash0000000000000000000000",
                UserRole.USER, UserStatus.ACTIVE, 0, now, now));
        userId = user.getId();
    }

    @AfterEach
    void tearDown() {
        cleanup();
    }

    private void cleanup() {
        transactionTemplate.executeWithoutResult(status ->
                userRepository.findByEmailIgnoreCase(CLASS_EMAIL).ifPresent(user -> {
                    for (Account account : accountRepository.findByUserIdOrderByCreatedAtDesc(user.getId())) {
                        var orderIds = orderRepository.findByAccountIdOrderByCreatedAtDesc(account.getId())
                                .stream().map(Order::getId).toList();
                        if (!orderIds.isEmpty()) {
                            fillRepository.deleteByOrderIdIn(orderIds);
                        }
                        orderRepository.deleteByAccountId(account.getId());
                        // 持仓行引用资金桶与账户：先删持仓，再删桶与账户
                        positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId())
                                .forEach(positionRepository::delete);
                        allocationRepository.findByAccountIdOrderByCreatedAtAsc(account.getId())
                                .forEach(allocationRepository::delete);
                    }
                    for (Strategy strategy : strategyRepository.findByUserIdOrderByUpdatedAtDesc(user.getId())) {
                        strategyRepository.delete(strategy);
                    }
                    accountRepository.findByUserIdOrderByCreatedAtDesc(user.getId())
                            .forEach(accountRepository::delete);
                    userRepository.delete(user);
                }));
    }

    private Account newAccount(String feeRate) {
        Account account = new Account(
                UUID.randomUUID(), userId, "PAPER", "CRYPTO", "USDT",
                new BigDecimal("10000"), "费率资金桶测试", Instant.now());
        account.setFeeRate(feeRate == null ? null : new BigDecimal(feeRate));
        return accountRepository.save(account);
    }

    private StrategyAllocation newAllocation(Account account) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "fee-allocation-" + UUID.randomUUID(), "CRYPTO",
                "BINANCE:SPOT:BTCUSDT", "1d", "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(com.tradepulse.strategy.support.ExecutionConfigFactory.defaultOff());
        strategy = strategyRepository.save(strategy);
        return allocationRepository.save(StrategyAllocation.of(
                userId, account.getId(), strategy.getId(), new BigDecimal("5000"), null));
    }

    private void seedFilledOrder(Account account, StrategyAllocation allocation, String side,
                                 String qty, String price) {
        Order order = new Order(
                UUID.randomUUID(), account.getId(), "BINANCE:SPOT:BTCUSDT", side,
                new BigDecimal(qty), new BigDecimal(price), "FILLED", "PAPER",
                "fee-cl-" + UUID.randomUUID(), Instant.now(), Instant.now());
        order.setAllocationId(allocation.getId());
        orderRepository.save(order);
    }

    private void seedDirectionalFilledOrder(Account account, StrategyAllocation allocation,
                                            String side, String qty, String price,
                                            String direction, String positionEffect) {
        Order order = new Order(
                UUID.randomUUID(), account.getId(), "BINANCE:SPOT:BTCUSDT", side,
                new BigDecimal(qty), new BigDecimal(price), "FILLED", "PAPER",
                "fee-cl-" + UUID.randomUUID(), Instant.now(), Instant.now());
        order.setAllocationId(allocation.getId());
        order.setDirection(direction);
        order.setPositionEffect(positionEffect);
        orderRepository.save(order);
    }

    private Order seedRealOrder(Account account, StrategyAllocation allocation, String status,
                                String side, String qty, String price,
                                String direction, String positionEffect) {
        Order order = new Order(
                UUID.randomUUID(), account.getId(), "BINANCE:SWAP:BTC-USDT", side,
                new BigDecimal(qty), new BigDecimal(price), status, "LIVE",
                "real-ord-" + UUID.randomUUID(), Instant.now(), Instant.now());
        order.setVenue("DEEPCOIN");
        order.setAllocationId(allocation.getId());
        order.setDirection(direction);
        order.setPositionEffect(positionEffect);
        return orderRepository.saveAndFlush(order);
    }

    private void seedRealFill(Order order, String qty, String price, String fee,
                              String realizedPnl, String tradeId, String contracts) {
        Fill fill = new Fill(
                order.getId(), new BigDecimal(qty), new BigDecimal(price),
                new BigDecimal(fee), Instant.now());
        fill.setVenue("DEEPCOIN");
        fill.setVenueTradeId(tradeId);
        fill.setFeeCcy("USDT");
        fill.setContracts(new BigDecimal(contracts));
        fill.setRealizedPnl(realizedPnl == null ? null : new BigDecimal(realizedPnl));
        fill.setDirection(order.getDirection());
        fill.setPositionEffect(order.getPositionEffect());
        fillRepository.saveAndFlush(fill);
    }

    /** F-24：REAL 订单按 fills 的实际 fee/realized_pnl 归因（含部分成交后撤单），PAPER 仍按 feeRate。 */
    @Test
    void realFillsDriveAttribution_andPaperStillUsesFeeRate() {
        Account account = newAccount("0.001");
        StrategyAllocation allocation = newAllocation(account);

        Order realOpen = seedRealOrder(account, allocation, "CANCELED", "BUY",
                "0.01", "100000", "LONG", "OPEN");
        seedRealFill(realOpen, "0.002", "100000", "0.06", "0", "T-OPEN-1", "2");

        Order realClosePartial = seedRealOrder(account, allocation, "CANCELED", "SELL",
                "0.01", "110000", "LONG", "CLOSE");
        seedRealFill(realClosePartial, "0.002", "110000", "0.022", "20", "T-CLOSE-1", "2");

        Order realCloseFilled = seedRealOrder(account, allocation, "FILLED", "SELL",
                "0.01", "110000", "LONG", "CLOSE");
        seedRealFill(realCloseFilled, "0.001", "110000", "0.1", "10", "T-CLOSE-2A", "1");
        seedRealFill(realCloseFilled, "0.001", "110000", "0.2", "5", "T-CLOSE-2B", "1");

        // 无 fills 的 REAL 订单：按 0 处理，不回退订单估算
        seedRealOrder(account, allocation, "REJECTED", "BUY", "0.01", "100000", "LONG", "OPEN");

        // PAPER：买 1@100 + 卖 1@110 → 手续费 0.21、毛盈亏 10
        seedFilledOrder(account, allocation, "BUY", "1", "100");
        seedFilledOrder(account, allocation, "SELL", "1", "110");

        AllocationView view = service.list(userId, account.getPublicId().toString())
                .items().get(0);

        // fees = 0.06 + 0.022 + 0.1 + 0.2 + 0.21 = 0.592
        assertThat(view.fees()).isEqualByComparingTo("0.592");
        // gross = 0 + 20 + 15 + 10 = 45；realized = 45 − 0.592 = 44.408
        assertThat(view.realizedPnl()).isEqualByComparingTo("44.408");
        // REAL 两个有成交的 CLOSE 订单 + PAPER 一笔 = 3
        assertThat(view.closedTrades()).isEqualTo(3);
        assertThat(view.winCount()).isEqualTo(3);
    }

    /** 买 1@100 + 卖 1@110：账户费率 0.001 → fees 0.21，realized 9.79。 */
    @Test
    void feesFollowAccountFeeRate() {
        Account account = newAccount("0.001");
        StrategyAllocation allocation = newAllocation(account);
        seedFilledOrder(account, allocation, "BUY", "1", "100");
        seedFilledOrder(account, allocation, "SELL", "1", "110");

        AllocationView view = service.list(userId, account.getPublicId().toString())
                .items().get(0);

        assertThat(view.fees()).isEqualByComparingTo("0.21");
        assertThat(view.realizedPnl()).isEqualByComparingTo("9.79");

        AllocationStats stats = service.stats(userId, allocation.getPublicId().toString());
        assertThat(stats.fees()).isEqualByComparingTo("0.21");
        assertThat(stats.realizedPnl()).isEqualByComparingTo("9.79");
    }

    /** 未设置账户费率：回退默认 0.0005 → fees 0.105，realized 9.895。 */
    @Test
    void feesFallBackToDefaultFeeRate() {
        Account account = newAccount(null);
        StrategyAllocation allocation = newAllocation(account);
        seedFilledOrder(account, allocation, "BUY", "1", "100");
        seedFilledOrder(account, allocation, "SELL", "1", "110");

        AccountAllocationsResponse response = service.list(userId, account.getPublicId().toString());

        assertThat(response.totalFees()).isEqualByComparingTo("0.105");
        AllocationView view = response.items().get(0);
        assertThat(view.fees()).isEqualByComparingTo("0.105");
        assertThat(view.realizedPnl()).isEqualByComparingTo("9.895");
    }

    /** 空头往返（需求 A12）：开空 1@100、平空 1@90 → 已实现 (100−90) − 手续费 = 9.895。 */
    @Test
    void shortRoundTrip_realizedPnlIsDirectionAware() {
        Account account = newAccount(null);
        StrategyAllocation allocation = newAllocation(account);
        seedDirectionalFilledOrder(account, allocation, "SELL", "1", "100", "SHORT", "OPEN");
        seedDirectionalFilledOrder(account, allocation, "BUY", "1", "90", "SHORT", "CLOSE");

        AllocationView view = service.list(userId, account.getPublicId().toString())
                .items().get(0);

        // 手续费 = (100 + 90) × 0.0005 = 0.095；盈亏 = (100−90) − 0.095 = 9.905
        assertThat(view.realizedPnl()).isEqualByComparingTo("9.905");
        assertThat(view.closedTrades()).isEqualTo(1);
        assertThat(view.winCount()).isEqualTo(1);
    }

    /** 桶内浮动盈亏按方向（需求 A12）：空头均价 100、现价 90 → 浮盈 10。 */
    @Test
    void shortPositionUnrealizedPnlIsDirectionAware() {
        Account account = newAccount(null);
        StrategyAllocation allocation = newAllocation(account);
        Position position = new Position(
                account.getId(), "BINANCE:SPOT:BTCUSDT", new BigDecimal("1"), new BigDecimal("100"), null);
        position.setDirection("SHORT");
        position.setAllocationId(allocation.getId());
        positionRepository.save(position);
        candleRepository.save(new Candle(
                "BINANCE:SPOT:BTCUSDT", "BINANCE", "1d", Instant.now().minusSeconds(86400),
                new BigDecimal("90"), new BigDecimal("90"), new BigDecimal("90"), new BigDecimal("90"),
                new BigDecimal("100"), "TEST", Instant.now(), Instant.now()));

        AllocationView view = service.list(userId, account.getPublicId().toString())
                .items().get(0);

        assertThat(view.unrealizedPnl()).isEqualByComparingTo("10");
    }
}
