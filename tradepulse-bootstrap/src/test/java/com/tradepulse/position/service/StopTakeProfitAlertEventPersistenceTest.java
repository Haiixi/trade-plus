package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;

import com.tradepulse.alert.domain.AlertEvent;
import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.repo.AlertEventRepository;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;

/**
 * R19-2 / F-20 真实 PostgreSQL 持久化回归：两个无归属旧持仓共享同一份 NULL 归属 EXECUTED 计划时，
 * 止损告警经真实 {@link AlertEventService} 各落一条独立事件（键含各自持仓 id、aggregatedCount=1）；
 * 同键重复发布仍按原语义静默聚合，换持仓 id 另起一行；最长合法键不超过 alert_events.event_key 列宽。
 *
 * <p>每个用例注册全新用户造数：共享测试上下文中其他测试会给种子用户留下已启用的外部渠道，
 * 导致 {@link AlertEventService#publish} 分发重试变慢；全新用户没有渠道与规则，发布立即 {@code INBOX_ONLY}。
 */
@SpringBootTest
@AutoConfigureMockMvc
class StopTakeProfitAlertEventPersistenceTest {

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private PositionPlanRepository planRepository;

    @Autowired
    private AlertEventRepository alertEventRepository;

    @Autowired
    private AlertEventService alertEventService;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private StrategyAllocationRepository allocationRepository;

    @Autowired
    private PositionRiskMonitor monitor;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    /** 注册一个全新用户并返回 userId：隔离共享上下文里其他测试给种子用户留下的外部渠道。 */
    private Long newUserId() throws Exception {
        String email = "r19-alert-" + UUID.randomUUID() + "@tradepulse.local";
        mockMvc.perform(
                        post("/api/v1/auth/register")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
                .andExpect(status().isCreated());
        return userRepository.findByEmailIgnoreCase(email).orElseThrow().getId();
    }

    private Account newAccount(Long userId) {
        return accountRepository.save(new Account(
                UUID.randomUUID(), userId, "PAPER", "CRYPTO", "USDT",
                new BigDecimal("10000"), "r19-alert-it-" + UUID.randomUUID(), Instant.now()));
    }

    private Position savePosition(Account account, String instrumentId, Long allocationId) {
        Position position = new Position(
                account.getId(), instrumentId, new BigDecimal("1"), new BigDecimal("100"), null);
        position.setDirection("LONG");
        position.setAllocationId(allocationId);
        position.setTradeTaskId(null);
        return positionRepository.save(position);
    }

    private StrategyAllocation saveBucket(Long userId, Long accountId) {
        Instant now = Instant.now();
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "r19-bucket-" + UUID.randomUUID(), "CRYPTO",
                "BINANCE:SPOT:ETHUSDT", "1h", "ACTIVE", 0, null, now, now);
        strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
        strategy = strategyRepository.save(strategy);
        return allocationRepository.save(StrategyAllocation.of(
                userId, accountId, strategy.getId(), new BigDecimal("1000"), null));
    }

    private PositionPlan saveExecutedPlan(
            Long userId, Long accountId, String instrumentId, String input, Instant createdAt,
            Long allocationId, Long tradeTaskId) {
        PositionPlan plan = PositionPlan.draft(
                userId, accountId, instrumentId, "PRICE", input, "{\"qty\":\"1\"}", "{\"allowed\":true}");
        plan.moveTo(PositionPlan.Status.EXECUTED);
        plan.setCreatedAt(createdAt);
        plan.setUpdatedAt(createdAt);
        plan.setAllocationId(allocationId);
        plan.setTradeTaskId(tradeTaskId);
        return planRepository.save(plan);
    }

    private List<AlertEvent> slTpEvents(String keyPrefix) {
        return alertEventRepository.findAll().stream()
                .filter(event -> PositionRiskMonitor.TYPE_SL_TP.equals(event.getEventType()))
                .filter(event -> event.getEventKey().startsWith(keyPrefix))
                .toList();
    }

    /** 有上限等待：后台调度线程可能在测试线程返回后才提交发布事务，轮询直到期望条数或超时。 */
    private List<AlertEvent> awaitSlTpEvents(String keyPrefix, int expectedSize, long timeoutMillis) {
        long deadline = System.nanoTime() + timeoutMillis * 1_000_000L;
        List<AlertEvent> events = slTpEvents(keyPrefix);
        while (events.size() != expectedSize && System.nanoTime() < deadline) {
            try {
                Thread.sleep(100L);
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                break;
            }
            events = slTpEvents(keyPrefix);
        }
        return events;
    }

