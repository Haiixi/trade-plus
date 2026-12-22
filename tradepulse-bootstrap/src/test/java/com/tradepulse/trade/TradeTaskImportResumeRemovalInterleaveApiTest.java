package com.tradepulse.trade;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicReference;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.execution.ExecutionBucketGate;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Fill;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.PaperAudit;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PaperAuditRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.ExecutionModeService;
import com.tradepulse.position.service.SignalPlanPoller;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.domain.TradeTaskLog;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.AccountMembershipLock;
import com.tradepulse.trade.service.TradeTaskLock;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 第 10 轮缺陷修复回归（F-10 存量导入 / F-11 批量恢复候选失效 / F-12 冻结时并发删除）：
 *
 * <ul>
 *   <li>r10a–r10f：冻结期间首次导入为暂停、双向并发时序、并发首次导入幂等、正常账户兼容；</li>
 *   <li>r10g–r10m：批量恢复在行锁内复核资格、关闭先/后双向时序、同批其余候选、重复恢复、
 *       用户主动开启、冻结拒绝、候选删除跳过；</li>
 *   <li>r10n–r10r：冻结跳过已被删除的交易并正常提交（无其他交易 / 有其他交易 / 跨账户隔离），
 *       以及删除先持有行锁时冻结等待的反向顺序。</li>
 * </ul>
 *
 * <p>真实 Spring MockMvc + Testcontainers，两个线程各自一个事务；用 spy 在资金桶门 /
 * 账户咨询锁 / 交易行锁处停住线程并用 1 秒未返回断言构造先后顺序。每个用例打印以 {@code R10 } 开头的关键状态行。
 */
@SpringBootTest
@AutoConfigureMockMvc
class TradeTaskImportResumeRemovalInterleaveApiTest {

    private static final String CURSOR_NAME = "signals_plan.last_id";
    private static final long AWAIT_SECONDS = 15;
    private static final long PROBE_TIMEOUT_SECONDS = 30;
    private static final long MUST_STILL_WAIT_SECONDS = 1;

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private JsonMapper jsonMapper;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private SignalRepository signalRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private FillRepository fillRepository;

    @Autowired
    private PaperAuditRepository paperAuditRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private StrategySubscriptionRepository subscriptionRepository;

    @Autowired
    private StrategyAllocationRepository allocationRepository;

    @Autowired
    private ExecutionModeService executionModeService;

    @Autowired
    private TradeTaskRepository tradeTaskRepository;

    @Autowired
    private TradeTaskLogRepository tradeTaskLogRepository;

    @Autowired
    private ExecutionTaskCursorRepository cursorRepository;

    @Autowired
    private SignalPlanPoller poller;

    @MockitoSpyBean
    private ExecutionBucketGate bucketGate;

    @MockitoSpyBean
    private AccountMembershipLock accountMembershipLock;

    @MockitoSpyBean
    private TradeTaskLock taskLock;

    @AfterEach
    void resetSpies() {
        Mockito.reset(bucketGate, accountMembershipLock, taskLock);
    }

    // ------------------------------------------------------------------
    // R10-1 F-10 存量导入

