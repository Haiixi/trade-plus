package com.tradepulse.trade;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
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
import java.util.concurrent.atomic.AtomicBoolean;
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
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PaperAuditRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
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
 * 第 9 轮缺陷修复回归（F-10）：账户冻结与交易开启 / 恢复按账户串行（事务级咨询锁），
 * 冻结按取锁加锁后的最新状态确定暂停名单和审计暂停数。
 *
 * <p>真实 Spring MockMvc + Testcontainers，两个线程各自一个事务；用 spy 在协调锁 /
 * 交易行锁处停住冻结线程，构造开启先完成、冻结先完成、新建交易幻读、关闭先完成、
 * 冻结先完成对关闭、双账户隔离与并发重复冻结等交错。
 */
@SpringBootTest
@AutoConfigureMockMvc
class TradeTaskFreezeMembershipInterleaveApiTest {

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
    private AccountMembershipLock accountMembershipLock;

    @MockitoSpyBean
    private TradeTaskLock taskLock;

    @MockitoSpyBean
    private ExecutionBucketGate bucketGate;

    @AfterEach
    void resetSpies() {
        Mockito.reset(accountMembershipLock, taskLock, bucketGate);
    }

    // ------------------------------------------------------------------
    // R9a 开启先完成：冻结停在协调锁之前，开启 B 提交；放行后冻结联动暂停 A、B；
    // 解冻未显式恢复前零新单、零成交、现金不变；显式恢复后可正常下单。

