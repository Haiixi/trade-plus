package com.tradepulse.trade;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicReference;

import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.service.SignalPlanPoller;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 第 8 轮缺陷修复回归（F-07）：计划开仓与交易关闭 / 开启 / 账户冻结在 {@code trade_tasks}
 * 行锁上串行化，真实 Spring MockMvc + Testcontainers，两线程构造先后交错。
 *
 * <p>通过 spy {@link com.tradepulse.position.service.TradePlanOpeningGuard} 在守卫前 / 后暂停
 * 执行线程，分别验证「关闭 / 冻结先提交 → 执行 409 不建单」与「执行先建单 → 等待的关闭 / 冻结
 * 随后撤销该订单」；另验证关闭与开启 / 编辑同时等待执行时不死锁、不互相等待。
 */
@SpringBootTest
@AutoConfigureMockMvc
class TradeTaskOpeningInterleaveApiTest {

    private static final String CURSOR_NAME = "signals_plan.last_id";
    private static final long SIGNAL_BAR_OPEN_OFFSET_SECONDS = 340;
    private static final long PROBE_TIMEOUT_SECONDS = 30;
    private static final long AWAIT_SECONDS = 15;
    /**
     * F-41/F-42：执行事务在守卫前已持有账户/桶门；等待的关闭/冻结/编辑在该门上等待，
     * 门自身 lock_timeout 为 3s，故这里的 must-still-wait 窗口必须短于 3s（1s）并在超时前放行。
     */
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
    private PositionRepository positionRepository;

    @Autowired
    private TradeTaskRepository tradeTaskRepository;

    @Autowired
    private PositionPlanRepository planRepository;

    @Autowired
    private ShadowOrderRepository shadowOrderRepository;

    @Autowired
    private ExecutionTaskCursorRepository cursorRepository;

    @Autowired
    private SignalPlanPoller poller;

    @org.springframework.test.context.bean.override.mockito.MockitoSpyBean
    private com.tradepulse.position.service.TradePlanOpeningGuard guard;

    @org.springframework.test.context.bean.override.mockito.MockitoSpyBean
    private com.tradepulse.execution.ExecutionBucketGate bucketGate;

    // ------------------------------------------------------------------
    // a. MANUAL：执行先持锁建单，关闭必须等待，随后撤销该单