    /**
     * r10a 串行（评审者场景）：冻结后首次导入为暂停，直到显式恢复；恢复前零新单、零成交、零持仓，
     * 恢复后新鲜信号出单；重复列表查询幂等。
     */
    @Test
    void r10a_importDuringFreezeIsPausedUntilExplicitResume() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10A");
        String accountPublicId = createAccount(ctx.token(), "R10a冻结导入", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        freezeAccount(ctx.token(), accountPublicId);

        MvcResult list = mockMvc.perform(get("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode items = jsonMapper.readTree(list.getResponse().getContentAsString()).get("items");
        assertThat(items.size()).isEqualTo(1);
        String importedPublicId = items.get(0).get("publicId").asString();
        TradeTask imported = taskByPublicId(importedPublicId);
        List<String> initialEvents = eventsByIdAsc(imported.getId());

        // 账户、交易、订阅、金额、模式、桶与日志
        assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
        assertThat(imported.getOrigin()).isEqualTo(TradeTask.ORIGIN_IMPORTED);
        assertThat(imported.isEnabled()).isTrue();
        assertThat(imported.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
        assertThat(imported.getAmount()).isEqualByComparingTo("1000");
        assertThat(imported.getAllocationId()).isEqualTo(legacy.allocationId());
        assertThat(taskViewStatus(ctx.token(), importedPublicId)).isEqualTo("PAUSED");
        assertThat(items.get(0).get("pauseReason").asString()).isEqualTo("ACCOUNT_FROZEN");
        assertThat(subscriptionStatusOf(imported)).isEqualTo("ACTIVE");
        assertThat(executionModeOf(imported)).isEqualTo("AUTO");
        assertThat(initialEvents).containsExactly("IMPORTED", "SUSPENDED");
        String frozenViewState = taskViewStatus(ctx.token(), importedPublicId);
        String frozenAccountStatus = accountByPublicId(accountPublicId).getStatus();
        boolean frozenEnabled = imported.isEnabled();
        String frozenPause = imported.getSuspendedReason();
        String frozenSub = subscriptionStatusOf(imported);
        String frozenMode = executionModeOf(imported);

        // 解冻后仍是暂停；送新鲜信号并真实轮询：零新单、零成交、零持仓
        unfreezeAccount(ctx.token(), accountPublicId);
        TradeTask unfrozen = taskByPublicId(importedPublicId);
        assertThat(unfrozen.isEnabled()).isTrue();
        assertThat(unfrozen.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
        assertThat(taskViewStatus(ctx.token(), importedPublicId)).isEqualTo("PAUSED");
        sendFreshSignalAndPoll(unfrozen, 300);
        List<Order> ordersBeforeResume = ordersOfTask(unfrozen.getId());
        List<Fill> fillsBeforeResume = fillsOfTask(unfrozen.getId());
        List<Position> positionsBeforeResume = positionRepository.findByAllocationId(legacy.allocationId());
        assertThat(ordersBeforeResume).isEmpty();
        assertThat(fillsBeforeResume).isEmpty();
        assertThat(positionsBeforeResume).isEmpty();
        assertThat(accountByPublicId(accountPublicId).getCash()).isEqualByComparingTo("10000");

        // 显式恢复：resumed=1、failed 空、RUNNING、日志追加 RESUMED
        MvcResult resumeResult = resumeByReason(ctx.token(), accountPublicId);
        assertThat(resumeResult.getResponse().getStatus()).isEqualTo(200);
        JsonNode resumeBody = jsonMapper.readTree(resumeResult.getResponse().getContentAsString());
        assertThat(resumeBody.get("resumed").asInt()).isEqualTo(1);
        assertThat(resumeBody.get("failed").size()).isZero();
        TradeTask resumed = taskByPublicId(importedPublicId);
        assertThat(resumed.getSuspendedReason()).isNull();
        assertThat(taskViewStatus(ctx.token(), importedPublicId)).isEqualTo("RUNNING");
        List<String> resumedEvents = eventsByIdAsc(resumed.getId());
        assertThat(resumedEvents).containsExactly("IMPORTED", "SUSPENDED", "RESUMED");

        // 恢复后新鲜信号出单
        backdateEnabledLogs(resumed.getId(), Instant.now().minusSeconds(150));
        sendFreshSignalAndPoll(resumed, 340);
        List<Order> ordersAfterResume = ordersOfTask(resumed.getId());
        assertThat(ordersAfterResume).isNotEmpty();
        assertThat(ordersAfterResume.get(0).getStatus()).isEqualTo("NEW");

        // 重复 GET 列表两次：仍是 1 项、没有重复导入
        MvcResult secondList = mockMvc.perform(get("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andReturn();
        MvcResult thirdList = mockMvc.perform(get("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode secondBody = jsonMapper.readTree(secondList.getResponse().getContentAsString());
        JsonNode thirdBody = jsonMapper.readTree(thirdList.getResponse().getContentAsString());
        assertThat(secondBody.get("summary").get("total").asInt()).isEqualTo(1);
        assertThat(thirdBody.get("summary").get("total").asInt()).isEqualTo(1);
        assertThat(secondBody.get("items").size()).isEqualTo(1);
        assertThat(thirdBody.get("items").size()).isEqualTo(1);
        assertThat(thirdBody.get("items").get(0).get("publicId").asString()).isEqualTo(importedPublicId);

        System.out.println("R10 a origin=" + imported.getOrigin()
                + " account=" + frozenAccountStatus
                + " enabled=" + frozenEnabled
                + " pause=" + frozenPause
                + " view=" + frozenViewState
                + " sub=" + frozenSub
                + " mode=" + frozenMode
                + " amount=" + imported.getAmount().stripTrailingZeros().toPlainString()
                + " events=" + initialEvents
                + " beforeResumeOrders=" + ordersBeforeResume.size()
                + " beforeResumeFills=" + fillsBeforeResume.size()
                + " beforeResumePositions=" + positionsBeforeResume.size()
                + " resumed=" + resumeBody.get("resumed")
                + " resumedEvents=" + resumedEvents
                + " afterResumeOrders=" + ordersAfterResume.stream().map(Order::getStatus).toList()
                + " listTotals=" + secondBody.get("summary").get("total")
                + "/" + thirdBody.get("summary").get("total"));
    }

    /**
     * r10b 导入先提交、冻结随后联动暂停：冻结线程停在资金桶门之前，主线程 GET 列表导入为 RUNNING，
     * 放行冻结后联动暂停；解冻未恢复零新单，恢复后新鲜信号出单。
     */
    @Test
    void r10b_importCommitsFirstThenFreezeSuspends() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10B");
        String accountPublicId = createAccount(ctx.token(), "R10b导入先行", "10000");
        setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");

        CountDownLatch freezeBeforeBucketGate = new CountDownLatch(1);
        CountDownLatch releaseFreeze = new CountDownLatch(1);
        AtomicReference<Thread> freezingThread = new AtomicReference<>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezingThread.get()) {
                freezeBeforeBucketGate.countDown();
                if (!releaseFreeze.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R10b freeze probe timeout");
                }
            }
            call.callRealMethod();
            return null;
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> freeze = pool.submit(() -> {
                freezingThread.set(Thread.currentThread());
                return freezeRequest(ctx.token(), accountPublicId);
            });
            assertThat(freezeBeforeBucketGate.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10b 冻结线程应停在资金桶门之前").isTrue();
            assertThat(freeze.isDone()).isFalse();

            MvcResult list = mockMvc.perform(get("/api/v1/trade-tasks")
                            .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                    .andExpect(status().isOk())
                    .andReturn();
            JsonNode items = jsonMapper.readTree(list.getResponse().getContentAsString()).get("items");
            assertThat(items.size()).isEqualTo(1);
            String importedPublicId = items.get(0).get("publicId").asString();
            TradeTask imported = taskByPublicId(importedPublicId);
            assertThat(imported.isEnabled()).isTrue();
            assertThat(imported.getSuspendedReason()).isNull();
            assertThat(taskViewStatus(ctx.token(), importedPublicId)).isEqualTo("RUNNING");
            assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED");

            releaseFreeze.countDown();
            MvcResult freezeResult = freeze.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
            Account frozenAccount = accountByPublicId(accountPublicId);
            TradeTask frozenTask = taskByPublicId(importedPublicId);
            List<String> frozenEvents = eventsByIdAsc(frozenTask.getId());
            assertThat(frozenAccount.getStatus()).isEqualTo("FROZEN");
            assertThat(frozenTask.isEnabled()).isTrue();
            assertThat(frozenTask.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
            assertThat(frozenEvents).containsExactly("IMPORTED", "SUSPENDED");
            assertThat(latestFreezeAuditDetail(ctx, accountPublicId)).contains("暂停交易 1 个");

            unfreezeAccount(ctx.token(), accountPublicId);
            TradeTask unfrozen = taskByPublicId(importedPublicId);
            assertThat(unfrozen.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
            sendFreshSignalAndPoll(unfrozen, 300);
            List<Order> ordersBeforeResume = ordersOfTask(unfrozen.getId());
            assertThat(ordersBeforeResume).isEmpty();

            MvcResult resumeResult = resumeByReason(ctx.token(), accountPublicId);
            assertThat(resumeResult.getResponse().getStatus()).isEqualTo(200);
            JsonNode resumeBody = jsonMapper.readTree(resumeResult.getResponse().getContentAsString());
            assertThat(resumeBody.get("resumed").asInt()).isEqualTo(1);
            TradeTask resumed = taskByPublicId(importedPublicId);
            backdateEnabledLogs(resumed.getId(), Instant.now().minusSeconds(150));
            sendFreshSignalAndPoll(resumed, 340);
            List<Order> ordersAfterResume = ordersOfTask(resumed.getId());
            assertThat(ordersAfterResume).isNotEmpty();
            assertThat(ordersAfterResume.get(0).getStatus()).isEqualTo("NEW");

            System.out.println("R10 b importedBeforeFreeze(enabled=" + imported.isEnabled()
                    + ",pause=" + imported.getSuspendedReason()
                    + ",view=" + "RUNNING"
                    + ",events=" + List.of("IMPORTED") + ")"
                    + " freezeHTTP=" + freezeResult.getResponse().getStatus()
                    + " account=" + frozenAccount.getStatus()
                    + " task(enabled=" + frozenTask.isEnabled()
                    + ",pause=" + frozenTask.getSuspendedReason() + ")"
                    + " frozenEvents=" + frozenEvents
                    + " ordersBeforeResume=" + ordersBeforeResume.size()
                    + " resumed=" + resumeBody.get("resumed")
                    + " ordersAfterResume=" + ordersAfterResume.stream().map(Order::getStatus).toList());
        } finally {
            releaseFreeze.countDown();
            pool.shutdownNow();
        }
    }

    /**
     * r10c 冻结先提交、导入等待后为暂停：导入线程停在资金桶门之前，主线程冻结完成后放行，
     * 导入结果为暂停（同 r10a 状态与日志），列表 200。
     */
    @Test
    void r10c_freezeCommitsFirstThenWaitingImportBecomesPaused() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10C");
        String accountPublicId = createAccount(ctx.token(), "R10c冻结先行", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");

        CountDownLatch importBeforeBucketGate = new CountDownLatch(1);
        CountDownLatch releaseImport = new CountDownLatch(1);
        AtomicReference<Thread> importingThread = new AtomicReference<>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == importingThread.get()) {
                importBeforeBucketGate.countDown();
                if (!releaseImport.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R10c import probe timeout");
                }
            }
            call.callRealMethod();
            return null;
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService pool = Executors.newSingleThreadExecutor();
        try {
            Future<MvcResult> importFuture = pool.submit(() -> {
                importingThread.set(Thread.currentThread());
                return mockMvc.perform(get("/api/v1/trade-tasks")
                                .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                        .andReturn();
            });
            assertThat(importBeforeBucketGate.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10c 导入线程应停在资金桶门之前").isTrue();
            assertThat(importFuture.isDone()).isFalse();

            MvcResult freezeResult = freezeRequest(ctx.token(), accountPublicId);
            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
            // 第 11 轮（F-10）：冻结提交时已把该存量订阅导入为「已暂停」交易，交易表不再为空
            List<TradeTask> frozenImported = tradeTaskRepository.findByUserId(ctx.userId());
            assertThat(frozenImported).hasSize(1);
            assertThat(frozenImported.get(0).getOrigin()).isEqualTo(TradeTask.ORIGIN_IMPORTED);
            assertThat(frozenImported.get(0).isEnabled()).isTrue();
            assertThat(frozenImported.get(0).getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
            assertThat(eventsByIdAsc(frozenImported.get(0).getId())).containsExactly("IMPORTED", "SUSPENDED");

            releaseImport.countDown();
            MvcResult list = importFuture.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            assertThat(list.getResponse().getStatus()).isEqualTo(200);
            JsonNode body = jsonMapper.readTree(list.getResponse().getContentAsString());
            JsonNode items = body.get("items");
            assertThat(items.size()).isEqualTo(1);
            String importedPublicId = items.get(0).get("publicId").asString();
            TradeTask imported = taskByPublicId(importedPublicId);
            List<String> events = eventsByIdAsc(imported.getId());

            assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
            assertThat(imported.getOrigin()).isEqualTo(TradeTask.ORIGIN_IMPORTED);
            assertThat(imported.isEnabled()).isTrue();
            assertThat(imported.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
            assertThat(imported.getAmount()).isEqualByComparingTo("1000");
            assertThat(imported.getAllocationId()).isEqualTo(legacy.allocationId());
            assertThat(taskViewStatus(ctx.token(), importedPublicId)).isEqualTo("PAUSED");
            assertThat(subscriptionStatusOf(imported)).isEqualTo("ACTIVE");
            assertThat(executionModeOf(imported)).isEqualTo("AUTO");
            assertThat(events).containsExactly("IMPORTED", "SUSPENDED");

            System.out.println("R10 c listHTTP=" + list.getResponse().getStatus()
                    + " account=" + accountByPublicId(accountPublicId).getStatus()
                    + " origin=" + imported.getOrigin()
                    + " enabled=" + imported.isEnabled()
                    + " pause=" + imported.getSuspendedReason()
                    + " view=" + taskViewStatus(ctx.token(), importedPublicId)
                    + " sub=" + subscriptionStatusOf(imported)
                    + " mode=" + executionModeOf(imported)
                    + " events=" + events);
        } finally {
            releaseImport.countDown();
            pool.shutdownNow();
        }
    }

    /**
     * r10d 导入持有资金桶门与账户咨询锁时冻结等待：导入线程取门并取得咨询锁后暂停，冻结线程进入
     * 资金桶门调用并至少 1 秒未返回；放行导入提交为 RUNNING 后，冻结返回 200 并暂停该交易。
     */
    @Test
    void r10d_importHoldsAdvisoryLockThenFreezeWaits() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10D");
        String accountPublicId = createAccount(ctx.token(), "R10d导入持锁", "10000");
        setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");

        CountDownLatch importHeldAdvisoryLock = new CountDownLatch(1);
        CountDownLatch releaseImport = new CountDownLatch(1);
        CountDownLatch freezeEnteredBucketGate = new CountDownLatch(1);
        AtomicReference<Thread> importingThread = new AtomicReference<>();
        AtomicReference<Thread> freezingThread = new AtomicReference<>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == importingThread.get()) {
                call.callRealMethod();
                importHeldAdvisoryLock.countDown();
                if (!releaseImport.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R10d import probe timeout");
                }
                return null;
            }
            call.callRealMethod();
            return null;
        }).when(accountMembershipLock).lock(Mockito.anyLong());
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezingThread.get()) {
                freezeEnteredBucketGate.countDown();
            }
            call.callRealMethod();
            return null;
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> importFuture = pool.submit(() -> {
                importingThread.set(Thread.currentThread());
                return mockMvc.perform(get("/api/v1/trade-tasks")
                                .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                        .andReturn();
            });
            assertThat(importHeldAdvisoryLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10d 导入线程应已取得咨询锁并停住").isTrue();

            Future<MvcResult> freezeFuture = pool.submit(() -> {
                freezingThread.set(Thread.currentThread());
                return freezeRequest(ctx.token(), accountPublicId);
            });
            assertThat(freezeEnteredBucketGate.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10d 冻结线程应进入资金桶门调用").isTrue();
            assertStillWaiting(freezeFuture, "R10d-freeze");
            assertThat(importFuture.isDone()).isFalse();

            releaseImport.countDown();
            MvcResult importResult = importFuture.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            MvcResult freezeResult = freezeFuture.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            JsonNode items = jsonMapper.readTree(importResult.getResponse().getContentAsString()).get("items");
            assertThat(importResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(items.size()).isEqualTo(1);
            String importedPublicId = items.get(0).get("publicId").asString();
            TradeTask imported = taskByPublicId(importedPublicId);
            List<String> events = eventsByIdAsc(imported.getId());

            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
            assertThat(imported.isEnabled()).isTrue();
            assertThat(imported.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
            assertThat(events).containsExactly("IMPORTED", "SUSPENDED");
            assertThat(latestFreezeAuditDetail(ctx, accountPublicId)).contains("暂停交易 1 个");

            System.out.println("R10 d freezeWaited=true importHTTP=" + importResult.getResponse().getStatus()
                    + " freezeHTTP=" + freezeResult.getResponse().getStatus()
                    + " account=" + accountByPublicId(accountPublicId).getStatus()
                    + " task(enabled=" + imported.isEnabled()
                    + ",pause=" + imported.getSuspendedReason() + ")"
                    + " events=" + events);
        } finally {
            releaseImport.countDown();
            pool.shutdownNow();
        }
    }

    /**
     * r10e 并发首次导入只导入一次：第一个列表请求持有资金桶门与账户咨询锁并暂停，第二个列表请求
     * 在资金桶门等待；放行后两个请求都 200，该订阅名下只有 1 个交易，IMPORTED 日志只有 1 条。
     */
    @Test
    void r10e_concurrentFirstImportsCreateOnlyOneTask() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10E");
        String accountPublicId = createAccount(ctx.token(), "R10e并发导入", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");

        CountDownLatch firstHeldAdvisoryLock = new CountDownLatch(1);
        CountDownLatch releaseFirst = new CountDownLatch(1);
        CountDownLatch secondEnteredBucketGate = new CountDownLatch(1);
        AtomicReference<Thread> firstThread = new AtomicReference<>();
        AtomicReference<Thread> secondThread = new AtomicReference<>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == firstThread.get()) {
                call.callRealMethod();
                firstHeldAdvisoryLock.countDown();
                if (!releaseFirst.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R10e first import probe timeout");
                }
                return null;
            }
            call.callRealMethod();
            return null;
        }).when(accountMembershipLock).lock(Mockito.anyLong());
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == secondThread.get()) {
                secondEnteredBucketGate.countDown();
            }
            call.callRealMethod();
            return null;
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> first = pool.submit(() -> {
                firstThread.set(Thread.currentThread());
                return listTradeTasks(ctx);
            });
            assertThat(firstHeldAdvisoryLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10e 第一个导入线程应已取得咨询锁并停住").isTrue();

            Future<MvcResult> second = pool.submit(() -> {
                secondThread.set(Thread.currentThread());
                return listTradeTasks(ctx);
            });
            assertThat(secondEnteredBucketGate.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10e 第二个导入线程应进入资金桶门调用").isTrue();
            assertStillWaiting(second, "R10e-second-import");

            releaseFirst.countDown();
            MvcResult firstResult = first.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            MvcResult secondResult = second.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            assertThat(firstResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(secondResult.getResponse().getStatus()).isEqualTo(200);
            JsonNode firstItems = jsonMapper.readTree(firstResult.getResponse().getContentAsString()).get("items");
            JsonNode secondItems = jsonMapper.readTree(secondResult.getResponse().getContentAsString()).get("items");
            assertThat(firstItems.size()).isEqualTo(1);
            assertThat(secondItems.size()).isEqualTo(1);

            List<TradeTask> tasks = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).stream().toList();
            assertThat(tasks).hasSize(1);
            TradeTask imported = tasks.get(0);
            Integer importedLogs = jdbcTemplate.queryForObject(
                    "select count(*) from trade_task_logs where trade_task_id = ? and event = 'IMPORTED'",
                    Integer.class, imported.getId());
            assertThat(importedLogs).isEqualTo(1);
            assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED");

            System.out.println("R10 e firstHTTP=" + firstResult.getResponse().getStatus()
                    + " secondHTTP=" + secondResult.getResponse().getStatus()
                    + " firstItems=" + firstItems.size()
                    + " secondItems=" + secondItems.size()
                    + " tasksForSubscription=" + tasks.size()
                    + " importedLogs=" + importedLogs
                    + " events=" + eventsByIdAsc(imported.getId()));
        } finally {
            releaseFirst.countDown();
            pool.shutdownNow();
        }
    }

    /** r10f 正常账户的存量导入保持运行（兼容）：不冻结即 RUNNING，新鲜信号出单。 */
    @Test
    void r10f_normalAccountImportStaysRunning() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10F");
        String accountPublicId = createAccount(ctx.token(), "R10f正常导入", "10000");
        setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");

        MvcResult list = mockMvc.perform(get("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode items = jsonMapper.readTree(list.getResponse().getContentAsString()).get("items");
        assertThat(items.size()).isEqualTo(1);
        String importedPublicId = items.get(0).get("publicId").asString();
        TradeTask imported = taskByPublicId(importedPublicId);
        List<String> events = eventsByIdAsc(imported.getId());

        assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("ACTIVE");
        assertThat(imported.getOrigin()).isEqualTo(TradeTask.ORIGIN_IMPORTED);
        assertThat(imported.isEnabled()).isTrue();
        assertThat(imported.getSuspendedReason()).isNull();
        assertThat(taskViewStatus(ctx.token(), importedPublicId)).isEqualTo("RUNNING");
        assertThat(subscriptionStatusOf(imported)).isEqualTo("ACTIVE");
        assertThat(executionModeOf(imported)).isEqualTo("AUTO");
        assertThat(events).containsExactly("IMPORTED");

        sendFreshSignalAndPoll(imported, 300);
        List<Order> orders = ordersOfTask(imported.getId());
        assertThat(orders).isNotEmpty();
        assertThat(orders.get(0).getStatus()).isEqualTo("NEW");

        System.out.println("R10 f account=" + accountByPublicId(accountPublicId).getStatus()
                + " origin=" + imported.getOrigin()
                + " enabled=" + imported.isEnabled()
                + " pause=" + imported.getSuspendedReason()
                + " view=" + taskViewStatus(ctx.token(), importedPublicId)
                + " sub=" + subscriptionStatusOf(imported)
                + " mode=" + executionModeOf(imported)
                + " events=" + events
                + " orders=" + orders.stream().map(Order::getStatus).toList());
    }

    // ------------------------------------------------------------------
    // R10-2 F-11 批量恢复候选失效

    /**
     * r10g 清单选取后关闭，候选不得重新开启（评审者时序）：恢复线程停在资金桶门之前，
     * disable 提交；放行后 resumed=0、failed 空，交易保持 OFF、无恢复日志、新鲜信号零订单。
     */
    @Test
    void r10g_disableAfterResumeSelectionKeepsTaskOff() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10G");
        String accountPublicId = createAccount(ctx.token(), "R10g恢复关闭", "10000");
        String taskPublicId = createEnabledTask(ctx, accountPublicId, symbol, "1000", "AUTO");
        freezeThenUnfreeze(ctx, accountPublicId, taskPublicId);

        CountDownLatch resumeBeforeBucketGate = new CountDownLatch(1);
        CountDownLatch releaseResume = new CountDownLatch(1);
        AtomicReference<Thread> resumeThread = new AtomicReference<>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == resumeThread.get()) {
                resumeBeforeBucketGate.countDown();
                if (!releaseResume.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R10g resume probe timeout");
                }
            }
            return call.callRealMethod();
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService pool = Executors.newSingleThreadExecutor();
        try {
            Future<MvcResult> resume = pool.submit(() -> {
                resumeThread.set(Thread.currentThread());
                return resumeByReason(ctx.token(), accountPublicId);
            });
            assertThat(resumeBeforeBucketGate.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10g 恢复线程应停在资金桶门之前").isTrue();

            MvcResult disableResult = disableRequest(ctx.token(), taskPublicId);
            assertThat(disableResult.getResponse().getStatus()).isEqualTo(200);
            TradeTask afterDisable = taskByPublicId(taskPublicId);
            assertThat(afterDisable.isEnabled()).isFalse();
            assertThat(afterDisable.getSuspendedReason()).isNull();
            assertThat(subscriptionStatusOf(afterDisable)).isEqualTo("PAUSED");
            assertThat(executionModeOf(afterDisable)).isEqualTo("MANUAL");
            List<String> eventsAfterDisable = eventsByIdAsc(afterDisable.getId());
            assertThat(eventsAfterDisable).containsExactly("CREATED", "ENABLED", "SUSPENDED", "DISABLED");

            releaseResume.countDown();
            MvcResult resumeResult = resume.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            assertThat(resumeResult.getResponse().getStatus()).isEqualTo(200);
            JsonNode body = jsonMapper.readTree(resumeResult.getResponse().getContentAsString());
            assertThat(body.get("resumed").asInt()).isZero();
            assertThat(body.get("failed").size()).isZero();

            TradeTask finalTask = taskByPublicId(taskPublicId);
            List<String> finalEvents = eventsByIdAsc(finalTask.getId());
            assertThat(finalTask.isEnabled()).isFalse();
            assertThat(finalTask.getSuspendedReason()).isNull();
            assertThat(subscriptionStatusOf(finalTask)).isEqualTo("PAUSED");
            assertThat(executionModeOf(finalTask)).isEqualTo("MANUAL");
            assertThat(finalEvents).containsExactly("CREATED", "ENABLED", "SUSPENDED", "DISABLED");
            assertThat(finalEvents.stream().filter("ENABLED"::equals).count()).isEqualTo(1);
            assertThat(finalEvents).doesNotContain("RESUMED");

            backdateEnabledLogs(finalTask.getId(), Instant.now().minusSeconds(150));
            sendFreshSignalAndPoll(finalTask, 340);
            List<Order> orders = ordersOfTask(finalTask.getId());
            assertThat(orders).isEmpty();
            assertThat(ordersOfTask(finalTask.getId()).stream().map(Order::getStatus).toList()).isEmpty();

            System.out.println("R10 g disableHTTP=" + disableResult.getResponse().getStatus()
                    + " resumeHTTP=" + resumeResult.getResponse().getStatus()
                    + " resumed=" + body.get("resumed")
                    + " failed=" + body.get("failed")
                    + " task(enabled=" + finalTask.isEnabled()
                    + ",pause=" + finalTask.getSuspendedReason()
                    + ",sub=" + subscriptionStatusOf(finalTask)
                    + ",mode=" + executionModeOf(finalTask) + ")"
                    + " events=" + finalEvents
                    + " orders=" + orders.stream().map(Order::getStatus).toList());
        } finally {
            releaseResume.countDown();
            pool.shutdownNow();
        }
    }

    /**
     * r10h 恢复先完成时随后的关闭仍生效：恢复线程取得资金桶门与行锁后暂停，主线程发 disable
     * 在资金桶门阻塞；放行后恢复 resumed=1，关闭随后 200，终态 OFF，日志顺序 … RESUMED, DISABLED。
     */
    @Test
    void r10h_resumeCommitsFirstThenDisableStillWins() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10H");
        String accountPublicId = createAccount(ctx.token(), "R10h恢复关闭", "10000");
        String taskPublicId = createEnabledTask(ctx, accountPublicId, symbol, "1000", "AUTO");
        freezeThenUnfreeze(ctx, accountPublicId, taskPublicId);

        CountDownLatch resumeHeldTaskLock = new CountDownLatch(1);
        CountDownLatch releaseResume = new CountDownLatch(1);
        CountDownLatch disableEnteredBucketGate = new CountDownLatch(1);
        AtomicReference<Thread> resumeThread = new AtomicReference<>();
        AtomicReference<Thread> disableThread = new AtomicReference<>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == resumeThread.get()) {
                call.callRealMethod();
                resumeHeldTaskLock.countDown();
                if (!releaseResume.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R10h resume probe timeout");
                }
                return null;
            }
            return call.callRealMethod();
        }).when(taskLock).lock(Mockito.any(TradeTask.class));
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == disableThread.get()) {
                disableEnteredBucketGate.countDown();
            }
            return call.callRealMethod();
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> resume = pool.submit(() -> {
                resumeThread.set(Thread.currentThread());
                return resumeByReason(ctx.token(), accountPublicId);
            });
            assertThat(resumeHeldTaskLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10h 恢复线程应已取得交易行锁并停住").isTrue();

            Future<MvcResult> disable = pool.submit(() -> {
                disableThread.set(Thread.currentThread());
                return disableRequest(ctx.token(), taskPublicId);
            });
            assertThat(disableEnteredBucketGate.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10h 关闭线程应进入资金桶门调用").isTrue();
            assertStillWaiting(disable, "R10h-disable");
            assertThat(resume.isDone()).isFalse();

            releaseResume.countDown();
            MvcResult resumeResult = resume.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            MvcResult disableResult = disable.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            JsonNode body = jsonMapper.readTree(resumeResult.getResponse().getContentAsString());
            assertThat(resumeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(body.get("resumed").asInt()).isEqualTo(1);
            assertThat(body.get("failed").size()).isZero();
            assertThat(disableResult.getResponse().getStatus()).isEqualTo(200);

            TradeTask finalTask = taskByPublicId(taskPublicId);
            List<String> events = eventsByIdAsc(finalTask.getId());
            assertThat(finalTask.isEnabled()).isFalse();
            assertThat(finalTask.getSuspendedReason()).isNull();
            assertThat(subscriptionStatusOf(finalTask)).isEqualTo("PAUSED");
            assertThat(executionModeOf(finalTask)).isEqualTo("MANUAL");
            assertThat(events).containsExactly("CREATED", "ENABLED", "SUSPENDED", "RESUMED", "DISABLED");

            System.out.println("R10 h resumeHTTP=" + resumeResult.getResponse().getStatus()
                    + " resumed=" + body.get("resumed")
                    + " disableHTTP=" + disableResult.getResponse().getStatus()
                    + " task(enabled=" + finalTask.isEnabled()
                    + ",pause=" + finalTask.getSuspendedReason()
                    + ",sub=" + subscriptionStatusOf(finalTask)
                    + ",mode=" + executionModeOf(finalTask) + ")"
                    + " events=" + events);
        } finally {
            releaseResume.countDown();
            pool.shutdownNow();
        }
    }

    /**
     * r10i 同批其余有效候选正常恢复：恢复线程停在第一次行锁之前，关闭另一个候选并提交；
     * 放行后 resumed=1、failed 空；被关闭的保持 OFF 且无恢复日志，另一个 RUNNING 且有 RESUMED。
     */
    @Test
    void r10i_otherValidCandidateInSameBatchStillResumes() throws Exception {
        UserContext ctx = newUser();
        String accountPublicId = createAccount(ctx.token(), "R10i同批恢复", "20000");
        String symbolA = seedInstrument("R10IA");
        String symbolB = seedInstrument("R10IB");
        String taskA = createEnabledTask(ctx, accountPublicId, symbolA, "1000", "AUTO");
        String taskB = createEnabledTask(ctx, accountPublicId, symbolB, "1000", "AUTO");
        freezeAccount(ctx.token(), accountPublicId);
        unfreezeAccount(ctx.token(), accountPublicId);

        TradeTask taskAEntity = taskByPublicId(taskA);
        TradeTask taskBEntity = taskByPublicId(taskB);
        CountDownLatch resumeAtFirstTaskLock = new CountDownLatch(1);
        CountDownLatch releaseResume = new CountDownLatch(1);
        AtomicReference<Thread> resumeThread = new AtomicReference<>();
        AtomicReference<Long> firstCandidateStrategyId = new AtomicReference<>();
        // F-41/F-42：恢复事务先取账户/桶门；停在取门之前，让关闭另一个候选先提交。
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == resumeThread.get()) {
                java.util.Collection<ExecutionBucketGate.BucketKey> keys = call.getArgument(0);
                Long strategyId = keys.isEmpty() ? null : keys.iterator().next().strategyId();
                if (firstCandidateStrategyId.compareAndSet(null, strategyId)) {
                    resumeAtFirstTaskLock.countDown();
                    if (!releaseResume.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                        throw new AssertionError("R10i resume probe timeout");
                    }
                }
            }
            return call.callRealMethod();
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService pool = Executors.newSingleThreadExecutor();
        try {
            Future<MvcResult> resume = pool.submit(() -> {
                resumeThread.set(Thread.currentThread());
                return resumeByReason(ctx.token(), accountPublicId);
            });
            assertThat(resumeAtFirstTaskLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10i 恢复线程应停在第一次取门之前").isTrue();
            assertThat(firstCandidateStrategyId.get()).isNotNull();
            String firstCandidate = taskBEntity.getStrategyId().equals(firstCandidateStrategyId.get())
                    ? taskB
                    : taskA;
            assertThat(firstCandidate).isIn(taskA, taskB);
            String disabledCandidate = taskA.equals(firstCandidate) ? taskB : taskA;

            MvcResult disableResult = disableRequest(ctx.token(), disabledCandidate);
            assertThat(disableResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(taskByPublicId(disabledCandidate).isEnabled()).isFalse();

            releaseResume.countDown();
            MvcResult resumeResult = resume.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            assertThat(resumeResult.getResponse().getStatus()).isEqualTo(200);
            JsonNode body = jsonMapper.readTree(resumeResult.getResponse().getContentAsString());
            assertThat(body.get("resumed").asInt()).isEqualTo(1);
            assertThat(body.get("failed").size()).isZero();

            TradeTask disabled = taskByPublicId(disabledCandidate);
            List<String> disabledEvents = eventsByIdAsc(disabled.getId());
            assertThat(disabled.isEnabled()).isFalse();
            assertThat(disabled.getSuspendedReason()).isNull();
            assertThat(subscriptionStatusOf(disabled)).isEqualTo("PAUSED");
            assertThat(executionModeOf(disabled)).isEqualTo("MANUAL");
            assertThat(disabledEvents).doesNotContain("RESUMED");
            assertThat(disabledEvents.get(disabledEvents.size() - 1)).isEqualTo("DISABLED");

            TradeTask resumedTask = taskByPublicId(firstCandidate);
            List<String> resumedEvents = eventsByIdAsc(resumedTask.getId());
            assertThat(resumedTask.isEnabled()).isTrue();
            assertThat(resumedTask.getSuspendedReason()).isNull();
            assertThat(taskViewStatus(ctx.token(), firstCandidate)).isEqualTo("RUNNING");
            assertThat(resumedEvents).contains("RESUMED");

            System.out.println("R10 i firstCandidate=" + firstCandidate.substring(0, 8)
                    + " disabledCandidate=" + disabledCandidate.substring(0, 8)
                    + " resumeHTTP=" + resumeResult.getResponse().getStatus()
                    + " resumed=" + body.get("resumed")
                    + " failed=" + body.get("failed")
                    + " disabled(enabled=" + disabled.isEnabled()
                    + ",events=" + disabledEvents + ")"
                    + " resumed(enabled=" + resumedTask.isEnabled()
                    + ",events=" + resumedEvents + ")");
        } finally {
            releaseResume.countDown();
            pool.shutdownNow();
        }
    }

    /** r10j 重复恢复幂等：第一次 resumed=1，第二次 resumed=0、failed 空，RESUMED 日志只有 1 条。 */
    @Test
    void r10j_repeatedResumeIsIdempotent() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10J");
        String accountPublicId = createAccount(ctx.token(), "R10j重复恢复", "10000");
        String taskPublicId = createEnabledTask(ctx, accountPublicId, symbol, "1000", "AUTO");
        freezeThenUnfreeze(ctx, accountPublicId, taskPublicId);

        MvcResult first = resumeByReason(ctx.token(), accountPublicId);
        MvcResult second = resumeByReason(ctx.token(), accountPublicId);
        assertThat(first.getResponse().getStatus()).isEqualTo(200);
        assertThat(second.getResponse().getStatus()).isEqualTo(200);
        JsonNode firstBody = jsonMapper.readTree(first.getResponse().getContentAsString());
        JsonNode secondBody = jsonMapper.readTree(second.getResponse().getContentAsString());
        assertThat(firstBody.get("resumed").asInt()).isEqualTo(1);
        assertThat(firstBody.get("failed").size()).isZero();
        assertThat(secondBody.get("resumed").asInt()).isZero();
        assertThat(secondBody.get("failed").size()).isZero();

        TradeTask task = taskByPublicId(taskPublicId);
        List<String> events = eventsByIdAsc(task.getId());
        assertThat(task.isEnabled()).isTrue();
        assertThat(task.getSuspendedReason()).isNull();
        assertThat(taskViewStatus(ctx.token(), taskPublicId)).isEqualTo("RUNNING");
        assertThat(events.stream().filter("RESUMED"::equals).count()).isEqualTo(1);

        System.out.println("R10 j firstResumed=" + firstBody.get("resumed")
                + " secondResumed=" + secondBody.get("resumed")
                + " secondFailed=" + secondBody.get("failed")
                + " events=" + events
                + " resumedLogs=" + events.stream().filter("RESUMED"::equals).count());
    }

    /** r10k 用户主动开启不受影响：暂停中的交易单笔 enable 返回 200、RUNNING、RESUMED；关闭后再 enable 记 ENABLED。 */
    @Test
    void r10k_userInitiatedEnableIsNotAffected() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10K");
        String accountPublicId = createAccount(ctx.token(), "R10k主动开启", "10000");
        String taskPublicId = createEnabledTask(ctx, accountPublicId, symbol, "1000", "AUTO");
        freezeThenUnfreeze(ctx, accountPublicId, taskPublicId);

        MvcResult resumeEnable = enableRequest(ctx.token(), taskPublicId);
        assertThat(resumeEnable.getResponse().getStatus()).isEqualTo(200);
        assertThat(jsonMapper.readTree(resumeEnable.getResponse().getContentAsString())
                .get("ok").asBoolean()).isTrue();
        TradeTask afterResume = taskByPublicId(taskPublicId);
        assertThat(taskViewStatus(ctx.token(), taskPublicId)).isEqualTo("RUNNING");
        assertThat(afterResume.getSuspendedReason()).isNull();
        List<String> afterResumeEvents = eventsByIdAsc(afterResume.getId());
        assertThat(afterResumeEvents).containsExactly("CREATED", "ENABLED", "SUSPENDED", "RESUMED");

        disableTaskDefault(ctx.token(), taskPublicId);
        assertThat(taskByPublicId(taskPublicId).isEnabled()).isFalse();
        MvcResult freshEnable = enableRequest(ctx.token(), taskPublicId);
        assertThat(freshEnable.getResponse().getStatus()).isEqualTo(200);
        assertThat(jsonMapper.readTree(freshEnable.getResponse().getContentAsString())
                .get("ok").asBoolean()).isTrue();
        TradeTask finalTask = taskByPublicId(taskPublicId);
        List<String> finalEvents = eventsByIdAsc(finalTask.getId());
        assertThat(taskViewStatus(ctx.token(), taskPublicId)).isEqualTo("RUNNING");
        assertThat(finalEvents).containsExactly(
                "CREATED", "ENABLED", "SUSPENDED", "RESUMED", "DISABLED", "ENABLED");

        System.out.println("R10 k resumeEnableHTTP=" + resumeEnable.getResponse().getStatus()
                + " afterResumeEvents=" + afterResumeEvents
                + " freshEnableHTTP=" + freshEnable.getResponse().getStatus()
                + " finalEvents=" + finalEvents);
    }

    /** r10l 账户仍冻结时恢复被拒：resumed=0，failed 含该交易的 ACCOUNT_FROZEN；无新的 ENABLED / RESUMED。 */
    @Test
    void r10l_resumeWhileAccountStillFrozenIsRejected() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10L");
        String accountPublicId = createAccount(ctx.token(), "R10l冻结拒绝", "10000");
        String taskPublicId = createEnabledTask(ctx, accountPublicId, symbol, "1000", "AUTO");
        freezeAccount(ctx.token(), accountPublicId);

        MvcResult resumeResult = resumeByReason(ctx.token(), accountPublicId);
        assertThat(resumeResult.getResponse().getStatus()).isEqualTo(200);
        JsonNode body = jsonMapper.readTree(resumeResult.getResponse().getContentAsString());
        assertThat(body.get("resumed").asInt()).isZero();
        JsonNode failed = body.get("failed");
        assertThat(failed.size()).isEqualTo(1);
        assertThat(failed.get(0).get("publicId").asString()).isEqualTo(taskPublicId);
        List<String> failureCodes = new ArrayList<>();
        for (JsonNode failure : failed.get(0).get("failures")) {
            failureCodes.add(failure.get("code").asString());
        }
        assertThat(failureCodes).contains("ACCOUNT_FROZEN");

        TradeTask task = taskByPublicId(taskPublicId);
        List<String> events = eventsByIdAsc(task.getId());
        assertThat(task.isEnabled()).isTrue();
        assertThat(task.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
        assertThat(events).containsExactly("CREATED", "ENABLED", "SUSPENDED");

        System.out.println("R10 l resumeHTTP=" + resumeResult.getResponse().getStatus()
                + " resumed=" + body.get("resumed")
                + " failedCodes=" + failureCodes
                + " events=" + events
                + " pause=" + task.getSuspendedReason());
    }

    /** r10m 选取后候选被删除则跳过：恢复线程停在资金桶门之前，disable + delete 204，放行后 resumed=0、failed 空、无异常。 */
    @Test
    void r10m_deletedCandidateAfterSelectionIsSkipped() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10M");
        String accountPublicId = createAccount(ctx.token(), "R10m删除候选", "10000");
        String taskPublicId = createEnabledTask(ctx, accountPublicId, symbol, "1000", "AUTO");
        freezeThenUnfreeze(ctx, accountPublicId, taskPublicId);

        CountDownLatch resumeBeforeBucketGate = new CountDownLatch(1);
        CountDownLatch releaseResume = new CountDownLatch(1);
        AtomicReference<Thread> resumeThread = new AtomicReference<>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == resumeThread.get()) {
                resumeBeforeBucketGate.countDown();
                if (!releaseResume.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R10m resume probe timeout");
                }
            }
            return call.callRealMethod();
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService pool = Executors.newSingleThreadExecutor();
        try {
            Future<MvcResult> resume = pool.submit(() -> {
                resumeThread.set(Thread.currentThread());
                return resumeByReason(ctx.token(), accountPublicId);
            });
            assertThat(resumeBeforeBucketGate.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10m 恢复线程应停在资金桶门之前").isTrue();

            disableTaskDefault(ctx.token(), taskPublicId);
            mockMvc.perform(delete("/api/v1/trade-tasks/" + taskPublicId)
                            .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                    .andExpect(status().isNoContent());
            assertThat(tradeTaskRepository.findByPublicId(UUID.fromString(taskPublicId))).isEmpty();

            releaseResume.countDown();
            MvcResult resumeResult = resume.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            assertThat(resumeResult.getResponse().getStatus()).isEqualTo(200);
            JsonNode body = jsonMapper.readTree(resumeResult.getResponse().getContentAsString());
            assertThat(resumeResult.getResolvedException()).isNull();
            assertThat(body.get("resumed").asInt()).isZero();
            assertThat(body.get("failed").size()).isZero();

            System.out.println("R10 m resumeHTTP=" + resumeResult.getResponse().getStatus()
                    + " resumed=" + body.get("resumed")
                    + " failed=" + body.get("failed")
                    + " exception=" + resumeResult.getResolvedException()
                    + " taskExists=" + tradeTaskRepository.findByPublicId(UUID.fromString(taskPublicId)).isPresent());
        } finally {
            releaseResume.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // R10-3 F-12 冻结时并发删除

    /**
     * r10n 冻结跳过选取后被删除的交易（评审者时序，无剩余交易）：冻结停在第一次行锁之前，
     * 关闭 200、删除 204；放行后冻结 200 无异常，新事务读回账户 FROZEN，审计不含「暂停交易」。
     */
    @Test
    void r10n_freezeSkipsDeletedTaskAndCommits() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10N");
        String accountPublicId = createAccount(ctx.token(), "R10n冻结删除", "10000");
        String taskPublicId = createEnabledTask(ctx, accountPublicId, symbol, "1000", "AUTO");

        CountDownLatch freezeAtFirstTaskLock = new CountDownLatch(1);
        CountDownLatch releaseFreeze = new CountDownLatch(1);
        AtomicReference<Thread> freezingThread = new AtomicReference<>();
        // F-42：冻结先取账户门；停在取门之前，让关闭/删除该任务的并发请求先提交。
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezingThread.get()) {
                freezeAtFirstTaskLock.countDown();
                if (!releaseFreeze.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R10n freeze probe timeout");
                }
            }
            return call.callRealMethod();
        }).when(bucketGate).lockAccount(Mockito.anyLong());

        ExecutorService pool = Executors.newSingleThreadExecutor();
        try {
            Future<MvcResult> freeze = pool.submit(() -> {
                freezingThread.set(Thread.currentThread());
                return freezeRequest(ctx.token(), accountPublicId);
            });
            assertThat(freezeAtFirstTaskLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10n 冻结线程应在取账户门之前停住").isTrue();

            disableTaskDefault(ctx.token(), taskPublicId);
            mockMvc.perform(delete("/api/v1/trade-tasks/" + taskPublicId)
                            .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                    .andExpect(status().isNoContent());
            assertThat(tradeTaskRepository.findByPublicId(UUID.fromString(taskPublicId))).isEmpty();

            releaseFreeze.countDown();
            MvcResult freezeResult = freeze.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            String newTxAccountStatus = jdbcTemplate.queryForObject(
                    "select status from accounts where public_id = ?",
                    String.class, UUID.fromString(accountPublicId));
            String auditDetail = latestFreezeAuditDetail(ctx, accountPublicId);

            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(freezeResult.getResolvedException()).isNull();
            assertThat(newTxAccountStatus).isEqualTo("FROZEN");
            assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
            assertThat(auditDetail).contains("冻结账户").doesNotContain("暂停交易");

            System.out.println("R10 n freezeHTTP=" + freezeResult.getResponse().getStatus()
                    + " exception=" + freezeResult.getResolvedException()
                    + " account=" + newTxAccountStatus
                    + " auditHasSuspend=" + auditDetail.contains("暂停交易")
                    + " taskExists=" + tradeTaskRepository.findByPublicId(UUID.fromString(taskPublicId)).isPresent());
        } finally {
            releaseFreeze.countDown();
            pool.shutdownNow();
        }
    }

    /**
     * r10r 跳过已删除的交易并正确暂停其余交易：账户下 A（将被删除，id 较小）和 B（开启中且有一笔
     * NEW 挂单）；冻结停在第一次行锁，关闭并删除 A 后放行，冻结 200，B 暂停且挂单撤销，审计暂停 1 个。
     */
    @Test
    void r10r_freezeSkipsDeletedAndSuspendsRemainingTask() throws Exception {
        UserContext ctx = newUser();
        String accountPublicId = createAccount(ctx.token(), "R10r冻结删一留一", "20000");
        String symbolA = seedInstrument("R10RA");
        String symbolB = seedInstrument("R10RB");
        String taskA = createEnabledTask(ctx, accountPublicId, symbolA, "1000", "AUTO");
        String taskB = createEnabledTask(ctx, accountPublicId, symbolB, "1000", "AUTO");
        TradeTask taskBEntity = taskByPublicId(taskB);
        String orderBPublicId = placePaperOrder(ctx.token(), accountPublicId, symbolB);
        assertThat(orderRepository.findByPublicId(UUID.fromString(orderBPublicId)).orElseThrow().getStatus())
                .isEqualTo("NEW");
        assertThat(taskByPublicId(taskA).getId()).isLessThan(taskBEntity.getId());

        CountDownLatch freezeAtFirstTaskLock = new CountDownLatch(1);
        CountDownLatch releaseFreeze = new CountDownLatch(1);
        AtomicReference<Thread> freezingThread = new AtomicReference<>();
        // F-42：冻结先取账户门；停在取门之前，让关闭/删除 A 的并发请求先提交。
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezingThread.get()) {
                freezeAtFirstTaskLock.countDown();
                if (!releaseFreeze.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R10r freeze probe timeout");
                }
            }
            return call.callRealMethod();
        }).when(bucketGate).lockAccount(Mockito.anyLong());

        ExecutorService pool = Executors.newSingleThreadExecutor();
        try {
            Future<MvcResult> freeze = pool.submit(() -> {
                freezingThread.set(Thread.currentThread());
                return freezeRequest(ctx.token(), accountPublicId);
            });
            assertThat(freezeAtFirstTaskLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10r 冻结线程应在取账户门之前停住").isTrue();

            disableTaskDefault(ctx.token(), taskA);
            mockMvc.perform(delete("/api/v1/trade-tasks/" + taskA)
                            .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                    .andExpect(status().isNoContent());
            assertThat(tradeTaskRepository.findByPublicId(UUID.fromString(taskA))).isEmpty();

            releaseFreeze.countDown();
            MvcResult freezeResult = freeze.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            JsonNode freezeBody = jsonMapper.readTree(freezeResult.getResponse().getContentAsString());
            String newTxAccountStatus = jdbcTemplate.queryForObject(
                    "select status from accounts where public_id = ?",
                    String.class, UUID.fromString(accountPublicId));
            String auditDetail = latestFreezeAuditDetail(ctx, accountPublicId);
            TradeTask frozenB = taskByPublicId(taskB);
            List<String> eventsB = eventsByIdAsc(frozenB.getId());
            Order orderB = orderRepository.findByPublicId(UUID.fromString(orderBPublicId)).orElseThrow();

            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(freezeResult.getResolvedException()).isNull();
            assertThat(newTxAccountStatus).isEqualTo("FROZEN");
            assertThat(frozenB.isEnabled()).isTrue();
            assertThat(frozenB.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
            assertThat(eventsB).contains("SUSPENDED");
            assertThat(orderB.getStatus()).isEqualTo("CANCELLED");
            assertThat(auditDetail).contains("暂停交易 1 个");
            assertThat(tradeTaskRepository.findByPublicId(UUID.fromString(taskA))).isEmpty();

            System.out.println("R10 r freezeHTTP=" + freezeResult.getResponse().getStatus()
                    + " account=" + newTxAccountStatus
                    + " cancelledOrders=" + freezeBody.get("cancelledOrders")
                    + " B(enabled=" + frozenB.isEnabled()
                    + ",pause=" + frozenB.getSuspendedReason() + ")"
                    + " bEvents=" + eventsB
                    + " orderB=" + orderB.getStatus()
                    + " auditSuspend1=" + auditDetail.contains("暂停交易 1 个")
                    + " AExists=" + tradeTaskRepository.findByPublicId(UUID.fromString(taskA)).isPresent());
        } finally {
            releaseFreeze.countDown();
            pool.shutdownNow();
        }
    }

    /**
     * r10p 反向顺序：删除先持有行锁、冻结等待。冻结线程已选取交易并停在行锁调用前；主线程关闭交易，
     * 删除线程在 {@code delete} 里取得行锁后暂停；放行冻结使其进入对该交易的行锁调用并阻塞（删除仍持有
     * 行锁，至少 1 秒未返回）；放行删除 204 后，冻结跳过已删除行并 200 提交，账户 FROZEN、无异常。
     */
    @Test
    void r10p_deleteHoldsRowLockThenWaitingFreezeSkipsAndCommits() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R10P");
        String accountPublicId = createAccount(ctx.token(), "R10p删先冻后", "10000");
        String taskPublicId = createEnabledTask(ctx, accountPublicId, symbol, "1000", "AUTO");

        CountDownLatch freezeSelectedAtTaskLock = new CountDownLatch(1);
        CountDownLatch releaseFreezeToLock = new CountDownLatch(1);
        CountDownLatch freezeEnteredRealLock = new CountDownLatch(1);
        CountDownLatch deleteHeldRowLock = new CountDownLatch(1);
        CountDownLatch releaseDelete = new CountDownLatch(1);
        AtomicReference<Thread> freezingThread = new AtomicReference<>();
        AtomicReference<Thread> deletingThread = new AtomicReference<>();
        // F-42：冻结停在取账户门之前；删除线程取门并取得交易行锁后停住；冻结随后停在账户门上。
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezingThread.get()) {
                freezeSelectedAtTaskLock.countDown();
                if (!releaseFreezeToLock.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R10p freeze probe timeout");
                }
                freezeEnteredRealLock.countDown();
                return call.callRealMethod();
            }
            return call.callRealMethod();
        }).when(bucketGate).lockAccount(Mockito.anyLong());
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == deletingThread.get()) {
                Object answer = call.callRealMethod();
                deleteHeldRowLock.countDown();
                if (!releaseDelete.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R10p delete probe timeout");
                }
                return answer;
            }
            return call.callRealMethod();
        }).when(taskLock).lock(Mockito.any(TradeTask.class));

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            // 冻结停在取账户门之前
            Future<MvcResult> freeze = pool.submit(() -> {
                freezingThread.set(Thread.currentThread());
                return freezeRequest(ctx.token(), accountPublicId);
            });
            assertThat(freezeSelectedAtTaskLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10p 冻结线程应停在取账户门之前").isTrue();

            // 主线程关闭交易（冻结尚未取得账户门，关闭可先提交）
            MvcResult disableResult = disableRequest(ctx.token(), taskPublicId);
            assertThat(disableResult.getResponse().getStatus()).isEqualTo(200);

            // 删除线程取门并取得交易行锁后暂停
            Future<MvcResult> deleteFuture = pool.submit(() -> {
                deletingThread.set(Thread.currentThread());
                return mockMvc.perform(delete("/api/v1/trade-tasks/" + taskPublicId)
                                .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                        .andReturn();
            });
            assertThat(deleteHeldRowLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10p 删除线程应已取得交易行锁并停住").isTrue();
            assertThat(deleteFuture.isDone()).isFalse();

            // 放行冻结线程进入真实取门调用：应阻塞在删除线程持有的账户门/事务上
            releaseFreezeToLock.countDown();
            assertThat(freezeEnteredRealLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10p 冻结线程应已进入取门调用").isTrue();
            assertStillWaiting(freeze, "R10p-freeze-gate");
            assertThat(deleteFuture.isDone()).isFalse();

            // 放行删除提交后，冻结跳过已删除行并正常提交
            releaseDelete.countDown();
            MvcResult deleteResult = deleteFuture.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            MvcResult freezeResult = freeze.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            String newTxAccountStatus = jdbcTemplate.queryForObject(
                    "select status from accounts where public_id = ?",
                    String.class, UUID.fromString(accountPublicId));
            String auditDetail = latestFreezeAuditDetail(ctx, accountPublicId);

            assertThat(deleteResult.getResponse().getStatus()).isEqualTo(204);
            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(freezeResult.getResolvedException()).isNull();
            assertThat(newTxAccountStatus).isEqualTo("FROZEN");
            assertThat(tradeTaskRepository.findByPublicId(UUID.fromString(taskPublicId))).isEmpty();
            assertThat(auditDetail).doesNotContain("暂停交易");

            System.out.println("R10 p disableHTTP=" + disableResult.getResponse().getStatus()
                    + " deleteHTTP=" + deleteResult.getResponse().getStatus()
                    + " freezeWaitedOnRowLock=true"
                    + " freezeHTTP=" + freezeResult.getResponse().getStatus()
                    + " exception=" + freezeResult.getResolvedException()
                    + " account=" + newTxAccountStatus
                    + " auditHasSuspend=" + auditDetail.contains("暂停交易"));
        } finally {
            releaseFreezeToLock.countDown();
            releaseDelete.countDown();
            pool.shutdownNow();
        }
    }

    /** r10q 不误撤其他账户挂单：账户 X 的 NEW 挂单、账户与交易在账户 Y 触发 r10n 流程后保持不变。 */
    @Test
    void r10q_freezeRemovalOnOneAccountDoesNotTouchAnotherAccount() throws Exception {
        UserContext ctx = newUser();
        String accountX = createAccount(ctx.token(), "R10q账户X", "10000");
        String symbolX = seedInstrument("R10QX");
        String taskX = createEnabledTask(ctx, accountX, symbolX, "1000", "AUTO");
        String orderXPublicId = placePaperOrder(ctx.token(), accountX, symbolX);
        assertThat(orderRepository.findByPublicId(UUID.fromString(orderXPublicId)).orElseThrow().getStatus())
                .isEqualTo("NEW");

        String accountY = createAccount(ctx.token(), "R10q账户Y", "10000");
        String symbolY = seedInstrument("R10QY");
        String taskY = createEnabledTask(ctx, accountY, symbolY, "1000", "AUTO");

        CountDownLatch freezeAtFirstTaskLock = new CountDownLatch(1);
        CountDownLatch releaseFreeze = new CountDownLatch(1);
        AtomicReference<Thread> freezingThread = new AtomicReference<>();
        // F-42：冻结先取账户门；停在取门之前，让关闭/删除 Y 交易的并发请求先提交。
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezingThread.get()) {
                freezeAtFirstTaskLock.countDown();
                if (!releaseFreeze.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R10q freeze probe timeout");
                }
            }
            return call.callRealMethod();
        }).when(bucketGate).lockAccount(Mockito.anyLong());

        ExecutorService pool = Executors.newSingleThreadExecutor();
        try {
            Future<MvcResult> freeze = pool.submit(() -> {
                freezingThread.set(Thread.currentThread());
                return freezeRequest(ctx.token(), accountY);
            });
            assertThat(freezeAtFirstTaskLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R10q 冻结线程应停在 Y 取账户门之前").isTrue();

            disableTaskDefault(ctx.token(), taskY);
            mockMvc.perform(delete("/api/v1/trade-tasks/" + taskY)
                            .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                    .andExpect(status().isNoContent());

            releaseFreeze.countDown();
            MvcResult freezeResult = freeze.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            Order orderX = orderRepository.findByPublicId(UUID.fromString(orderXPublicId)).orElseThrow();
            TradeTask taskXAfter = taskByPublicId(taskX);
            List<String> eventsX = eventsByIdAsc(taskXAfter.getId());

            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(freezeResult.getResolvedException()).isNull();
            assertThat(accountByPublicId(accountY).getStatus()).isEqualTo("FROZEN");
            assertThat(accountByPublicId(accountX).getStatus()).isEqualTo("ACTIVE");
            assertThat(orderX.getStatus()).isEqualTo("NEW");
            assertThat(taskXAfter.isEnabled()).isTrue();
            assertThat(taskXAfter.getSuspendedReason()).isNull();
            assertThat(eventsX).doesNotContain("SUSPENDED");
            assertThat(tradeTaskRepository.findByPublicId(UUID.fromString(taskY))).isEmpty();

            System.out.println("R10 q freezeHTTP=" + freezeResult.getResponse().getStatus()
                    + " Yaccount=" + accountByPublicId(accountY).getStatus()
                    + " Xaccount=" + accountByPublicId(accountX).getStatus()
                    + " Xorder=" + orderX.getStatus()
                    + " Xtask(enabled=" + taskXAfter.isEnabled()
                    + ",pause=" + taskXAfter.getSuspendedReason() + ")"
                    + " Xevents=" + eventsX
                    + " YtaskExists=" + tradeTaskRepository.findByPublicId(UUID.fromString(taskY)).isPresent());
        } finally {
            releaseFreeze.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 夹具与请求帮助方法（沿用 TradeTaskFreezeMembershipInterleaveApiTest 口径）

    private record UserContext(String email, String token, Long userId) {
    }

    private record LegacyFixture(Long strategyId, Long subscriptionId, Long allocationId) {
    }

    private UserContext newUser() throws Exception {
        String email = "r10-interleave-" + System.nanoTime() + "@tradepulse.local";
        MvcResult registered = mockMvc.perform(post("/api/v1/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"123456\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        String token = jsonField(registered, "accessToken");
        User user = userRepository.findByEmailIgnoreCase(email).orElseThrow();
        return new UserContext(email, token, user.getId());
    }

    private static String bearer(String token) {
        return "Bearer " + token;
    }

    private String seedInstrument(String prefix) {
        String instrumentId = "BINANCE:SPOT:" + prefix
                + UUID.randomUUID().toString().substring(0, 6).toUpperCase();
        Instant now = Instant.now();
        instrumentRepository.save(new Instrument(
                instrumentId, AssetClass.CRYPTO, "BINANCE", prefix + "USDT",
                "R10 导入恢复删除交错测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private String seedStrategy(Long userId, String instrumentId, String interval) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "r10-interleave-" + UUID.randomUUID(), "CRYPTO",
                instrumentId, interval, "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(Map.of("mode", "OFF"));
        return strategyRepository.save(strategy).getPublicId().toString();
    }

    private void seedCandle(String instrumentId, String interval, Instant openTime, long close) {
        BigDecimal closePrice = BigDecimal.valueOf(close);
        candleRepository.save(new Candle(
                instrumentId, "BINANCE", interval, openTime,
                closePrice, closePrice.add(BigDecimal.ONE), closePrice.subtract(BigDecimal.ONE), closePrice,
                new BigDecimal("100"), "TEST", Instant.now(), Instant.now()));
    }

    private String createAccount(String token, String name, String cash) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/accounts")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"category\":\"CRYPTO\",\"venue\":\"BINANCE\",\"name\":\"" + name
                                + "\",\"cash\":\"" + cash + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    /**
     * 存量订阅搭法（照抄评审者探针）：账户现金 10000 → 资金桶 1000 → 订阅 → PATCH PAPER 绑定账户 →
     * PUT 执行模式 AUTO（已确认风险）；标的 K 线与策略用 5m。
     */
    private LegacyFixture setUpLegacySubscription(
            UserContext ctx, String accountPublicId, String symbol, String interval) throws Exception {
        seedCandle(symbol, interval, Instant.now().minusSeconds(86400), 100);
        String strategyPublicId = seedStrategy(ctx.userId(), symbol, interval);
        MvcResult allocation = mockMvc.perform(post("/api/v1/strategy-allocations")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId
                                + "\",\"strategyPublicId\":\"" + strategyPublicId
                                + "\",\"allocatedAmount\":\"1000\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        String allocationPublicId = jsonField(allocation, "publicId");
        MvcResult sub = mockMvc.perform(post("/api/v1/strategy-subscriptions")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"strategyPublicId\":\"" + strategyPublicId
                                + "\",\"instrumentId\":\"" + symbol
                                + "\",\"interval\":\"" + interval + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        String subscriptionPublicId = jsonField(sub, "publicId");
        mockMvc.perform(patch("/api/v1/strategy-subscriptions/" + subscriptionPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountPublicId + "\"}"))
                .andExpect(status().isOk());
        mockMvc.perform(put("/api/v1/execution-modes")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId
                                + "\",\"mode\":\"AUTO\",\"acknowledgedRisk\":true}"))
                .andExpect(status().isOk());
        Strategy strategy = strategyRepository.findByPublicId(UUID.fromString(strategyPublicId)).orElseThrow();
        StrategySubscription subscription =
                subscriptionRepository.findByPublicId(UUID.fromString(subscriptionPublicId)).orElseThrow();
        StrategyAllocation allocationEntity = allocationRepository
                .findByPublicIdAndUserId(UUID.fromString(allocationPublicId), ctx.userId()).orElseThrow();
        return new LegacyFixture(strategy.getId(), subscription.getId(), allocationEntity.getId());
    }

    private String createTask(
            String token, String accountPublicId, String strategyPublicId,
            String instrumentId, String interval, String amount, String executionMode) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId
                                + "\",\"strategyPublicId\":\"" + strategyPublicId
                                + "\",\"instrumentId\":\"" + instrumentId
                                + "\",\"interval\":\"" + interval
                                + "\",\"amount\":\"" + amount
                                + "\",\"executionMode\":\"" + executionMode + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    /** 创建并开启一笔 5m 模拟交易：先用 API 建 K 线 / 策略 / 任务，再开启。 */
    private String createEnabledTask(
            UserContext ctx, String accountPublicId, String symbol, String amount, String executionMode)
            throws Exception {
        seedCandle(symbol, "5m", Instant.now().minusSeconds(86400), 100);
        String strategyPublicId = seedStrategy(ctx.userId(), symbol, "5m");
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyPublicId,
                symbol, "5m", amount, executionMode);
        enableTask(ctx.token(), taskPublicId);
        return taskPublicId;
    }

    private void enableTask(String token, String taskPublicId) throws Exception {
        MvcResult result = enableRequest(token, taskPublicId);
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        assertThat(jsonMapper.readTree(result.getResponse().getContentAsString())
                .get("ok").asBoolean()).isTrue();
    }

    private void disableTaskDefault(String token, String taskPublicId) throws Exception {
        MvcResult result = disableRequest(token, taskPublicId);
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
    }

    private void freezeAccount(String token, String accountPublicId) throws Exception {
        MvcResult result = freezeRequest(token, accountPublicId);
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        assertThat(jsonMapper.readTree(result.getResponse().getContentAsString())
                .get("status").asString()).isEqualTo("FROZEN");
    }

    private void unfreezeAccount(String token, String accountPublicId) throws Exception {
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/unfreeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andExpect(status().isOk());
    }

    /** 冻结后解冻，确认交易仍为 ACCOUNT_FROZEN（未自动恢复）。 */
    private void freezeThenUnfreeze(UserContext ctx, String accountPublicId, String taskPublicId)
            throws Exception {
        freezeAccount(ctx.token(), accountPublicId);
        unfreezeAccount(ctx.token(), accountPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        assertThat(task.isEnabled()).isTrue();
        assertThat(task.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
    }

    private String placePaperOrder(String token, String accountPublicId, String instrumentId) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId
                                + "\",\"instrumentId\":\"" + instrumentId
                                + "\",\"side\":\"BUY\",\"quantity\":\"1\",\"price\":\"100\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private MvcResult listTradeTasks(UserContext ctx) throws Exception {
        return mockMvc.perform(get("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andReturn();
    }

    private MvcResult resumeByReason(String token, String accountPublicId) throws Exception {
        return mockMvc.perform(post("/api/v1/trade-tasks/resume-by-reason")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId
                                + "\",\"reason\":\"ACCOUNT_FROZEN\"}"))
                .andReturn();
    }

    private MvcResult enableRequest(String token, String taskPublicId) throws Exception {
        return mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{}"))
                .andReturn();
    }

    private MvcResult disableRequest(String token, String taskPublicId) throws Exception {
        return mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andReturn();
    }

    private MvcResult freezeRequest(String token, String accountPublicId) throws Exception {
        return mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/freeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"reason\":\"r10冻结\",\"cancelOpenOrders\":true}"))
                .andReturn();
    }

    private String taskViewStatus(String token, String taskPublicId) throws Exception {
        MvcResult result = mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andReturn();
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        return jsonMapper.readTree(result.getResponse().getContentAsString()).get("status").asString();
    }

    private void assertStillWaiting(Future<?> future, String label) throws Exception {
        try {
            future.get(MUST_STILL_WAIT_SECONDS, TimeUnit.SECONDS);
        } catch (TimeoutException expected) {
            return;
        } catch (ExecutionException ex) {
            throw new AssertionError(label + " finished with error instead of waiting", ex.getCause());
        }
        throw new AssertionError(label + " completed while the coordination/task lock was held");
    }

    private void backdateEnabledLogs(Long taskId, Instant at) {
        jdbcTemplate.update(
                "update trade_task_logs set created_at = ? "
                        + "where trade_task_id = ? and event in ('ENABLED', 'RESUMED')",
                Timestamp.from(at), taskId);
    }

    private TradeTask taskByPublicId(String publicId) {
        return tradeTaskRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow();
    }

    private Account accountByPublicId(String publicId) {
        return accountRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow();
    }

    private List<Order> ordersOfTask(Long taskId) {
        return orderRepository.findByTradeTaskId(taskId);
    }

    private List<Fill> fillsOfTask(Long taskId) {
        List<Long> orderIds = ordersOfTask(taskId).stream().map(Order::getId).toList();
        return orderIds.isEmpty() ? List.of() : fillRepository.findByOrderIdIn(orderIds);
    }

    /** 运行日志按 id 升序（同事务内日志时间可能相同，按 id 才是确定的事件顺序）。 */
    private List<String> eventsByIdAsc(Long taskId) {
        return tradeTaskLogRepository.findByTradeTaskIdIn(List.of(taskId)).stream()
                .sorted(Comparator.comparing(TradeTaskLog::getId))
                .map(TradeTaskLog::getEvent)
                .toList();
    }

    private String subscriptionStatusOf(TradeTask task) {
        StrategySubscription subscription = subscriptionRepository.findById(task.getSubscriptionId())
                .orElseThrow(() -> new AssertionError("订阅不存在: " + task.getSubscriptionId()));
        return subscription.getStatus();
    }

    private String executionModeOf(TradeTask task) {
        return executionModeService
                .resolve(task.getAccountId(), task.getStrategyId(), task.getInstrumentId())
                .getMode();
    }

    private String latestFreezeAuditDetail(UserContext ctx, String accountPublicId) {
        List<PaperAudit> audits = paperAuditRepository
                .findByUserIdAndAccountPublicId(
                        ctx.userId(), UUID.fromString(accountPublicId),
                        PageRequest.of(0, 20, Sort.by(Sort.Direction.DESC, "id")))
                .getContent();
        return audits.stream()
                .filter(audit -> "FREEZE".equals(audit.getAction()))
                .findFirst()
                .map(PaperAudit::getDetail)
                .orElseThrow(() -> new AssertionError("未找到 FREEZE 审计"));
    }

    /** 送一条新鲜合法信号并用真实轮询器处理：信号 bar 收盘在 now − (offset − 300) 秒。 */
    private void sendFreshSignalAndPoll(TradeTask task, long barOpenOffsetSeconds) {
        freshCursorAtHead();
        Instant barOpen = Instant.now().minusSeconds(barOpenOffsetSeconds);
        seedCandle(task.getInstrumentId(), task.getBarInterval(), barOpen, 100);
        signalRepository.save(new Signal(
                task.getStrategyId(), null, task.getSubscriptionId(),
                task.getInstrumentId(), task.getBarInterval(), "BUY", BigDecimal.ONE, barOpen,
                Map.of("stop", "93", "target", "121"), "r10-import-resume-removal-test", Instant.now()));
        poller.pollOnce();
    }

    private void freshCursorAtHead() {
        long maxId = signalRepository.findFirstByOrderByIdDesc().map(Signal::getId).orElse(0L);
        ExecutionTaskCursor cursor = cursorRepository.findById(CURSOR_NAME)
                .orElseGet(() -> ExecutionTaskCursor.of(CURSOR_NAME, 0L));
        cursor.advance(maxId);
        cursorRepository.save(cursor);
    }

    private String jsonField(MvcResult result, String field) throws Exception {
        JsonNode value = jsonMapper.readTree(result.getResponse().getContentAsString()).get(field);
        if (value == null || value.isNull()) {
            throw new IllegalStateException("Field not found: " + field
                    + " in " + result.getResponse().getContentAsString());
        }
        return value.asString();
    }
}