    @Test
    void r9a_enableCommitsBeforeFreezeThenFreezeSuspendsBothAndResumeAllowsOrder() throws Exception {
        UserContext ctx = newUser();
        String accountPublicId = createAccount(ctx.token(), "R9a冻结账户", "10000");
        String first = seedInstrument("R9A1");
        String second = seedInstrument("R9A2");
        seedCandle(first, "5m", Instant.now().minusSeconds(3 * 86400), 100);
        seedCandle(second, "5m", Instant.now().minusSeconds(3 * 86400), 100);
        String runningPublicId = createTask(ctx.token(), accountPublicId,
                seedStrategy(ctx.userId(), first, "5m"), first, "5m", "1000", "AUTO");
        String offPublicId = createTask(ctx.token(), accountPublicId,
                seedStrategy(ctx.userId(), second, "5m"), second, "5m", "1000", "AUTO");
        enableTask(ctx.token(), runningPublicId);

        CountDownLatch atCoordinationLock = new CountDownLatch(1);
        CountDownLatch releaseFreeze = new CountDownLatch(1);
        AtomicReference<Thread> freezingThread = new AtomicReference<>();
        // F-42：冻结先取账户门；停在取门之前，让开启 B 先提交。
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezingThread.get()) {
                atCoordinationLock.countDown();
                if (!releaseFreeze.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R9a freeze probe timeout");
                }
            }
            call.callRealMethod();
            return null;
        }).when(bucketGate).lockAccount(Mockito.anyLong());

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> freeze = pool.submit(() -> {
                freezingThread.set(Thread.currentThread());
                return freezeRequest(ctx.token(), accountPublicId);
            });
            assertThat(atCoordinationLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R9a 冻结线程应停在取账户门之前").isTrue();
            assertThat(freeze.isDone()).as("R9a 冻结线程应停在取账户门之前").isFalse();

            Future<MvcResult> enableOff = pool.submit(() -> enableRequest(ctx.token(), offPublicId));
            MvcResult enableResult = enableOff.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            boolean enableOk = jsonMapper.readTree(enableResult.getResponse().getContentAsString())
                    .get("ok").asBoolean();
            assertThat(enableResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(enableOk).isTrue();
            assertThat(taskByPublicId(offPublicId).isEnabled()).isTrue();

            releaseFreeze.countDown();
            MvcResult freezeResult = freeze.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);

            TradeTask taskA = taskByPublicId(runningPublicId);
            TradeTask taskB = taskByPublicId(offPublicId);
            assertThat(taskA.isEnabled()).isTrue();
            assertThat(taskA.getSuspendedReason()).isEqualTo("ACCOUNT_FROZEN");
            assertThat(taskB.isEnabled()).isTrue();
            assertThat(taskB.getSuspendedReason()).isEqualTo("ACCOUNT_FROZEN");
            List<String> bEvents = eventsOfTask(taskB.getId());
            assertThat(bEvents).contains(TradeTaskLog.EVENT_SUSPENDED);
            String frozenSubA = subscriptionStatusOf(taskA);
            String frozenModeA = executionModeOf(taskA);
            String frozenSubB = subscriptionStatusOf(taskB);
            String frozenModeB = executionModeOf(taskB);
            assertThat(frozenSubA).isEqualTo("ACTIVE");
            assertThat(frozenModeA).isEqualTo("AUTO");
            assertThat(frozenSubB).isEqualTo(frozenSubA);
            assertThat(frozenModeB).isEqualTo(frozenModeA);

            unfreezeAccount(ctx.token(), accountPublicId);
            TradeTask unfrozenB = taskByPublicId(offPublicId);
            assertThat(unfrozenB.isEnabled()).isTrue();
            assertThat(unfrozenB.getSuspendedReason()).isEqualTo("ACCOUNT_FROZEN");
            String unfrozenSubB = subscriptionStatusOf(unfrozenB);
            String unfrozenModeB = executionModeOf(unfrozenB);
            assertThat(unfrozenSubB).isEqualTo(frozenSubB);
            assertThat(unfrozenModeB).isEqualTo(frozenModeB);

            // 未显式恢复：送新鲜信号并真实轮询，零新单、零成交、现金不变
            backdateEnabledLogs(taskB.getId(), Instant.now().minusSeconds(150));
            sendFreshSignalAndPoll(unfrozenB, 340);
            List<Order> ordersBeforeResume = ordersOfTask(taskB.getId());
            List<Fill> fillsBeforeResume = fillsOfTask(taskB.getId());
            Account accountBeforeResume = accountByPublicId(accountPublicId);
            assertThat(ordersBeforeResume).isEmpty();
            assertThat(fillsBeforeResume).isEmpty();
            assertThat(accountBeforeResume.getCash()).isEqualByComparingTo("10000");
            Long bAllocationId = unfrozenB.getAllocationId();
            assertThat(bAllocationId).isNotNull();
            List<com.tradepulse.paper.domain.Position> positionsBeforeResume =
                    positionRepository.findByAllocationId(bAllocationId);
            assertThat(positionsBeforeResume).isEmpty();
            assertThat(positionRepository.countOpenByAllocation(bAllocationId)).isZero();
            TradeTask beforeResumeB = taskByPublicId(offPublicId);
            String beforeResumeSubB = subscriptionStatusOf(beforeResumeB);
            String beforeResumeModeB = executionModeOf(beforeResumeB);
            assertThat(beforeResumeSubB).isEqualTo(frozenSubB);
            assertThat(beforeResumeModeB).isEqualTo(frozenModeB);

            // 显式恢复：200、状态回到运行、有 RESUMED 日志
            MvcResult resumeResult = enableRequest(ctx.token(), offPublicId);
            assertThat(resumeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(jsonMapper.readTree(resumeResult.getResponse().getContentAsString())
                    .get("ok").asBoolean()).isTrue();
            TradeTask resumedB = taskByPublicId(offPublicId);
            assertThat(resumedB.isEnabled()).isTrue();
            assertThat(resumedB.getSuspendedReason()).isNull();
            assertThat(taskViewStatus(ctx.token(), offPublicId)).isEqualTo("RUNNING");
            assertThat(eventsOfTask(resumedB.getId())).contains(TradeTaskLog.EVENT_RESUMED);
            String resumedSubB = subscriptionStatusOf(resumedB);
            String resumedModeB = executionModeOf(resumedB);
            assertThat(resumedSubB).isEqualTo("ACTIVE");
            assertThat(resumedModeB).isEqualTo("AUTO");

            // 恢复后新鲜合法信号照常建单
            backdateEnabledLogs(resumedB.getId(), Instant.now().minusSeconds(150));
            sendFreshSignalAndPoll(resumedB, 345);
            List<Order> ordersAfterResume = ordersOfTask(resumedB.getId());
            assertThat(ordersAfterResume).isNotEmpty();
            assertThat(ordersAfterResume.get(0).getStatus()).isEqualTo("NEW");
            assertThat(fillsOfTask(resumedB.getId())).isEmpty();

            System.out.println("R9a enableOk=" + enableOk
                    + " freezeHTTP=" + freezeResult.getResponse().getStatus()
                    + " A(enabled=" + taskA.isEnabled() + ",pause=" + taskA.getSuspendedReason()
                    + ",sub=" + frozenSubA + ",mode=" + frozenModeA + ")"
                    + " B(enabled=" + taskB.isEnabled() + ",pause=" + taskB.getSuspendedReason()
                    + ",sub=" + frozenSubB + ",mode=" + frozenModeB + ")"
                    + " bEvents=" + bEvents
                    + " unfrozenB(enabled=" + unfrozenB.isEnabled()
                    + ",pause=" + unfrozenB.getSuspendedReason()
                    + ",sub=" + unfrozenSubB + ",mode=" + unfrozenModeB + ")"
                    + " beforeResumeOrders=" + ordersBeforeResume.size()
                    + " beforeResumeFills=" + fillsBeforeResume.size()
                    + " beforeResumePositions=" + positionsBeforeResume.size()
                    + " beforeResumeSub=" + beforeResumeSubB
                    + " beforeResumeMode=" + beforeResumeModeB
                    + " cash=" + accountBeforeResume.getCash().stripTrailingZeros().toPlainString()
                    + " resumeHTTP=" + resumeResult.getResponse().getStatus()
                    + " resumeStatus=" + taskViewStatus(ctx.token(), offPublicId)
                    + " resumedSub=" + resumedSubB
                    + " resumedMode=" + resumedModeB
                    + " afterResumeOrders=" + ordersAfterResume.stream().map(Order::getStatus).toList());
        } finally {
            releaseFreeze.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // R9b 冻结先完成（评审者原始时序）：冻结持有协调锁并停在首次交易行锁之前，
    // 开启 B 等待；冻结提交后开启返回 422 ACCOUNT_FROZEN，B 保持关闭无日志。

    @Test
    void r9b_freezeCommitsBeforeEnableThenEnableWaitsAndGets422() throws Exception {
        UserContext ctx = newUser();
        String accountPublicId = createAccount(ctx.token(), "R9b冻结账户", "10000");
        String first = seedInstrument("R9B1");
        String second = seedInstrument("R9B2");
        seedCandle(first, "5m", Instant.now().minusSeconds(3 * 86400), 100);
        seedCandle(second, "5m", Instant.now().minusSeconds(3 * 86400), 100);
        String runningPublicId = createTask(ctx.token(), accountPublicId,
                seedStrategy(ctx.userId(), first, "5m"), first, "5m", "1000", "AUTO");
        String offPublicId = createTask(ctx.token(), accountPublicId,
                seedStrategy(ctx.userId(), second, "5m"), second, "5m", "1000", "AUTO");
        enableTask(ctx.token(), runningPublicId);

        CountDownLatch freezeAtFirstTaskLock = new CountDownLatch(1);
        CountDownLatch releaseFreeze = new CountDownLatch(1);
        CountDownLatch enableEnteredCoordinationLock = new CountDownLatch(1);
        AtomicReference<Thread> freezingThread = new AtomicReference<>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezingThread.get()) {
                freezeAtFirstTaskLock.countDown();
                if (!releaseFreeze.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R9b freeze probe timeout");
                }
            }
            return call.callRealMethod();
        }).when(taskLock).lock(Mockito.any(TradeTask.class));
        // F-42：开启等待的是冻结持有的账户门（而非协调锁）。
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() != freezingThread.get()) {
                enableEnteredCoordinationLock.countDown();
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
            assertThat(freezeAtFirstTaskLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R9b 冻结线程应在清单查询后、首次交易行锁之前停住").isTrue();

            TradeTask beforeEnableB = taskByPublicId(offPublicId);
            String beforeEnableSubB = subscriptionStatusOf(beforeEnableB);
            String beforeEnableModeB = executionModeOf(beforeEnableB);
            assertThat(beforeEnableSubB).isEqualTo("PAUSED");
            assertThat(beforeEnableModeB).isEqualTo("MANUAL");

            Future<MvcResult> enable = pool.submit(() -> enableRequest(ctx.token(), offPublicId));
            assertThat(freeze.isDone()).isFalse();
            assertStillWaiting(enable, "R9b-enable");
            assertThat(enableEnteredCoordinationLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R9b 开启线程应进入协调锁调用").isTrue();

            releaseFreeze.countDown();
            MvcResult freezeResult = freeze.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            MvcResult enableResult = enable.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            JsonNode enableBody = jsonMapper.readTree(enableResult.getResponse().getContentAsString());
            List<String> failureCodes = failureCodesOf(enableBody);

            TradeTask afterFreezeB = taskByPublicId(offPublicId);
            List<String> eventsAfterFreeze = eventsOfTask(afterFreezeB.getId());
            String afterEnableSubB = subscriptionStatusOf(afterFreezeB);
            String afterEnableModeB = executionModeOf(afterFreezeB);
            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
            assertThat(enableResult.getResponse().getStatus()).isEqualTo(422);
            assertThat(failureCodes).contains("ACCOUNT_FROZEN");
            assertThat(afterFreezeB.isEnabled()).isFalse();
            assertThat(afterFreezeB.getSuspendedReason()).isNull();
            assertThat(eventsAfterFreeze).doesNotContain(TradeTaskLog.EVENT_ENABLED);
            assertThat(afterEnableSubB).isEqualTo(beforeEnableSubB);
            assertThat(afterEnableModeB).isEqualTo(beforeEnableModeB);

            unfreezeAccount(ctx.token(), accountPublicId);
            TradeTask afterUnfreezeB = taskByPublicId(offPublicId);
            assertThat(afterUnfreezeB.isEnabled()).isFalse();
            assertThat(afterUnfreezeB.getSuspendedReason()).isNull();
            assertThat(taskViewStatus(ctx.token(), offPublicId)).isEqualTo("OFF");

            MvcResult laterEnable = enableRequest(ctx.token(), offPublicId);
            assertThat(laterEnable.getResponse().getStatus()).isEqualTo(200);
            assertThat(jsonMapper.readTree(laterEnable.getResponse().getContentAsString())
                    .get("ok").asBoolean()).isTrue();
            assertThat(taskByPublicId(offPublicId).isEnabled()).isTrue();

            System.out.println("R9b freezeHTTP=" + freezeResult.getResponse().getStatus()
                    + " enableHTTP=" + enableResult.getResponse().getStatus()
                    + " failures=" + failureCodes
                    + " beforeEnable(sub=" + beforeEnableSubB + ",mode=" + beforeEnableModeB + ")"
                    + " afterReject(sub=" + afterEnableSubB + ",mode=" + afterEnableModeB + ")"
                    + " B(enabled=" + afterFreezeB.isEnabled()
                    + ",pause=" + afterFreezeB.getSuspendedReason() + ")"
                    + " bEvents=" + eventsAfterFreeze
                    + " unfrozenB(enabled=" + afterUnfreezeB.isEnabled()
                    + ",pause=" + afterUnfreezeB.getSuspendedReason() + ")"
                    + " laterEnableHTTP=" + laterEnable.getResponse().getStatus()
                    + " enabledAfter=" + taskByPublicId(offPublicId).isEnabled());
        } finally {
            releaseFreeze.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // R9c 新建交易的幻读：冻结持有协调锁并已取清单，期间新建交易 C 再提交开启 C，
    // 开启等待协调锁；冻结提交后开启 422，C 保持关闭、无暂停原因。

    @Test
    void r9c_newTaskCreatedDuringFreezeCannotEnableAfterFreezeCommits() throws Exception {
        UserContext ctx = newUser();
        String accountPublicId = createAccount(ctx.token(), "R9c冻结账户", "10000");
        String first = seedInstrument("R9C1");
        String third = seedInstrument("R9C3");
        seedCandle(first, "5m", Instant.now().minusSeconds(3 * 86400), 100);
        seedCandle(third, "5m", Instant.now().minusSeconds(3 * 86400), 100);
        String runningPublicId = createTask(ctx.token(), accountPublicId,
                seedStrategy(ctx.userId(), first, "5m"), first, "5m", "1000", "AUTO");
        String cStrategy = seedStrategy(ctx.userId(), third, "5m");
        enableTask(ctx.token(), runningPublicId);

        CountDownLatch freezeBeforeCoordinationLock = new CountDownLatch(1);
        CountDownLatch releaseFreezeLock = new CountDownLatch(1);
        CountDownLatch freezeHoldsCoordinationLock = new CountDownLatch(1);
        CountDownLatch releaseFreezeAfterLock = new CountDownLatch(1);
        CountDownLatch enableEnteredCoordinationLock = new CountDownLatch(1);
        AtomicReference<Thread> freezingThread = new AtomicReference<>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezingThread.get()) {
                freezeBeforeCoordinationLock.countDown();
                if (!releaseFreezeLock.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R9c freeze pre-lock probe timeout");
                }
                call.callRealMethod();
                // 已持有协调锁与账户门，停住以提交开启 C 的请求（应等待账户门）
                freezeHoldsCoordinationLock.countDown();
                if (!releaseFreezeAfterLock.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R9c freeze post-lock probe timeout");
                }
                return null;
            }
            call.callRealMethod();
            return null;
        }).when(accountMembershipLock).lock(Mockito.anyLong());
        // F-42：开启 C 先等冻结持有的账户门。
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() != freezingThread.get()) {
                enableEnteredCoordinationLock.countDown();
            }
            return call.callRealMethod();
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> freeze = pool.submit(() -> {
                freezingThread.set(Thread.currentThread());
                return freezeRequest(ctx.token(), accountPublicId);
            });
            assertThat(freezeBeforeCoordinationLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R9c 冻结线程应在调用协调锁之前停住").isTrue();

            String newTaskPublicId = createTask(ctx.token(), accountPublicId,
                    cStrategy, third, "5m", "1000", "AUTO");
            assertThat(taskByPublicId(newTaskPublicId).isEnabled()).isFalse();

            // 放行冻结线程进入协调锁并等到其确实持有，再提交开启新交易 C 的请求
            releaseFreezeLock.countDown();
            assertThat(freezeHoldsCoordinationLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R9c 冻结线程应已持有协调锁").isTrue();

            Future<MvcResult> enableNew = pool.submit(() -> enableRequest(ctx.token(), newTaskPublicId));
            assertThat(freeze.isDone()).isFalse();
            assertStillWaiting(enableNew, "R9c-enable");
            assertThat(enableEnteredCoordinationLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R9c 开启新交易应进入账户门调用").isTrue();

            releaseFreezeAfterLock.countDown();
            MvcResult freezeResult = freeze.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            MvcResult enableResult = enableNew.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            JsonNode enableBody = jsonMapper.readTree(enableResult.getResponse().getContentAsString());
            List<String> failureCodes = failureCodesOf(enableBody);
            TradeTask newTask = taskByPublicId(newTaskPublicId);

            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
            assertThat(enableResult.getResponse().getStatus()).isEqualTo(422);
            assertThat(failureCodes).contains("ACCOUNT_FROZEN");
            assertThat(newTask.isEnabled()).isFalse();
            assertThat(newTask.getSuspendedReason()).isNull();
            assertThat(eventsOfTask(newTask.getId())).doesNotContain(
                    TradeTaskLog.EVENT_ENABLED, TradeTaskLog.EVENT_SUSPENDED);

            System.out.println("R9c freezeHTTP=" + freezeResult.getResponse().getStatus()
                    + " enableHTTP=" + enableResult.getResponse().getStatus()
                    + " failures=" + failureCodes
                    + " C(enabled=" + newTask.isEnabled()
                    + ",pause=" + newTask.getSuspendedReason() + ")"
                    + " cEvents=" + eventsOfTask(newTask.getId()));
        } finally {
            releaseFreezeLock.countDown();
            releaseFreezeAfterLock.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // R9d 关闭先完成（评审者原始时序）：冻结停在首次交易行锁之前，关闭 A 提交；
    // 冻结完成后 A 保持关闭、无暂停原因、无 SUSPENDED 日志、审计暂停数不含 A。

    @Test
    void r9d_disableCommitsBeforeFreezeThenFreezeLeavesClosedTaskUnsuspended() throws Exception {
        UserContext ctx = newUser();
        String accountPublicId = createAccount(ctx.token(), "R9d冻结账户", "10000");
        String first = seedInstrument("R9D1");
        seedCandle(first, "5m", Instant.now().minusSeconds(3 * 86400), 100);
        String runningPublicId = createTask(ctx.token(), accountPublicId,
                seedStrategy(ctx.userId(), first, "5m"), first, "5m", "1000", "AUTO");
        enableTask(ctx.token(), runningPublicId);

        CountDownLatch freezeAtFirstTaskLock = new CountDownLatch(1);
        CountDownLatch releaseFreeze = new CountDownLatch(1);
        AtomicReference<Thread> freezingThread = new AtomicReference<>();
        // F-42：冻结先取账户门；停在取门之前，让关闭 A 的并发请求先提交。
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezingThread.get()) {
                freezeAtFirstTaskLock.countDown();
                if (!releaseFreeze.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R9d freeze probe timeout");
                }
            }
            return call.callRealMethod();
        }).when(bucketGate).lockAccount(Mockito.anyLong());

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> freeze = pool.submit(() -> {
                freezingThread.set(Thread.currentThread());
                return freezeRequest(ctx.token(), accountPublicId);
            });
            assertThat(freezeAtFirstTaskLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R9d 冻结线程应停在取账户门之前").isTrue();

            Future<MvcResult> disable = pool.submit(() -> disableRequest(ctx.token(), runningPublicId));
            MvcResult disableResult = disable.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            TradeTask afterDisable = taskByPublicId(runningPublicId);
            assertThat(disableResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(afterDisable.isEnabled()).isFalse();
            String disabledSubA = subscriptionStatusOf(afterDisable);
            String disabledModeA = executionModeOf(afterDisable);
            assertThat(disabledSubA).isEqualTo("PAUSED");
            assertThat(disabledModeA).isEqualTo("MANUAL");

            releaseFreeze.countDown();
            MvcResult freezeResult = freeze.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            TradeTask frozenTask = taskByPublicId(runningPublicId);
            List<String> events = eventsOfTask(frozenTask.getId());
            String auditDetail = latestFreezeAuditDetail(ctx, accountPublicId);
            String frozenSubA = subscriptionStatusOf(frozenTask);
            String frozenModeA = executionModeOf(frozenTask);

            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(frozenTask.isEnabled()).isFalse();
            assertThat(frozenTask.getSuspendedReason()).isNull();
            assertThat(events).doesNotContain(TradeTaskLog.EVENT_SUSPENDED);
            assertThat(events).contains(TradeTaskLog.EVENT_DISABLED);
            assertThat(auditDetail).doesNotContain("暂停交易");
            assertThat(frozenSubA).isEqualTo(disabledSubA);
            assertThat(frozenModeA).isEqualTo(disabledModeA);
            assertThat(frozenSubA).isEqualTo("PAUSED");
            assertThat(frozenModeA).isEqualTo("MANUAL");

            unfreezeAccount(ctx.token(), accountPublicId);
            TradeTask afterUnfreeze = taskByPublicId(runningPublicId);
            assertThat(afterUnfreeze.isEnabled()).isFalse();
            assertThat(afterUnfreeze.getSuspendedReason()).isNull();

            System.out.println("R9d disableHTTP=" + disableResult.getResponse().getStatus()
                    + " freezeHTTP=" + freezeResult.getResponse().getStatus()
                    + " A(enabled=" + frozenTask.isEnabled()
                    + ",pause=" + frozenTask.getSuspendedReason()
                    + ",sub=" + frozenSubA + ",mode=" + frozenModeA + ")"
                    + " disabledSub=" + disabledSubA
                    + " disabledMode=" + disabledModeA
                    + " events=" + events
                    + " auditHasSuspendCount=" + auditDetail.contains("暂停交易")
                    + " unfrozenA(enabled=" + afterUnfreeze.isEnabled()
                    + ",pause=" + afterUnfreeze.getSuspendedReason() + ")");
        } finally {
            releaseFreeze.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // R9e 冻结先完成对关闭：冻结在拿到交易行锁之后、撤单之前停住；关闭等待；
    // 放行后冻结提交，关闭随后成功，A 最终关闭、原因空、有 DISABLED 日志。

    @Test
    void r9e_freezeCommitsWhileDisableWaitsThenDisableClearsSuspension() throws Exception {
        UserContext ctx = newUser();
        String accountPublicId = createAccount(ctx.token(), "R9e冻结账户", "10000");
        String first = seedInstrument("R9E1");
        seedCandle(first, "5m", Instant.now().minusSeconds(3 * 86400), 100);
        String runningPublicId = createTask(ctx.token(), accountPublicId,
                seedStrategy(ctx.userId(), first, "5m"), first, "5m", "1000", "AUTO");
        enableTask(ctx.token(), runningPublicId);

        CountDownLatch freezeHeldTaskRow = new CountDownLatch(1);
        CountDownLatch releaseFreeze = new CountDownLatch(1);
        CountDownLatch disableEnteredTaskLock = new CountDownLatch(1);
        AtomicReference<Thread> freezingThread = new AtomicReference<>();
        AtomicBoolean freezePaused = new AtomicBoolean(false);
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezingThread.get()) {
                Object answer = call.callRealMethod();
                if (freezePaused.compareAndSet(false, true)) {
                    freezeHeldTaskRow.countDown();
                    if (!releaseFreeze.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                        throw new AssertionError("R9e freeze probe timeout");
                    }
                }
                return answer;
            }
            return call.callRealMethod();
        }).when(taskLock).lock(Mockito.any(TradeTask.class));
        // F-42：关闭等待的是冻结持有的账户门（冻结已持有交易行锁）。
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() != freezingThread.get()) {
                disableEnteredTaskLock.countDown();
            }
            return call.callRealMethod();
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> freeze = pool.submit(() -> {
                freezingThread.set(Thread.currentThread());
                return freezeRequest(ctx.token(), accountPublicId);
            });
            assertThat(freezeHeldTaskRow.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R9e 冻结线程应已持有交易行锁").isTrue();

            Future<MvcResult> disable = pool.submit(() -> disableRequest(ctx.token(), runningPublicId));
            assertThat(disableEnteredTaskLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R9e 关闭线程应进入账户门调用").isTrue();
            assertThat(freeze.isDone()).isFalse();
            assertStillWaiting(disable, "R9e-disable");

            releaseFreeze.countDown();
            MvcResult freezeResult = freeze.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            MvcResult disableResult = disable.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            TradeTask finalTask = taskByPublicId(runningPublicId);
            List<String> events = eventsOfTask(finalTask.getId());
            String finalSub = subscriptionStatusOf(finalTask);
            String finalMode = executionModeOf(finalTask);

            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(disableResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(finalTask.isEnabled()).isFalse();
            assertThat(finalTask.getSuspendedReason()).isNull();
            assertThat(events).contains(TradeTaskLog.EVENT_DISABLED);
            assertThat(finalSub).isEqualTo("PAUSED");
            assertThat(finalMode).isEqualTo("MANUAL");

            System.out.println("R9e freezeHTTP=" + freezeResult.getResponse().getStatus()
                    + " disableHTTP=" + disableResult.getResponse().getStatus()
                    + " A(enabled=" + finalTask.isEnabled()
                    + ",pause=" + finalTask.getSuspendedReason()
                    + ",sub=" + finalSub + ",mode=" + finalMode + ")"
                    + " events=" + events);
        } finally {
            releaseFreeze.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // R9f 两个账户互不影响：同一用户另一账户 X 有 NEW 模拟挂单和开启中的交易；
    // 冻结账户 1 后 X 的挂单仍 NEW、交易未被改动。

    @Test
    void r9f_freezingOneAccountDoesNotTouchAnotherAccount() throws Exception {
        UserContext ctx = newUser();
        String accountOne = createAccount(ctx.token(), "R9f冻结账户1", "10000");
        String instrumentOne = seedInstrument("R9F1");
        seedCandle(instrumentOne, "5m", Instant.now().minusSeconds(3 * 86400), 100);
        String taskOne = createTask(ctx.token(), accountOne,
                seedStrategy(ctx.userId(), instrumentOne, "5m"), instrumentOne, "5m", "1000", "AUTO");
        enableTask(ctx.token(), taskOne);

        String accountX = createAccount(ctx.token(), "R9f账户X", "10000");
        String instrumentX = seedInstrument("R9FX");
        seedCandle(instrumentX, "5m", Instant.now().minusSeconds(3 * 86400), 100);
        String taskX = createTask(ctx.token(), accountX,
                seedStrategy(ctx.userId(), instrumentX, "5m"), instrumentX, "5m", "1000", "AUTO");
        enableTask(ctx.token(), taskX);
        String orderX = placePaperOrder(ctx.token(), accountX, instrumentX);
        assertThat(orderRepository.findByPublicId(UUID.fromString(orderX)).orElseThrow().getStatus())
                .isEqualTo("NEW");

        freezeAccount(ctx.token(), accountOne);

        Order orderAfter = orderRepository.findByPublicId(UUID.fromString(orderX)).orElseThrow();
        TradeTask taskXAfter = taskByPublicId(taskX);
        TradeTask taskOneAfter = taskByPublicId(taskOne);
        List<String> xEvents = eventsOfTask(taskXAfter.getId());
        assertThat(orderAfter.getStatus()).isEqualTo("NEW");
        assertThat(accountByPublicId(accountX).getStatus()).isEqualTo("ACTIVE");
        assertThat(taskXAfter.isEnabled()).isTrue();
        assertThat(taskXAfter.getSuspendedReason()).isNull();
        assertThat(xEvents).doesNotContain(TradeTaskLog.EVENT_SUSPENDED);
        assertThat(taskOneAfter.getSuspendedReason()).isEqualTo("ACCOUNT_FROZEN");

        System.out.println("R9f account1=" + accountByPublicId(accountOne).getStatus()
                + " Xaccount=" + accountByPublicId(accountX).getStatus()
                + " Xorder=" + orderAfter.getStatus()
                + " Xtask(enabled=" + taskXAfter.isEnabled()
                + ",pause=" + taskXAfter.getSuspendedReason() + ")"
                + " Xevents=" + xEvents
                + " account1TaskPause=" + taskOneAfter.getSuspendedReason());
    }

    // ------------------------------------------------------------------
    // R9g 并发重复冻结：两个冻结请求同时发出，一个 200；另一个等待其提交后返回 409。

    @Test
    void r9g_concurrentDuplicateFreezeReturnsConflictAfterFirstCommit() throws Exception {
        UserContext ctx = newUser();
        String accountPublicId = createAccount(ctx.token(), "R9g冻结账户", "10000");

        CountDownLatch firstLocked = new CountDownLatch(1);
        CountDownLatch releaseFirst = new CountDownLatch(1);
        CountDownLatch secondEnteredLock = new CountDownLatch(1);
        AtomicReference<Thread> firstFreezeThread = new AtomicReference<>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == firstFreezeThread.get()) {
                call.callRealMethod();
                firstLocked.countDown();
                if (!releaseFirst.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R9g first freeze probe timeout");
                }
                return null;
            }
            call.callRealMethod();
            return null;
        }).when(accountMembershipLock).lock(Mockito.anyLong());
        // F-42：第二个冻结等待第一个冻结持有的账户门。
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() != firstFreezeThread.get()) {
                secondEnteredLock.countDown();
            }
            return call.callRealMethod();
        }).when(bucketGate).lockAccount(Mockito.anyLong());

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> first = pool.submit(() -> {
                firstFreezeThread.set(Thread.currentThread());
                return freezeRequest(ctx.token(), accountPublicId);
            });
            assertThat(firstLocked.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R9g 第一个冻结线程应取得协调锁并停住").isTrue();
            assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("ACTIVE");

            Future<MvcResult> second = pool.submit(() -> freezeRequest(ctx.token(), accountPublicId));
            assertStillWaiting(second, "R9g-second-freeze");
            assertThat(secondEnteredLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R9g 第二个冻结线程应进入账户门调用").isTrue();

            releaseFirst.countDown();
            MvcResult firstResult = first.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            MvcResult secondResult = second.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            JsonNode secondBody = jsonMapper.readTree(secondResult.getResponse().getContentAsString());
            String secondMessageZh = secondBody.hasNonNull("messageZh")
                    ? secondBody.get("messageZh").asString()
                    : null;

            assertThat(firstResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
            assertThat(secondResult.getResponse().getStatus()).isEqualTo(409);
            assertThat(secondMessageZh).contains("账户已处于冻结状态");

            System.out.println("R9g firstHTTP=" + firstResult.getResponse().getStatus()
                    + " secondHTTP=" + secondResult.getResponse().getStatus()
                    + " secondMessageZh=" + secondMessageZh
                    + " account=" + accountByPublicId(accountPublicId).getStatus());
        } finally {
            releaseFirst.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 夹具与请求帮助方法（沿用 TradeTaskOpeningInterleaveApiTest 口径）

    private record UserContext(String email, String token, Long userId) {
    }

    private UserContext newUser() throws Exception {
        String email = "r9-interleave-" + System.nanoTime() + "@tradepulse.local";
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
                "R9 冻结交错测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private String seedStrategy(Long userId, String instrumentId, String interval) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "r9-interleave-" + UUID.randomUUID(), "CRYPTO",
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
                        .content("{\"reason\":\"r9冻结\",\"cancelOpenOrders\":true}"))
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

    private static List<String> failureCodesOf(JsonNode enableBody) {
        JsonNode failures = enableBody.get("failures");
        if (failures == null || !failures.isArray()) {
            return List.of();
        }
        java.util.ArrayList<String> codes = new java.util.ArrayList<>();
        for (JsonNode failure : failures) {
            if (failure.hasNonNull("code")) {
                codes.add(failure.get("code").asString());
            }
        }
        return codes;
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

    private List<String> eventsOfTask(Long taskId) {
        return tradeTaskLogRepository.findByTradeTaskIdOrderByCreatedAtDesc(taskId).stream()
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
                Map.of("stop", "93", "target", "121"), "r9-freeze-membership-test", Instant.now()));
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