    @Test
    void interleaveManualExecuteAfterGuardDisableWaitsThenCancelsOrder() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R8A");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "R8关闭账户A", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "MANUAL");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        assertThat(plan.getStatus()).isEqualTo("DRAFT");
        approve(ctx.token(), plan.getPublicId().toString());
        String token = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());

        CountDownLatch checked = new CountDownLatch(1);
        CountDownLatch resume = new CountDownLatch(1);
        installAfterGuardPause(checked, resume);

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> execution = pool.submit(
                    () -> execute(ctx.token(), plan.getPublicId().toString(), token));
            assertThat(checked.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("执行线程应到达守卫后探针").isTrue();
            Future<MvcResult> disable = pool.submit(
                    () -> disableRequest(ctx.token(), taskPublicId));
            assertStillWaiting(disable, "a-disable");
            System.out.println("R8 a: disable waiting for execution lock (must-still-wait 3s)");
            resume.countDown();

            int execStatus = execution.get(AWAIT_SECONDS, TimeUnit.SECONDS).getResponse().getStatus();
            int disableStatus = disable.get(AWAIT_SECONDS, TimeUnit.SECONDS).getResponse().getStatus();
            TradeTask finalTask = taskByPublicId(taskPublicId);
            List<Order> orders = ordersOfTask(task.getId());
            PositionPlan finalPlan = planRepository.findById(plan.getId()).orElseThrow();
            Account finalAccount = accountByPublicId(accountPublicId);
            List<Long> orderIds = orders.stream().map(Order::getId).toList();
            List<com.tradepulse.paper.domain.Fill> fills =
                    orderIds.isEmpty() ? List.of() : fillRepository.findByOrderIdIn(orderIds);
            boolean orderMatches = !orders.isEmpty()
                    && finalPlan.getOrderPublicId() != null
                    && finalPlan.getOrderPublicId().equals(orders.get(0).getPublicId());
            System.out.println("R8 a: execute HTTP=" + execStatus + " disable HTTP=" + disableStatus
                    + " final enabled=" + finalTask.isEnabled()
                    + " orders=" + orders.stream().map(Order::getStatus).toList()
                    + " plan=" + finalPlan.getStatus()
                    + " orderMatches=" + orderMatches
                    + " fills=" + fills.size()
                    + " cash=" + finalAccount.getCash().stripTrailingZeros().toPlainString());

            assertThat(execStatus).isEqualTo(200);
            assertThat(disableStatus).isEqualTo(200);
            assertThat(finalTask.isEnabled()).isFalse();
            assertThat(orders).hasSize(1);
            assertThat(orders.get(0).getStatus()).isEqualTo("CANCELLED");
            assertThat(fills).isEmpty();
            assertThat(finalPlan.getStatus()).isEqualTo("EXECUTED");
            assertThat(finalPlan.getOrderPublicId()).isEqualTo(orders.get(0).getPublicId());
            assertThat(finalAccount.getCash()).isEqualByComparingTo("10000");
        } finally {
            resume.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // b. MANUAL：关闭先提交，执行在守卫处读到最新状态被 409 拦截

    @Test
    void interleaveManualExecuteBeforeGuardDisableCommitsRejectsExecution() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R8B");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "R8关闭账户B", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "MANUAL");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        assertThat(plan.getStatus()).isEqualTo("DRAFT");
        approve(ctx.token(), plan.getPublicId().toString());
        String token = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());

        CountDownLatch checked = new CountDownLatch(1);
        CountDownLatch resume = new CountDownLatch(1);
        AtomicReference<Thread> executionThread = new AtomicReference<>();
        installBeforeGatePause(plan, executionThread, checked, resume);

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> execution = pool.submit(() -> {
                executionThread.set(Thread.currentThread());
                return execute(ctx.token(), plan.getPublicId().toString(), token);
            });
            assertThat(checked.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("执行线程应到达门前探针（已加载旧交易副本，尚未取门）").isTrue();
            Future<MvcResult> disable = pool.submit(
                    () -> disableRequest(ctx.token(), taskPublicId));
            MvcResult disableResult = disable.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            TradeTask afterDisable = taskByPublicId(taskPublicId);
            int ordersAfterDisable = ordersOfTask(task.getId()).size();
            System.out.println("R8 b: disable completed before guard enabled="
                    + afterDisable.isEnabled() + " orders=" + ordersAfterDisable);
            assertThat(disableResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(afterDisable.isEnabled()).isFalse();
            assertThat(ordersAfterDisable).isZero();

            resume.countDown();
            MvcResult execResult = execution.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            int execStatus = execResult.getResponse().getStatus();
            assertThat(execStatus).as("执行应被守卫以 409 拦截").isEqualTo(409);
            JsonNode body = jsonMapper.readTree(execResult.getResponse().getContentAsString());
            String message = body.hasNonNull("message") ? body.get("message").asString() : null;
            PositionPlan finalPlan = planRepository.findById(plan.getId()).orElseThrow();
            List<Order> orders = ordersOfTask(task.getId());
            List<Long> orderIds = orders.stream().map(Order::getId).toList();
            List<com.tradepulse.paper.domain.Fill> fills =
                    orderIds.isEmpty() ? List.of() : fillRepository.findByOrderIdIn(orderIds);
            System.out.println("R8 b: execute HTTP=" + execStatus + " message=" + message
                    + " plan=" + finalPlan.getStatus()
                    + " note=" + finalPlan.getExecutionNote()
                    + " orders=" + orders.size() + " fills=" + fills.size());

            assertThat(message).contains("交易已关闭，未执行计划");
            assertThat(finalPlan.getStatus()).isEqualTo("APPROVED");
            assertThat(finalPlan.getExecutionNote()).isEqualTo(message);
            assertThat(orders).isEmpty();
            assertThat(fills).isEmpty();
        } finally {
            resume.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // c. AUTO：auto-execute 在守卫后暂停，关闭等待并撤销自动单

    @Test
    void interleaveAutoExecuteAfterGuardDisableWaitsThenCancelsOrder() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R8C");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "R8关闭账户C", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "AUTO");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));

        // 冻结期间生成信号计划：AUTO 交易不自动执行，计划停在 DRAFT
        freezeAccount(ctx.token(), accountPublicId);
        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        assertThat(plan.getStatus()).isEqualTo("DRAFT");
        unfreezeAccount(ctx.token(), accountPublicId);
        // 解冻后显式恢复交易（清空 suspendedReason），回拨生效日志使信号保持新鲜
        enableTask(ctx.token(), taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));
        PositionPlan draft = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(draft.getStatus()).isEqualTo("DRAFT");

        CountDownLatch checked = new CountDownLatch(1);
        CountDownLatch resume = new CountDownLatch(1);
        installAfterGuardPause(checked, resume);

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> execution = pool.submit(
                    () -> autoExecute(ctx.token(), plan.getPublicId().toString()));
            assertThat(checked.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("自动执行线程应到达守卫后探针").isTrue();
            Future<MvcResult> disable = pool.submit(
                    () -> disableRequest(ctx.token(), taskPublicId));
            assertStillWaiting(disable, "c-disable");
            System.out.println("R8 c: disable waiting for auto-execute lock (must-still-wait 3s)");
            resume.countDown();

            int execStatus = execution.get(AWAIT_SECONDS, TimeUnit.SECONDS).getResponse().getStatus();
            int disableStatus = disable.get(AWAIT_SECONDS, TimeUnit.SECONDS).getResponse().getStatus();
            TradeTask finalTask = taskByPublicId(taskPublicId);
            List<Order> orders = ordersOfTask(task.getId());
            PositionPlan finalPlan = planRepository.findById(plan.getId()).orElseThrow();
            Account finalAccount = accountByPublicId(accountPublicId);
            List<Long> orderIds = orders.stream().map(Order::getId).toList();
            List<com.tradepulse.paper.domain.Fill> fills =
                    orderIds.isEmpty() ? List.of() : fillRepository.findByOrderIdIn(orderIds);
            boolean orderMatches = !orders.isEmpty()
                    && finalPlan.getOrderPublicId() != null
                    && finalPlan.getOrderPublicId().equals(orders.get(0).getPublicId());
            System.out.println("R8 c: auto-execute HTTP=" + execStatus + " disable HTTP=" + disableStatus
                    + " final enabled=" + finalTask.isEnabled()
                    + " orders=" + orders.stream().map(Order::getStatus).toList()
                    + " autoExecuted=" + (orders.isEmpty() ? "n/a" : orders.get(0).isAutoExecuted())
                    + " plan=" + finalPlan.getStatus()
                    + " orderMatches=" + orderMatches
                    + " fills=" + fills.size()
                    + " cash=" + finalAccount.getCash().stripTrailingZeros().toPlainString());

            assertThat(execStatus).isEqualTo(200);
            assertThat(disableStatus).isEqualTo(200);
            assertThat(finalTask.isEnabled()).isFalse();
            assertThat(orders).hasSize(1);
            assertThat(orders.get(0).getStatus()).isEqualTo("CANCELLED");
            assertThat(orders.get(0).isAutoExecuted()).isTrue();
            assertThat(fills).isEmpty();
            assertThat(finalPlan.getStatus()).isEqualTo("EXECUTED");
            assertThat(finalPlan.getOrderPublicId()).isEqualTo(orders.get(0).getPublicId());
            assertThat(finalAccount.getCash()).isEqualByComparingTo("10000");
        } finally {
            resume.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // d. MANUAL：执行先持锁建单，冻结必须等待，随后撤单并暂停交易

    @Test
    void interleaveManualExecuteAfterGuardFreezeWaitsThenCancelsOrder() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R8D");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "R8冻结账户D", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "MANUAL");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        assertThat(plan.getStatus()).isEqualTo("DRAFT");
        approve(ctx.token(), plan.getPublicId().toString());
        String token = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());

        CountDownLatch checked = new CountDownLatch(1);
        CountDownLatch resume = new CountDownLatch(1);
        installAfterGuardPause(checked, resume);

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> execution = pool.submit(
                    () -> execute(ctx.token(), plan.getPublicId().toString(), token));
            assertThat(checked.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("执行线程应到达守卫后探针").isTrue();
            Future<MvcResult> freeze = pool.submit(
                    () -> freezeRequest(ctx.token(), accountPublicId));
            assertStillWaiting(freeze, "d-freeze");
            System.out.println("R8 d: freeze waiting for execution lock (must-still-wait 3s)");
            resume.countDown();

            int execStatus = execution.get(AWAIT_SECONDS, TimeUnit.SECONDS).getResponse().getStatus();
            MvcResult freezeResult = freeze.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            int freezeStatus = freezeResult.getResponse().getStatus();
            JsonNode freezeBody = jsonMapper.readTree(freezeResult.getResponse().getContentAsString());
            String accountStatus = freezeBody.get("status").asString();
            int cancelledOrders = freezeBody.get("cancelledOrders").asInt();

            TradeTask finalTask = taskByPublicId(taskPublicId);
            List<Order> orders = ordersOfTask(task.getId());
            List<Long> orderIds = orders.stream().map(Order::getId).toList();
            List<com.tradepulse.paper.domain.Fill> fills =
                    orderIds.isEmpty() ? List.of() : fillRepository.findByOrderIdIn(orderIds);
            String taskViewStatus = taskViewStatus(ctx.token(), taskPublicId);
            System.out.println("R8 d: execute HTTP=" + execStatus + " freeze HTTP=" + freezeStatus
                    + " freeze.cancelledOrders=" + cancelledOrders
                    + " account=" + accountStatus
                    + " task=" + taskViewStatus
                    + " enabled=" + finalTask.isEnabled()
                    + " suspendedReason=" + finalTask.getSuspendedReason()
                    + " orders=" + orders.stream().map(Order::getStatus).toList()
                    + " fills=" + fills.size());

            assertThat(execStatus).isEqualTo(200);
            assertThat(freezeStatus).isEqualTo(200);
            assertThat(accountStatus).isEqualTo("FROZEN");
            assertThat(cancelledOrders).isEqualTo(1);
            assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
            assertThat(finalTask.isEnabled()).isTrue();
            assertThat(finalTask.getSuspendedReason()).isEqualTo("ACCOUNT_FROZEN");
            assertThat(taskViewStatus).isEqualTo("PAUSED");
            assertThat(orders).hasSize(1);
            assertThat(orders.get(0).getStatus()).isEqualTo("CANCELLED");
            assertThat(fills).isEmpty();
        } finally {
            resume.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // e. MANUAL：冻结先提交，执行在守卫处读到 ACCOUNT_FROZEN 被 409 拦截

    @Test
    void interleaveManualExecuteBeforeGuardFreezeCommitsRejectsExecution() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R8E");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "R8冻结账户E", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "MANUAL");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        assertThat(plan.getStatus()).isEqualTo("DRAFT");
        approve(ctx.token(), plan.getPublicId().toString());
        String token = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());

        CountDownLatch checked = new CountDownLatch(1);
        CountDownLatch resume = new CountDownLatch(1);
        AtomicReference<Thread> executionThread = new AtomicReference<>();
        installBeforeGatePause(plan, executionThread, checked, resume);

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> execution = pool.submit(() -> {
                executionThread.set(Thread.currentThread());
                return execute(ctx.token(), plan.getPublicId().toString(), token);
            });
            assertThat(checked.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("执行线程应到达门前探针（已加载旧交易副本，尚未取门）").isTrue();
            Future<MvcResult> freeze = pool.submit(
                    () -> freezeRequest(ctx.token(), accountPublicId));
            MvcResult freezeResult = freeze.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            int freezeStatus = freezeResult.getResponse().getStatus();
            TradeTask afterFreeze = taskByPublicId(taskPublicId);
            int ordersAfterFreeze = ordersOfTask(task.getId()).size();
            System.out.println("R8 e: freeze completed before guard HTTP=" + freezeStatus
                    + " account=" + accountByPublicId(accountPublicId).getStatus()
                    + " taskSuspended=" + afterFreeze.getSuspendedReason()
                    + " orders=" + ordersAfterFreeze);
            assertThat(freezeStatus).isEqualTo(200);
            assertThat(afterFreeze.getSuspendedReason()).isEqualTo("ACCOUNT_FROZEN");
            assertThat(ordersAfterFreeze).isZero();

            resume.countDown();
            MvcResult execResult = execution.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            int execStatus = execResult.getResponse().getStatus();
            assertThat(execStatus).as("执行应被守卫以 409 拦截").isEqualTo(409);
            JsonNode body = jsonMapper.readTree(execResult.getResponse().getContentAsString());
            String message = body.hasNonNull("message") ? body.get("message").asString() : null;
            PositionPlan finalPlan = planRepository.findById(plan.getId()).orElseThrow();
            List<Order> orders = ordersOfTask(task.getId());
            List<Long> orderIds = orders.stream().map(Order::getId).toList();
            List<com.tradepulse.paper.domain.Fill> fills =
                    orderIds.isEmpty() ? List.of() : fillRepository.findByOrderIdIn(orderIds);
            System.out.println("R8 e: execute HTTP=" + execStatus + " message=" + message
                    + " plan=" + finalPlan.getStatus()
                    + " note=" + finalPlan.getExecutionNote()
                    + " orders=" + orders.size() + " fills=" + fills.size());

            assertThat(message).contains("交易已暂停（原因 ACCOUNT_FROZEN）");
            assertThat(finalPlan.getStatus()).isEqualTo("APPROVED");
            assertThat(finalPlan.getExecutionNote()).isEqualTo(message);
            assertThat(orders).isEmpty();
            assertThat(fills).isEmpty();
        } finally {
            resume.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // f. MANUAL：关闭与开启同时等待执行释放锁，均完成且无死锁

    @Test
    void interleaveDisableAndEnableBothWaitForExecutionWithoutDeadlock() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R8F");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "R8开关账户F", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "MANUAL");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        assertThat(plan.getStatus()).isEqualTo("DRAFT");
        approve(ctx.token(), plan.getPublicId().toString());
        String token = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());

        CountDownLatch checked = new CountDownLatch(1);
        CountDownLatch resume = new CountDownLatch(1);
        installAfterGuardPause(checked, resume);

        ExecutorService pool = Executors.newFixedThreadPool(3);
        try {
            Future<MvcResult> execution = pool.submit(
                    () -> execute(ctx.token(), plan.getPublicId().toString(), token));
            assertThat(checked.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("执行线程应到达守卫后探针").isTrue();

            ConcurrentLinkedQueue<String> completionOrder = new ConcurrentLinkedQueue<>();
            Future<MvcResult> disable = pool.submit(() -> {
                MvcResult result = disableRequest(ctx.token(), taskPublicId);
                completionOrder.add("disable");
                return result;
            });
            assertStillWaiting(disable, "f-disable");
            System.out.println("R8 f: disable waiting for execution lock (must-still-wait 3s)");

            Future<MvcResult> enable = pool.submit(() -> {
                MvcResult result = enableRequest(ctx.token(), taskPublicId);
                completionOrder.add("enable");
                return result;
            });
            // disable 已持有资金桶门并等待交易行锁；enable 在门处等待。确认其仍在等待后立即放行执行，
            // 避免 enable 等待累计达到门自身的 3s 超时（不扩大门超时）。
            assertStillWaiting(enable, "f-enable", 1);
            System.out.println("R8 f: enable waiting at bucket gate (release before gate timeout)");
            resume.countDown();

            int execStatus = execution.get(AWAIT_SECONDS, TimeUnit.SECONDS).getResponse().getStatus();
            int disableStatus = disable.get(AWAIT_SECONDS, TimeUnit.SECONDS).getResponse().getStatus();
            MvcResult enableResult = enable.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            int enableStatus = enableResult.getResponse().getStatus();
            boolean enableOk = jsonMapper.readTree(enableResult.getResponse().getContentAsString())
                    .get("ok").asBoolean();
            List<String> finished = List.copyOf(completionOrder);
            String last = finished.isEmpty() ? "none" : finished.get(finished.size() - 1);

            TradeTask finalTask = taskByPublicId(taskPublicId);
            List<Order> orders = ordersOfTask(task.getId());
            List<Long> orderIds = orders.stream().map(Order::getId).toList();
            List<com.tradepulse.paper.domain.Fill> fills =
                    orderIds.isEmpty() ? List.of() : fillRepository.findByOrderIdIn(orderIds);
            System.out.println("R8 f: execute HTTP=" + execStatus + " disable HTTP=" + disableStatus
                    + " enable HTTP=" + enableStatus + " enable.ok=" + enableOk
                    + " last=" + last + " final enabled=" + finalTask.isEnabled()
                    + " orders=" + orders.stream().map(Order::getStatus).toList()
                    + " fills=" + fills.size());

            assertThat(execStatus).isEqualTo(200);
            assertThat(disableStatus).isEqualTo(200);
            assertThat(enableStatus).isEqualTo(200);
            assertThat(enableOk).isTrue();
            assertThat(finished).containsExactlyInAnyOrder("disable", "enable");
            assertThat(orders).hasSize(1);
            assertThat(orders.get(0).getStatus()).isEqualTo("CANCELLED");
            assertThat(fills).isEmpty();
        } finally {
            resume.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // g. MANUAL：执行持锁期间编辑（patch）等待，放行后两者都成功

    @Test
    void interleavePatchWaitsForExecutionAndBothSucceed() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R8G");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "R8编辑账户G", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "MANUAL");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        assertThat(plan.getStatus()).isEqualTo("DRAFT");
        approve(ctx.token(), plan.getPublicId().toString());
        String token = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());

        CountDownLatch checked = new CountDownLatch(1);
        CountDownLatch resume = new CountDownLatch(1);
        installAfterGuardPause(checked, resume);

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> execution = pool.submit(
                    () -> execute(ctx.token(), plan.getPublicId().toString(), token));
            assertThat(checked.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("执行线程应到达守卫后探针").isTrue();
            Future<MvcResult> edit = pool.submit(
                    () -> patchRequest(ctx.token(), taskPublicId, "{\"amount\":\"900\"}"));
            assertStillWaiting(edit, "g-patch");
            System.out.println("R8 g: patch waiting for execution lock (must-still-wait 3s)");
            resume.countDown();

            int execStatus = execution.get(AWAIT_SECONDS, TimeUnit.SECONDS).getResponse().getStatus();
            int patchStatus = edit.get(AWAIT_SECONDS, TimeUnit.SECONDS).getResponse().getStatus();
            TradeTask finalTask = taskByPublicId(taskPublicId);
            PositionPlan finalPlan = planRepository.findById(plan.getId()).orElseThrow();
            List<Order> orders = ordersOfTask(task.getId());
            List<Long> orderIds = orders.stream().map(Order::getId).toList();
            List<com.tradepulse.paper.domain.Fill> fills =
                    orderIds.isEmpty() ? List.of() : fillRepository.findByOrderIdIn(orderIds);
            System.out.println("R8 g: execute HTTP=" + execStatus + " patch HTTP=" + patchStatus
                    + " final enabled=" + finalTask.isEnabled()
                    + " amount=" + finalTask.getAmount().stripTrailingZeros().toPlainString()
                    + " plan=" + finalPlan.getStatus()
                    + " orders=" + orders.stream().map(Order::getStatus).toList()
                    + " fills=" + fills.size());

            assertThat(execStatus).isEqualTo(200);
            assertThat(patchStatus).isEqualTo(200);
            assertThat(finalTask.isEnabled()).isTrue();
            assertThat(finalTask.getAmount()).isEqualByComparingTo("900");
            assertThat(finalPlan.getStatus()).isEqualTo("EXECUTED");
            assertThat(orders).hasSize(1);
            assertThat(orders.get(0).getStatus()).isEqualTo("NEW");
            assertThat(fills).isEmpty();
        } finally {
            resume.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 探针与请求帮助方法

    /** 守卫后暂停：真实守卫已返回（已取到交易行锁），暂停到 resume 放行。 */
    private void installAfterGuardPause(CountDownLatch checked, CountDownLatch resume) {
        Mockito.doAnswer(call -> {
            Object answer = call.callRealMethod();
            checked.countDown();
            if (!resume.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                throw new AssertionError("probe timeout");
            }
            return answer;
        }).when(guard).openingBlockReason(Mockito.any(PositionPlan.class));
    }

    /**
     * F-41：门前暂停（执行线程尚未取得账户/桶门）：先在本事务持久化上下文加载一份旧交易副本
     * （enabled=true / 未暂停），暂停后再调用真实门实现；这样关闭/冻结可以先取门并提交。
     */
    private void installBeforeGatePause(
            PositionPlan plan,
            AtomicReference<Thread> executionThread,
            CountDownLatch checked,
            CountDownLatch resume) {
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() != executionThread.get()) {
                return call.callRealMethod();
            }
            tradeTaskRepository.findById(plan.getTradeTaskId()).orElseThrow();
            checked.countDown();
            if (!resume.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                throw new AssertionError("probe timeout");
            }
            return call.callRealMethod();
        }).when(bucketGate).lockAll(Mockito.anyCollection());
    }

    private void assertStillWaiting(Future<?> future, String label) throws Exception {
        assertStillWaiting(future, label, MUST_STILL_WAIT_SECONDS);
    }

    private void assertStillWaiting(Future<?> future, String label, long seconds) throws Exception {
        try {
            future.get(seconds, TimeUnit.SECONDS);
        } catch (TimeoutException expected) {
            return;
        } catch (ExecutionException ex) {
            throw new AssertionError(label + " finished with error instead of waiting", ex.getCause());
        }
        throw new AssertionError(label + " completed while execution held the gate/trade row lock");
    }

    private MvcResult disableRequest(String token, String taskPublicId) throws Exception {
        return mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andReturn();
    }

    private MvcResult enableRequest(String token, String taskPublicId) throws Exception {
        return mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{}"))
                .andReturn();
    }

    private MvcResult patchRequest(String token, String taskPublicId, String body) throws Exception {
        return mockMvc.perform(patch("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andReturn();
    }

    private MvcResult freezeRequest(String token, String accountPublicId) throws Exception {
        return mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/freeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"reason\":\"r8冻结\",\"cancelOpenOrders\":true}"))
                .andReturn();
    }

    private MvcResult autoExecute(String token, String planPublicId) throws Exception {
        return mockMvc.perform(
                        post("/api/v1/position-plans/{publicId}/auto-execute", planPublicId)
                                .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andReturn();
    }

    private String taskViewStatus(String token, String taskPublicId) throws Exception {
        MvcResult result = mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andReturn();
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        return jsonMapper.readTree(result.getResponse().getContentAsString()).get("status").asString();
    }

    // ------------------------------------------------------------------
    // 从 TradePlanOpeningGuardApiTest 复制的夹具帮助方法

    private record UserContext(String email, String token, Long userId) {
    }

    private record PolledPlan(PositionPlan plan, Signal signal) {
    }

    private UserContext newUser() throws Exception {
        String email = "r8-interleave-" + System.nanoTime() + "@tradepulse.local";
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
                "R8 交错测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private String seedStrategy(Long userId, String instrumentId, String interval) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "r8-interleave-" + UUID.randomUUID(), "CRYPTO",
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
        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.ok").value(true));
    }

    private void disableTaskDefault(String token, String taskPublicId) throws Exception {
        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andExpect(status().isOk());
    }

    private void freezeAccount(String token, String accountPublicId) throws Exception {
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/freeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"reason\":\"r8冻结\",\"cancelOpenOrders\":true}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("FROZEN"));
    }

    private void unfreezeAccount(String token, String accountPublicId) throws Exception {
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/unfreeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"));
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

    /** 用真实轮询器为一条新信号建计划并返回；信号 bar 收盘在 now − 40 秒（新鲜且晚于回拨后的生效时间）。 */
    private PositionPlan pollNewSignalPlan(
            TradeTask task, String side, String stop, String target) throws Exception {
        freshCursorAtHead();
        Instant barOpen = Instant.now().minusSeconds(SIGNAL_BAR_OPEN_OFFSET_SECONDS);
        seedCandle(task.getInstrumentId(), task.getBarInterval(), barOpen, 100);
        Signal signal = signalRepository.save(new Signal(
                task.getStrategyId(), null, task.getSubscriptionId(), task.getInstrumentId(),
                task.getBarInterval(), side, new BigDecimal("1"), barOpen,
                Map.of("stop", stop, "target", target), "r8-interleave-test", Instant.now()));
        poller.pollOnce();
        List<PositionPlan> plans = planRepository
                .findByTradeTaskId(task.getId(), PageRequest.of(0, 20)).getContent().stream()
                .filter(plan -> signal.getId().equals(plan.getSignalId()))
                .toList();
        assertThat(plans).as("轮询器应为新信号生成一份计划").hasSize(1);
        return plans.get(0);
    }

    private void freshCursorAtHead() {
        long maxId = signalRepository.findFirstByOrderByIdDesc().map(Signal::getId).orElse(0L);
        ExecutionTaskCursor cursor = cursorRepository.findById(CURSOR_NAME)
                .orElseGet(() -> ExecutionTaskCursor.of(CURSOR_NAME, 0L));
        cursor.advance(maxId);
        cursorRepository.save(cursor);
    }

    private void approve(String token, String planPublicId) throws Exception {
        mockMvc.perform(post("/api/v1/position-plans/{publicId}/approve", planPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("APPROVED"));
    }

    /** 用计划自身参数签发预检令牌（与真实前端「预检 → 执行」同口径）。 */
    private String precheckToken(
            String token, String accountPublicId, String instrumentId, PositionPlan plan) throws Exception {
        JsonNode input = jsonMapper.readTree(plan.getInput());
        JsonNode computed = jsonMapper.readTree(plan.getComputed());
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("accountPublicId", accountPublicId);
        payload.put("instrumentId", instrumentId);
        payload.put("side", input.get("side").asString());
        payload.put("qty", computed.get("qty").asString());
        payload.put("entry", input.get("entry").asString());
        if (input.hasNonNull("stop")) {
            payload.put("stop", input.get("stop").asString());
        }
        if (input.hasNonNull("leverage")) {
            payload.put("leverage", input.get("leverage").asInt());
        }
        if (input.hasNonNull("period")) {
            payload.put("period", input.get("period").asString());
        }
        MvcResult result = mockMvc.perform(post("/api/v1/risk/precheck")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(payload)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(true))
                .andReturn();
        return jsonField(result, "orderToken");
    }

    private MvcResult execute(String token, String planPublicId, String orderToken) throws Exception {
        return mockMvc.perform(post("/api/v1/position-plans/{publicId}/execute", planPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderToken\":\"" + orderToken + "\"}"))
                .andReturn();
    }

    private List<Order> ordersOfTask(Long taskId) {
        return orderRepository.findByTradeTaskId(taskId);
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