    /** 有上限观察：在给定时间窗内反复确认行数与聚合计数都不再增长。 */
    private void assertSlTpEventsStable(String keyPrefix, int expectedSize, long windowMillis) {
        long deadline = System.nanoTime() + windowMillis * 1_000_000L;
        while (true) {
            List<AlertEvent> events = slTpEvents(keyPrefix);
            assertThat(events).hasSize(expectedSize);
            assertThat(events).allSatisfy(event -> assertThat(event.getAggregatedCount()).isEqualTo(1));
            if (System.nanoTime() >= deadline) {
                return;
            }
            try {
                Thread.sleep(100L);
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                return;
            }
        }
    }

    /**
     * 账户下一份无归属 EXECUTED 计划（止损 110 高于标记价 90）+ 两个无归属持仓（不同资金桶）：
     * 一次监控恰好落两条 SL_TP_TRIGGERED，键各含自身持仓 id、aggregatedCount 均为 1、
     * payload positionId 各自正确；再监控一次不新增行、aggregatedCount 不变。
     */
    @Test
    void unownedPositionsSharingPlanPersistSeparateEventsByIdentity() throws Exception {
        Long userId = newUserId();
        Account account = newAccount(userId);
        String instrumentId = "TEST:R19MON:" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.now();
        StrategyAllocation bucketA = saveBucket(userId, account.getId());
        StrategyAllocation bucketB = saveBucket(userId, account.getId());

        Position positionA = savePosition(account, instrumentId, bucketA.getId());
        Position positionB = savePosition(account, instrumentId, bucketB.getId());
        assertThat(positionA.getId()).isNotNull();
        assertThat(positionB.getId()).isNotNull();

        PositionPlan plan = saveExecutedPlan(userId, account.getId(), instrumentId,
                "{\"instrumentId\":\"" + instrumentId + "\",\"leverage\":2,\"side\":\"LONG\","
                        + "\"stopMode\":\"PRICE\",\"entry\":\"100\",\"stop\":\"110\",\"target\":null,"
                        + "\"period\":\"INTRADAY\",\"riskLevel\":null}",
                now.minusSeconds(60), null, null);

        // 标记价来源：1d → 1h 最新收盘 90 < 止损 110 → 两个持仓都触发止损
        candleRepository.save(new Candle(
                instrumentId, "TEST", "1h", now.minusSeconds(3600),
                new BigDecimal("95"), new BigDecimal("96"), new BigDecimal("89"), new BigDecimal("90"),
                new BigDecimal("100"), "TEST", now, now));

        monitor.monitor();

        String keyPrefix = "sl-tp:" + account.getId() + ":" + instrumentId + ":"
                + plan.getPublicId() + ":";
        String keyA = keyPrefix + positionA.getId() + ":STOP_LOSS";
        String keyB = keyPrefix + positionB.getId() + ":STOP_LOSS";
        List<AlertEvent> events = awaitSlTpEvents(keyPrefix, 2, 5000L);
        assertThat(events).hasSize(2);
        assertThat(events).extracting(AlertEvent::getEventKey)
                .containsExactlyInAnyOrder(keyA, keyB);

        for (AlertEvent event : events) {
            assertThat(event.getLevel()).isEqualTo("WARN");
            assertThat(event.getAggregatedCount()).isEqualTo(1);
            assertThat(event.getTitle()).contains("止损").contains(instrumentId);
            assertThat(event.getPayload())
                    .contains("\"planPublicId\":\"" + plan.getPublicId() + "\"")
                    .contains("\"tradeTaskId\":null");
        }
        AlertEvent eventA = events.stream().filter(e -> keyA.equals(e.getEventKey())).findFirst().orElseThrow();
        AlertEvent eventB = events.stream().filter(e -> keyB.equals(e.getEventKey())).findFirst().orElseThrow();
        assertThat(eventA.getPayload()).contains("\"positionId\":" + positionA.getId());
        assertThat(eventB.getPayload()).contains("\"positionId\":" + positionB.getId());

        // 再跑一次监控：进程内去重阻止重复发布，不新增行、聚合计数不变（有上限观察一小段时间）
        monitor.monitor();
        assertSlTpEventsStable(keyPrefix, 2, 1000L);
        List<AlertEvent> afterSecondRun = slTpEvents(keyPrefix);
        assertThat(afterSecondRun).hasSize(2);
        assertThat(afterSecondRun).allSatisfy(event -> assertThat(event.getAggregatedCount()).isEqualTo(1));
        assertThat(afterSecondRun).extracting(AlertEvent::getEventKey)
                .containsExactlyInAnyOrder(keyA, keyB);
    }

    /** AlertEventService 原语义：同键在静默窗口内聚合为一条；只差持仓 id 的键另起一行。 */
    @Test
    void alertEventServiceAggregatesSamePositionKeyAndSeparatesDifferentPositionKeys() throws Exception {
        Long userId = newUserId();
        String instrumentId = "TEST:R19AGG:" + UUID.randomUUID().toString().substring(0, 8);
        UUID planPublicId = UUID.randomUUID();
        long accountId = 900_000L + Math.abs(UUID.randomUUID().getMostSignificantBits() % 100_000);
        long positionIdA = 7001L;
        long positionIdB = 7002L;
        String keyA = PositionRiskMonitor.stopTakeProfitEventKey(
                accountId, instrumentId, planPublicId, positionIdA, PositionRiskMonitor.KEY_STOP_LOSS);
        String keyB = PositionRiskMonitor.stopTakeProfitEventKey(
                accountId, instrumentId, planPublicId, positionIdB, PositionRiskMonitor.KEY_STOP_LOSS);

        Instant before = Instant.now();
        alertEventService.publish(userId, PositionRiskMonitor.TYPE_SL_TP, AlertLevel.WARN,
                "聚合测试", "同一持仓重复", "{\"positionId\":" + positionIdA + "}", keyA);
        alertEventService.publish(userId, PositionRiskMonitor.TYPE_SL_TP, AlertLevel.WARN,
                "聚合测试", "同一持仓重复", "{\"positionId\":" + positionIdA + "}", keyA);
        alertEventService.publish(userId, PositionRiskMonitor.TYPE_SL_TP, AlertLevel.WARN,
                "独立测试", "另一持仓", "{\"positionId\":" + positionIdB + "}", keyB);

        Instant after = before.minusSeconds(5);
        List<AlertEvent> rowsA = alertEventRepository
                .findByUserIdAndEventKeyAndCreatedAtAfterOrderByCreatedAtDesc(userId, keyA, after);
        assertThat(rowsA).hasSize(1);
        assertThat(rowsA.get(0).getAggregatedCount()).isEqualTo(2);
        List<AlertEvent> rowsB = alertEventRepository
                .findByUserIdAndEventKeyAndCreatedAtAfterOrderByCreatedAtDesc(userId, keyB, after);
        assertThat(rowsB).hasSize(1);
        assertThat(rowsB.get(0).getAggregatedCount()).isEqualTo(1);
        assertThat(rowsB.get(0).getEventKey()).isNotEqualTo(keyA);
    }

    /** 最长合法键（159 字符）经真实 AlertEventService 落库，列宽约束（160）不截断、不拒绝。 */
    @Test
    void longestStopTakeProfitEventKeyPersistsWithinRealColumnWidth() throws Exception {
        Long userId = newUserId();
        String instrumentId = ("TEST:R19LEN:" + UUID.randomUUID().toString().replace("-", "")
                + UUID.randomUUID().toString().replace("-", "")).substring(0, 64);
        UUID planPublicId = UUID.randomUUID();
        String key = PositionRiskMonitor.stopTakeProfitEventKey(
                Long.MAX_VALUE, instrumentId, planPublicId, Long.MAX_VALUE,
                PositionRiskMonitor.KEY_TAKE_PROFIT);

        assertThat(key).hasSize(159);
        alertEventService.publish(userId, PositionRiskMonitor.TYPE_SL_TP, AlertLevel.WARN,
                "最长键", "最长键", "{}", key);

        String persisted = jdbcTemplate.queryForObject(
                "select event_key from alert_events where user_id = ? and event_key = ?",
                String.class, userId, key);
        assertThat(persisted).isEqualTo(key);
        assertThat(persisted.length()).isLessThanOrEqualTo(160);
        Integer columnLength = jdbcTemplate.queryForObject(
                "select character_maximum_length from information_schema.columns"
                        + " where table_schema = current_schema() and table_name = 'alert_events'"
                        + " and column_name = 'event_key'",
                Integer.class);
        assertThat(columnLength).isEqualTo(160);
    }
}
