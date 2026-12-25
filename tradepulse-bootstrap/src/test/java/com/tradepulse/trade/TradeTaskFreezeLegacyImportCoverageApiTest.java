package com.tradepulse.trade;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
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
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.core.env.Environment;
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
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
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

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 第 11 轮缺陷修复覆盖（F-10 / R11-1）：冻结时纳入尚未进入交易列表的存量运行订阅，
 * 解冻后必须等待显式恢复；旧订阅入口在冻结期间不得把订阅写为运行态。
 *
 * <ul>
 *   <li>r11a：全程不访问交易列表：冻结提交即导入为暂停、解冻后信号零单、计划写明未自动执行；</li>
 *   <li>r11b：解冻后才首次列表：仍为暂停、三次重复查询幂等、已导入订阅的列表请求仍取账户锁；</li>
 *   <li>r11c：冻结中列表线程停在账户锁前，期间完成解冻，放行后仍为暂停；</li>
 *   <li>r11d：显式恢复后 RESUMED/RUNNING；恢复前旧信号重放不补单；恢复后新鲜信号生成一张 NEW
 *       自动单与 EXECUTED 计划，此时复投不新增计划 / 订单 / 成交；</li>
 *   <li>r11d2：用真实 Python 执行引擎成交上述订单，核对现金 / 持仓 / 资金桶 / 成交一致，成交后
 *       复投不重复；找不到解释器时跳过（不使用测试内手写落库）；</li>
 *   <li>r11e：冻结期间访问列表不产生重复导入，解冻后仍暂停；</li>
 *   <li>r11f：混合集合（既有开启交易 + 已关闭交易的存量订阅 + 无交易存量订阅）审计暂停总数 2（其中
 *       导入 1）：既有开启交易 1 + 导入 1，已关闭交易保持 OFF；</li>
 *   <li>r11g：跨账户与未冻结存量订阅 / 已开启交易不受影响，原资金桶与配置归属不变；</li>
 *   <li>r11h：并发列表请求只产生一个交易、无重复日志，且每个列表请求都取账户锁；</li>
 *   <li>r11i：冻结期间旧入口 PATCH / PUT 置为运行态得到 422 ACCOUNT_FROZEN，非运行态与未冻结账户
 *       照旧 200，解冻后原请求 200；</li>
 *   <li>r11j：旧入口写入与冻结按账户咨询锁串行（正反两个方向）；</li>
 *   <li>r11k：冻结导入期间其它异常 → 整笔冻结回滚（账户未冻结、无新交易 / 日志 / 审计）；</li>
 *   <li>r11l：冻结导入期间唯一键冲突 → 409 CONFLICT「交易正在被并发创建，请刷新后重试冻结」并
 *       整笔冻结回滚。</li>
 * </ul>
 *
 * <p>真实 Spring MockMvc + Testcontainers；共用输入为现金 10000、资金桶 1000 的 PAPER 账户、
 * 正式 API 创建并绑定的 5m ACTIVE 存量订阅与 AUTO 执行模式。成交核对只在 r11d2 中通过仓库内
 * {@code runtime/python} 的真实执行引擎完成；找不到可用解释器时该用例以 SKIPPED 跳过，不做任何
 * 测试内手写落库。
 */
@SpringBootTest
@AutoConfigureMockMvc
class TradeTaskFreezeLegacyImportCoverageApiTest {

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
    private Environment environment;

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
    private PositionPlanRepository planRepository;

    @Autowired
    private SignalPlanPoller poller;

    @MockitoSpyBean
    private AccountMembershipLock accountMembershipLock;

    @MockitoSpyBean
    private ExecutionBucketGate bucketGate;

    @AfterEach
    void resetSpies() {
        Mockito.reset(accountMembershipLock, bucketGate);
    }

    // ------------------------------------------------------------------
    // r11a：全程不访问列表

    @Test
    void r11a_noListAccessFreezeUnfreezeSignalKeepsPaused() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R11A");
        String accountPublicId = createAccount(ctx.token(), "R11a无列表", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);

        assertThat(tradeTaskRepository.findByUserId(ctx.userId())).isEmpty();
        freezeAccount(ctx.token(), accountPublicId);
        TradeTask imported = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId())
                .orElseThrow(() -> new AssertionError("冻结提交后应已导入该存量订阅"));
        List<String> importedEvents = eventsByIdAsc(imported.getId());
        String auditDetail = latestFreezeAuditDetail(ctx, accountPublicId);

        assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
        assertThat(auditDetail).contains("暂停交易 1 个（解冻后不自动恢复）");
        assertThat(auditDetail).contains("其中冻结时导入存量订阅 1 个");
        assertThat(auditDetail).doesNotContain("暂停交易 0 个");
        assertThat(tradeTaskRepository.findByUserId(ctx.userId())).hasSize(1);
        assertThat(imported.getOrigin()).isEqualTo(TradeTask.ORIGIN_IMPORTED);
        assertThat(imported.isEnabled()).isTrue();
        assertThat(imported.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
        assertThat(imported.getAmount()).isEqualByComparingTo("1000");
        assertThat(imported.getAllocationId()).isEqualTo(legacy.allocationId());
        assertThat(imported.isSharedBucket()).isTrue();
        assertThat(imported.getExecutionMode()).isEqualTo(TradeTask.MODE_AUTO);
        assertThat(imported.getSubscriptionId()).isEqualTo(legacy.subscriptionId());
        assertThat(imported.getStrategyId()).isEqualTo(legacy.strategyId());
        assertThat(imported.getAccountId()).isEqualTo(account.getId());
        assertThat(importedEvents).containsExactly("IMPORTED", "SUSPENDED");
        assertThat(subscriptionStatusOf(imported)).isEqualTo("ACTIVE");
        assertThat(executionModeOf(imported)).isEqualTo("AUTO");

        unfreezeAccount(ctx.token(), accountPublicId);
        TradeTask afterUnfreeze = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId())
                .orElseThrow();
        assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("ACTIVE");
        assertThat(afterUnfreeze.isEnabled()).isTrue();
        assertThat(afterUnfreeze.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);

        // 全程不调用 GET /api/v1/trade-tasks（列表会触发懒导入）：直接送新鲜信号并真实轮询
        sendFreshSignalAndPoll(afterUnfreeze, 300);

        List<Order> accountOrders = ordersOfAccount(account.getId());
        List<Fill> accountFills = fillsOfAccount(account.getId());
        List<Position> accountPositions = positionsOfAccount(account.getId());
        List<PositionPlan> plans = plansOfTask(afterUnfreeze.getId());
        assertThat(accountOrders).isEmpty();
        assertThat(accountFills).isEmpty();
        assertThat(accountPositions).isEmpty();
        assertThat(accountByPublicId(accountPublicId).getCash()).isEqualByComparingTo("10000");
        assertThat(tradeTaskRepository.findByUserId(ctx.userId())).hasSize(1);
        assertThat(eventsByIdAsc(afterUnfreeze.getId())).containsExactly("IMPORTED", "SUSPENDED");
        assertThat(plans).hasSize(1);
        assertThat(plans.get(0).getStatus()).isEqualTo("DRAFT");
        assertThat(plans.get(0).getTradeTaskId()).isEqualTo(afterUnfreeze.getId());
        assertThat(plans.get(0).getExecutionNote()).contains("未自动执行");
        assertThat(plans.get(0).getOrderPublicId()).isNull();

        System.out.println("R11 a account=" + accountByPublicId(accountPublicId).getStatus()
                + " task(origin=" + imported.getOrigin() + ",enabled=" + imported.isEnabled()
                + ",pause=" + imported.getSuspendedReason() + ",events=" + importedEvents + ")"
                + " audit=" + auditDetail
                + " orders=" + accountOrders.size() + " fills=" + accountFills.size()
                + " positions=" + accountPositions.size()
                + " planNote=" + plans.get(0).getExecutionNote());
    }

    // ------------------------------------------------------------------
    // r11b：解冻后才首次列表；重复查询幂等；已导入订阅列表仍取账户锁

    @Test
    void r11b_listOnlyAfterUnfreezeStaysPausedAndIsIdempotent() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R11B");
        String accountPublicId = createAccount(ctx.token(), "R11b解冻后列表", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);
        freezeAccount(ctx.token(), accountPublicId);
        unfreezeAccount(ctx.token(), accountPublicId);

        TradeTask imported = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
        String importedPublicId = imported.getPublicId().toString();
        int logCountBefore = taskLogCount(imported.getId());

        // 首次列表：已由冻结事务导入为暂停；列表请求仍取账户咨询锁（锁优先、无取锁前快路径）
        Mockito.clearInvocations(accountMembershipLock);
        MvcResult list = listTradeTasks(ctx);
        assertThat(list.getResponse().getStatus()).isEqualTo(200);
        JsonNode items = body(list).get("items");
        assertThat(items.size()).isEqualTo(1);
        assertThat(items.get(0).get("publicId").asString()).isEqualTo(importedPublicId);
        assertThat(items.get(0).get("status").asString()).isEqualTo("PAUSED");
        assertThat(items.get(0).get("pauseReason").asString()).isEqualTo("ACCOUNT_FROZEN");
        Mockito.verify(accountMembershipLock, Mockito.atLeastOnce()).lock(account.getId());

        TradeTask afterList = taskByPublicId(importedPublicId);
        assertThat(afterList.getOrigin()).isEqualTo(TradeTask.ORIGIN_IMPORTED);
        assertThat(afterList.isEnabled()).isTrue();
        assertThat(afterList.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
        assertThat(eventsByIdAsc(afterList.getId())).containsExactly("IMPORTED", "SUSPENDED");
        assertThat(tradeTaskRepository.findByUserId(ctx.userId())).hasSize(1);
        assertThat(taskLogCount(afterList.getId())).isEqualTo(logCountBefore);

        // 再连续查询三次：仍是同一项暂停交易，交易数 / 日志数不变，且每次都取账户锁
        for (int i = 0; i < 3; i++) {
            Mockito.clearInvocations(accountMembershipLock);
            MvcResult repeated = listTradeTasks(ctx);
            assertThat(repeated.getResponse().getStatus()).isEqualTo(200);
            JsonNode repeatedItems = body(repeated).get("items");
            assertThat(repeatedItems.size()).isEqualTo(1);
            assertThat(repeatedItems.get(0).get("publicId").asString()).isEqualTo(importedPublicId);
            assertThat(repeatedItems.get(0).get("status").asString()).isEqualTo("PAUSED");
            assertThat(repeatedItems.get(0).get("pauseReason").asString()).isEqualTo("ACCOUNT_FROZEN");
            Mockito.verify(accountMembershipLock, Mockito.atLeastOnce()).lock(account.getId());
            assertThat(tradeTaskRepository.findByUserId(ctx.userId())).hasSize(1);
            assertThat(taskLogCount(imported.getId())).isEqualTo(logCountBefore);
            assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED", "SUSPENDED");
        }

        sendFreshSignalAndPoll(afterList, 300);
        assertThat(ordersOfTask(afterList.getId())).isEmpty();
        assertThat(ordersOfAccount(account.getId())).isEmpty();
        assertThat(fillsOfAccount(account.getId())).isEmpty();
        assertThat(accountByPublicId(accountPublicId).getCash()).isEqualByComparingTo("10000");

        System.out.println("R11 b account=" + accountByPublicId(accountPublicId).getStatus()
                + " items=" + items.size()
                + " status=" + items.get(0).get("status").asString()
                + " pause=" + items.get(0).get("pauseReason").asString()
                + " events=" + eventsByIdAsc(afterList.getId())
                + " logCount=" + taskLogCount(afterList.getId())
                + " orders=" + ordersOfAccount(account.getId()).size());
    }

    // ------------------------------------------------------------------
    // r11c：冻结期间列表线程停在账户锁前，先完成解冻，放行后仍暂停

    @Test
    void r11c_unfreezeBeforeImportLockStillPaused() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R11C");
        String accountPublicId = createAccount(ctx.token(), "R11c解冻先于锁", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        freezeAccount(ctx.token(), accountPublicId);
        Account account = accountByPublicId(accountPublicId);
        TradeTask frozenTask = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
        String frozenTaskPublicId = frozenTask.getPublicId().toString();

        CountDownLatch beforeLock = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        AtomicReference<Thread> importingThread = new AtomicReference<>();
        // F-42：解冻也取账户门；列表导入线程停在取门之前，让解冻先提交。
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == importingThread.get()) {
                beforeLock.countDown();
                if (!release.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R11c import probe timeout");
                }
            }
            call.callRealMethod();
            return null;
        }).when(bucketGate).lockAll(Mockito.anyCollection());

        ExecutorService pool = Executors.newSingleThreadExecutor();
        try {
            Future<MvcResult> listFuture = pool.submit(() -> {
                importingThread.set(Thread.currentThread());
                return listTradeTasks(ctx);
            });
            assertThat(beforeLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R11c 解冻期间列表导入线程应停在取门之前").isTrue();
            assertThat(listFuture.isDone()).isFalse();
            assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
            assertThat(tradeTaskRepository.findByUserId(ctx.userId())).hasSize(1);

            unfreezeAccount(ctx.token(), accountPublicId);
            assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("ACTIVE");

            release.countDown();
            MvcResult list = listFuture.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            assertThat(list.getResponse().getStatus()).isEqualTo(200);
            JsonNode items = body(list).get("items");
            assertThat(items.size()).isEqualTo(1);
            assertThat(items.get(0).get("publicId").asString()).isEqualTo(frozenTaskPublicId);
            assertThat(items.get(0).get("status").asString()).isEqualTo("PAUSED");
            assertThat(items.get(0).get("pauseReason").asString()).isEqualTo("ACCOUNT_FROZEN");

            TradeTask imported = taskByPublicId(frozenTaskPublicId);
            assertThat(imported.getSubscriptionId()).isEqualTo(legacy.subscriptionId());
            assertThat(imported.isEnabled()).isTrue();
            assertThat(imported.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
            assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED", "SUSPENDED");
            assertThat(tradeTaskRepository.findByUserId(ctx.userId())).hasSize(1);
            assertThat(taskLogCount(imported.getId())).isEqualTo(2);

            sendFreshSignalAndPoll(imported, 300);
            assertThat(ordersOfTask(imported.getId())).isEmpty();
            assertThat(ordersOfAccount(account.getId())).isEmpty();
            assertThat(fillsOfAccount(account.getId())).isEmpty();
            assertThat(accountByPublicId(accountPublicId).getCash()).isEqualByComparingTo("10000");

            System.out.println("R11 c listHTTP=" + list.getResponse().getStatus()
                    + " account=" + accountByPublicId(accountPublicId).getStatus()
                    + " items=" + items.size()
                    + " subMatch=" + (imported.getSubscriptionId().equals(legacy.subscriptionId()))
                    + " pause=" + imported.getSuspendedReason()
                    + " events=" + eventsByIdAsc(imported.getId())
                    + " orders=" + ordersOfAccount(account.getId()).size());
        } finally {
            release.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // r11d：显式恢复、旧信号不补单、新鲜信号生成一张 NEW 自动单（任何环境都运行）

    @Test
    void r11d_explicitResumeOldSignalNotBackfilledFreshSignalOpensOneOrder() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R11D");
        String accountPublicId = createAccount(ctx.token(), "R11d恢复下单", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);
        freezeAccount(ctx.token(), accountPublicId);
        unfreezeAccount(ctx.token(), accountPublicId);
        MvcResult list = listTradeTasks(ctx);
        assertThat(list.getResponse().getStatus()).isEqualTo(200);
        JsonNode items = body(list).get("items");
        assertThat(items.size()).isEqualTo(1);
        String taskPublicId = items.get(0).get("publicId").asString();
        TradeTask task = taskByPublicId(taskPublicId);

        // 恢复前旧信号：生成计划但被交易暂停守卫拦截，不自动执行
        Signal oldSignal = saveFreshSignal(task, 300);
        poller.pollOnce();
        List<PositionPlan> oldPlans = plansOfTask(task.getId());
        assertThat(oldPlans).hasSize(1);
        assertThat(oldPlans.get(0).getStatus()).isEqualTo("DRAFT");
        assertThat(oldPlans.get(0).getExecutionNote()).contains("未自动执行");
        assertThat(oldPlans.get(0).getSignalId()).isEqualTo(oldSignal.getId());
        assertThat(ordersOfTask(task.getId())).isEmpty();
        assertThat(ordersOfAccount(account.getId())).isEmpty();
        assertThat(fillsOfAccount(account.getId())).isEmpty();

        // 显式恢复：RESUMED、RUNNING
        MvcResult resumeResult = resumeByReason(ctx.token(), accountPublicId);
        assertThat(resumeResult.getResponse().getStatus()).isEqualTo(200);
        JsonNode resumeBody = body(resumeResult);
        assertThat(resumeBody.get("resumed").asInt()).isEqualTo(1);
        assertThat(resumeBody.get("failed").size()).isZero();
        TradeTask resumed = taskByPublicId(taskPublicId);
        assertThat(resumed.getSuspendedReason()).isNull();
        assertThat(taskViewStatus(ctx.token(), taskPublicId)).isEqualTo("RUNNING");
        List<String> resumedEvents = eventsByIdAsc(resumed.getId());
        assertThat(resumedEvents).containsExactly("IMPORTED", "SUSPENDED", "RESUMED");

        // 旧信号在恢复后不补单（把游标拨回旧信号之前重放一次轮询）
        resetCursorBefore(oldSignal.getId());
        poller.pollOnce();
        assertThat(plansOfTask(task.getId())).hasSize(1);
        assertThat(ordersOfTask(task.getId())).isEmpty();
        assertThat(ordersOfAccount(account.getId())).isEmpty();
        assertThat(fillsOfAccount(account.getId())).isEmpty();

        // 恢复后新鲜合法信号：真实轮询生成计划并自动下单（此时不成交，NEW 单由 r11d2 用真实引擎成交）
        backdateEnabledLogs(resumed.getId(), Instant.now().minusSeconds(150));
        Signal freshSignal = saveFreshSignal(resumed, 340);
        poller.pollOnce();
        List<Order> ordersAfterFresh = ordersOfTask(task.getId());
        assertThat(ordersAfterFresh).hasSize(1);
        Order newOrder = ordersAfterFresh.get(0);
        assertThat(newOrder.getStatus()).isEqualTo("NEW");
        assertThat(newOrder.isAutoExecuted()).isTrue();
        assertThat(newOrder.getTradeTaskId()).isEqualTo(resumed.getId());
        assertThat(newOrder.getAllocationId()).isEqualTo(legacy.allocationId());
        assertThat(newOrder.getSide()).isEqualTo("BUY");
        assertThat(newOrder.getDirection()).isEqualTo("LONG");
        assertThat(newOrder.getPositionEffect()).isEqualTo("OPEN");
        assertThat(newOrder.getLeverage()).isNotNull().isGreaterThan(0);
        assertThat(newOrder.getPrice()).isEqualByComparingTo("100");
        assertThat(plansOfTask(task.getId())).hasSize(2);
        PositionPlan freshPlan = plansOfTask(task.getId()).stream()
                .filter(plan -> freshSignal.getId().equals(plan.getSignalId()))
                .findFirst()
                .orElseThrow();
        assertThat(freshPlan.getStatus()).isEqualTo("EXECUTED");
        assertThat(freshPlan.getOrderPublicId()).isEqualTo(newOrder.getPublicId());

        // 此时复投一次（拨回游标重跑轮询）：不新增计划 / 订单 / 成交
        long planCountBeforeReplay = plansOfTask(task.getId()).size();
        resetCursorBefore(freshSignal.getId());
        poller.pollOnce();
        assertThat(ordersOfTask(task.getId())).hasSize(1);
        assertThat(plansOfTask(task.getId())).hasSize((int) planCountBeforeReplay);
        assertThat(fillsOfAccount(account.getId())).isEmpty();

        System.out.println("R11 d events=" + resumedEvents
                + " oldSignal=" + oldSignal.getId() + " freshSignal=" + freshSignal.getId()
                + " plans=" + plansOfTask(task.getId()).size()
                + " order(status=" + newOrder.getStatus() + ",auto=" + newOrder.isAutoExecuted()
                + ",qty=" + newOrder.getQuantity() + ",price=" + newOrder.getPrice()
                + ",leverage=" + newOrder.getLeverage()
                + ",tradeTask=" + newOrder.getTradeTaskId()
                + ",alloc=" + newOrder.getAllocationId() + ")"
                + " replayOrders=" + ordersOfTask(task.getId()).size());
    }

    // ------------------------------------------------------------------
    // r11d2：真实 Python 执行引擎成交并核对现金 / 持仓 / 资金桶 / 成交一致，成交后复投不重复

    @Test
    void r11d2_freshFillByRealEngineKeepsCashPositionBucketConsistent() throws Exception {
        Path repoRoot = locateRepoRoot();
        Path python = locatePython(repoRoot);
        Assumptions.assumeTrue(python != null,
                "需要 runtime/python 的执行引擎（PAPER_ENGINE_PYTHON 或仓库虚拟环境），不可用时跳过成交核对");

        UserContext ctx = newUser();
        String symbol = seedInstrument("R11D2");
        String accountPublicId = createAccount(ctx.token(), "R11d2引擎成交", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);
        freezeAccount(ctx.token(), accountPublicId);
        unfreezeAccount(ctx.token(), accountPublicId);
        MvcResult list = listTradeTasks(ctx);
        assertThat(list.getResponse().getStatus()).isEqualTo(200);
        JsonNode items = body(list).get("items");
        assertThat(items.size()).isEqualTo(1);
        String taskPublicId = items.get(0).get("publicId").asString();
        TradeTask task = taskByPublicId(taskPublicId);

        MvcResult resumeResult = resumeByReason(ctx.token(), accountPublicId);
        assertThat(resumeResult.getResponse().getStatus()).isEqualTo(200);
        assertThat(body(resumeResult).get("resumed").asInt()).isEqualTo(1);
        TradeTask resumed = taskByPublicId(taskPublicId);
        assertThat(resumed.getSuspendedReason()).isNull();
        assertThat(taskViewStatus(ctx.token(), taskPublicId)).isEqualTo("RUNNING");
        assertThat(eventsByIdAsc(resumed.getId())).containsExactly("IMPORTED", "SUSPENDED", "RESUMED");

        backdateEnabledLogs(resumed.getId(), Instant.now().minusSeconds(150));
        Signal freshSignal = saveFreshSignal(resumed, 340);
        poller.pollOnce();
        List<Order> ordersAfterFresh = ordersOfTask(resumed.getId());
        assertThat(ordersAfterFresh).hasSize(1);
        Order newOrder = ordersAfterFresh.get(0);
        assertThat(newOrder.getStatus()).isEqualTo("NEW");
        assertThat(newOrder.isAutoExecuted()).isTrue();
        assertThat(newOrder.getTradeTaskId()).isEqualTo(resumed.getId());
        assertThat(newOrder.getAllocationId()).isEqualTo(legacy.allocationId());
        assertThat(newOrder.getSide()).isEqualTo("BUY");
        assertThat(newOrder.getDirection()).isEqualTo("LONG");
        assertThat(newOrder.getPositionEffect()).isEqualTo("OPEN");
        assertThat(newOrder.getLeverage()).isNotNull().isGreaterThan(0);
        assertThat(newOrder.getPrice()).isEqualByComparingTo("100");
        PositionPlan freshPlan = plansOfTask(resumed.getId()).stream()
                .filter(plan -> freshSignal.getId().equals(plan.getSignalId()))
                .findFirst()
                .orElseThrow();
        assertThat(freshPlan.getStatus()).isEqualTo("EXECUTED");
        assertThat(freshPlan.getOrderPublicId()).isEqualTo(newOrder.getPublicId());

        // 成交只认真实 Python 执行引擎（找不到解释器已由 assumeTrue 跳过，不做测试内手写落库）
        runPythonFill(repoRoot, python, newOrder);
        String fillEngine = "python";
        Order filled = orderRepository.findByPublicId(newOrder.getPublicId()).orElseThrow();
        int leverage = filled.getLeverage();
        BigDecimal expectedMargin = leverage == 1
                ? filled.getQuantity().multiply(filled.getPrice())
                : filled.getQuantity().multiply(filled.getPrice())
                        .divide(BigDecimal.valueOf(leverage), 18, RoundingMode.DOWN);
        assertThat(filled.getStatus()).isEqualTo("FILLED");
        assertThat(filled.isAutoExecuted()).isTrue();
        assertThat(filled.getTradeTaskId()).isEqualTo(resumed.getId());
        assertThat(filled.getAllocationId()).isEqualTo(legacy.allocationId());
        assertThat(filled.getMargin()).isNotNull();
        assertThat(filled.getMargin()).isEqualByComparingTo(expectedMargin);

        List<Fill> fills = fillsOfTask(resumed.getId());
        assertThat(fills).hasSize(1);
        Fill fill = fills.get(0);
        assertThat(fill.getOrderId()).isEqualTo(filled.getId());
        assertThat(fill.getQuantity()).isEqualByComparingTo(filled.getQuantity());
        assertThat(fill.getPrice()).isEqualByComparingTo(filled.getPrice());
        assertThat(fill.getFee()).isEqualByComparingTo("0");
        assertThat(fill.getDirection()).isEqualTo("LONG");
        assertThat(fill.getPositionEffect()).isEqualTo("OPEN");
        assertThat(fill.getLeverage()).isEqualTo(leverage);

        List<Position> positions = positionsOfAccount(account.getId());
        assertThat(positions).hasSize(1);
        Position position = positions.get(0);
        assertThat(position.getAllocationId()).isEqualTo(legacy.allocationId());
        assertThat(position.getInstrumentId()).isEqualTo(symbol);
        assertThat(position.getStrategyId()).isEqualTo(legacy.strategyId());
        assertThat(position.getDirection()).isEqualTo("LONG");
        assertThat(position.getQuantity()).isEqualByComparingTo(filled.getQuantity());
        assertThat(position.getAvgPrice()).isEqualByComparingTo("100");
        assertThat(position.getLeverage()).isEqualTo(leverage);
        assertThat(position.getMargin()).isEqualByComparingTo(filled.getMargin());

        BigDecimal expectedCash = new BigDecimal("10000").subtract(expectedMargin);
        assertThat(accountByPublicId(accountPublicId).getCash()).isEqualByComparingTo(expectedCash);

        BigDecimal expectedUsed = filled.getQuantity().multiply(filled.getPrice());
        MvcResult statsResult = mockMvc.perform(get("/api/v1/strategy-allocations/"
                        + legacy.allocationPublicId() + "/stats")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode stats = body(statsResult);
        assertThat(decimal(stats.get("allocatedAmount"))).isEqualByComparingTo("1000");
        assertThat(decimal(stats.get("usedAmount"))).isEqualByComparingTo(expectedUsed);
        assertThat(stats.get("ordersCount").asLong()).isEqualTo(1);

        MvcResult detail = mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode detailBody = body(detail);
        assertThat(detailBody.get("status").asString()).isEqualTo("RUNNING");
        assertThat(detailBody.get("ordersCount").asLong()).isEqualTo(1);
        assertThat(decimal(detailBody.get("usedAmount"))).isEqualByComparingTo(expectedUsed);
        assertThat(detailBody.get("allocationPublicId").asString()).isEqualTo(legacy.allocationPublicId());

        // 成交后同一份行情复投（把游标拨回该信号之前再跑一轮真实轮询）：不新增计划 / 订单 / 成交 / 持仓
        long planCountBeforeReplay = plansOfTask(resumed.getId()).size();
        resetCursorBefore(freshSignal.getId());
        poller.pollOnce();
        Order replayOrder = orderRepository.findByPublicId(newOrder.getPublicId()).orElseThrow();
        assertThat(replayOrder.getStatus()).isEqualTo("FILLED");
        assertThat(ordersOfTask(resumed.getId())).hasSize(1);
        assertThat(plansOfTask(resumed.getId())).hasSize((int) planCountBeforeReplay);
        assertThat(fillsOfTask(resumed.getId())).hasSize(1);
        assertThat(positionsOfAccount(account.getId())).hasSize(1);
        assertThat(accountByPublicId(accountPublicId).getCash()).isEqualByComparingTo(expectedCash);
        MvcResult statsAfterReplay = mockMvc.perform(get("/api/v1/strategy-allocations/"
                        + legacy.allocationPublicId() + "/stats")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andReturn();
        assertThat(decimal(body(statsAfterReplay).get("usedAmount"))).isEqualByComparingTo(expectedUsed);
        assertThat(body(statsAfterReplay).get("ordersCount").asLong()).isEqualTo(1);

        System.out.println("R11 d2 fillEngine=" + fillEngine
                + " order(status=" + filled.getStatus() + ",qty=" + filled.getQuantity()
                + ",price=" + filled.getPrice() + ",leverage=" + leverage
                + ",margin=" + filled.getMargin().stripTrailingZeros().toPlainString() + ")"
                + " fill(qty=" + fill.getQuantity() + ",fee=" + fill.getFee() + ")"
                + " position(qty=" + position.getQuantity() + ",avg=" + position.getAvgPrice()
                + ",alloc=" + position.getAllocationId() + ")"
                + " cash=" + accountByPublicId(accountPublicId).getCash().stripTrailingZeros().toPlainString()
                + " used=" + stats.get("usedAmount").asString()
                + " replayOrders=" + ordersOfTask(resumed.getId()).size());
    }

    // ------------------------------------------------------------------
    // r11e：冻结期间访问列表不重复导入，解冻后仍暂停

    @Test
    void r11e_listAccessDuringFreezeDoesNotDuplicateAndStaysPaused() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R11E");
        String accountPublicId = createAccount(ctx.token(), "R11e冻结中列表", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);
        freezeAccount(ctx.token(), accountPublicId);
        TradeTask imported = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
        String importedPublicId = imported.getPublicId().toString();
        int logCount = taskLogCount(imported.getId());

        MvcResult firstDuringFreeze = listTradeTasks(ctx);
        assertThat(firstDuringFreeze.getResponse().getStatus()).isEqualTo(200);
        JsonNode firstItems = body(firstDuringFreeze).get("items");
        assertThat(firstItems.size()).isEqualTo(1);
        assertThat(firstItems.get(0).get("publicId").asString()).isEqualTo(importedPublicId);
        assertThat(firstItems.get(0).get("status").asString()).isEqualTo("PAUSED");
        assertThat(firstItems.get(0).get("pauseReason").asString()).isEqualTo("ACCOUNT_FROZEN");
        MvcResult secondDuringFreeze = listTradeTasks(ctx);
        assertThat(secondDuringFreeze.getResponse().getStatus()).isEqualTo(200);
        assertThat(body(secondDuringFreeze).get("items").size()).isEqualTo(1);
        assertThat(tradeTaskRepository.findByUserId(ctx.userId())).hasSize(1);
        assertThat(taskLogCount(imported.getId())).isEqualTo(logCount);
        assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED", "SUSPENDED");

        unfreezeAccount(ctx.token(), accountPublicId);
        MvcResult afterUnfreeze = listTradeTasks(ctx);
        assertThat(afterUnfreeze.getResponse().getStatus()).isEqualTo(200);
        JsonNode afterItems = body(afterUnfreeze).get("items");
        assertThat(afterItems.size()).isEqualTo(1);
        assertThat(afterItems.get(0).get("publicId").asString()).isEqualTo(importedPublicId);
        assertThat(afterItems.get(0).get("status").asString()).isEqualTo("PAUSED");
        assertThat(afterItems.get(0).get("pauseReason").asString()).isEqualTo("ACCOUNT_FROZEN");
        TradeTask stillPaused = taskByPublicId(importedPublicId);
        assertThat(stillPaused.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
        assertThat(tradeTaskRepository.findByUserId(ctx.userId())).hasSize(1);
        assertThat(taskLogCount(stillPaused.getId())).isEqualTo(logCount);

        sendFreshSignalAndPoll(stillPaused, 300);
        assertThat(ordersOfTask(stillPaused.getId())).isEmpty();
        assertThat(ordersOfAccount(account.getId())).isEmpty();
        assertThat(fillsOfAccount(account.getId())).isEmpty();
        assertThat(accountByPublicId(accountPublicId).getCash()).isEqualByComparingTo("10000");

        System.out.println("R11 e duringFreezeItems=" + firstItems.size()
                + " afterUnfreezeItems=" + afterItems.size()
                + " status=" + afterItems.get(0).get("status").asString()
                + " pause=" + afterItems.get(0).get("pauseReason").asString()
                + " events=" + eventsByIdAsc(stillPaused.getId())
                + " logCount=" + taskLogCount(stillPaused.getId())
                + " orders=" + ordersOfAccount(account.getId()).size());
    }

    // ------------------------------------------------------------------
    // r11f：混合集合（既有开启交易 + 已关闭交易的存量订阅 + 无交易存量订阅）

    @Test
    void r11f_mixedSetAuditTotal2WithOneImportedAndClosedTaskStaysOff() throws Exception {
        UserContext ctx = newUser();
        String accountPublicId = createAccount(ctx.token(), "R11f混合集合", "10000");
        Account account = accountByPublicId(accountPublicId);

        // 1) 既有已开启交易
        String existingSymbol = seedInstrument("R11F1");
        String existingTaskPublicId = createEnabledTask(ctx, accountPublicId, existingSymbol, "1000", "AUTO");

        // 2) 已关闭交易的存量订阅：先导入再关闭，随后把订阅重新置为运行态（交易仍关闭）
        String closedSymbol = seedInstrument("R11F2");
        LegacyFixture closedLegacy = setUpLegacySubscription(ctx, accountPublicId, closedSymbol, "5m");
        MvcResult preList = listTradeTasks(ctx);
        assertThat(preList.getResponse().getStatus()).isEqualTo(200);
        TradeTask closedTask = tradeTaskRepository.findBySubscriptionId(closedLegacy.subscriptionId())
                .orElseThrow(() -> new AssertionError("首次列表应导入已关闭交易的存量订阅"));
        disableTaskDefault(ctx.token(), closedTask.getPublicId().toString());
        MvcResult reactivated = patchSubscription(ctx.token(), closedLegacy.subscriptionPublicId(),
                "{\"status\":\"ACTIVE\",\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountPublicId + "\"}");
        assertThat(reactivated.getResponse().getStatus()).isEqualTo(200);
        StrategySubscription closedSubBefore = subscriptionById(closedLegacy.subscriptionId());
        assertThat(closedSubBefore.getStatus()).isEqualTo("ACTIVE");
        assertThat(executionField(closedSubBefore, "mode")).isEqualTo("PAPER");

        // 3) 无交易存量订阅：冻结前不再访问列表
        String openSymbol = seedInstrument("R11F3");
        LegacyFixture openLegacy = setUpLegacySubscription(ctx, accountPublicId, openSymbol, "5m");

        freezeAccount(ctx.token(), accountPublicId);

        TradeTask existingTask = taskByPublicId(existingTaskPublicId);
        TradeTask closedAfterFreeze = tradeTaskRepository.findBySubscriptionId(closedLegacy.subscriptionId())
                .orElseThrow();
        TradeTask importedTask = tradeTaskRepository.findBySubscriptionId(openLegacy.subscriptionId())
                .orElseThrow(() -> new AssertionError("无交易存量订阅应在冻结事务内导入"));
        String auditDetail = latestFreezeAuditDetail(ctx, accountPublicId);

        assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
        assertThat(auditDetail).contains("暂停交易 2 个（解冻后不自动恢复）");
        assertThat(auditDetail).contains("其中冻结时导入存量订阅 1 个");
        assertThat(auditDetail).doesNotContain("暂停交易 0 个");
        assertThat(tradeTaskRepository.findByAccountId(account.getId())).hasSize(3);

        // 既有开启交易：被冻结联动暂停
        assertThat(existingTask.isEnabled()).isTrue();
        assertThat(existingTask.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
        assertThat(eventsByIdAsc(existingTask.getId())).contains("SUSPENDED");

        // 已关闭交易：保持关闭、无暂停原因、不产生重复导入
        assertThat(closedAfterFreeze.isEnabled()).isFalse();
        assertThat(closedAfterFreeze.getSuspendedReason()).isNull();
        assertThat(eventsByIdAsc(closedAfterFreeze.getId())).containsExactly("IMPORTED", "DISABLED");
        assertThat(taskViewStatus(ctx.token(), closedAfterFreeze.getPublicId().toString()))
                .isEqualTo("OFF");

        // 无交易存量订阅：导入为暂停
        assertThat(importedTask.getOrigin()).isEqualTo(TradeTask.ORIGIN_IMPORTED);
        assertThat(importedTask.isEnabled()).isTrue();
        assertThat(importedTask.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
        assertThat(importedTask.getAllocationId()).isEqualTo(openLegacy.allocationId());
        assertThat(importedTask.getAmount()).isEqualByComparingTo("1000");
        assertThat(eventsByIdAsc(importedTask.getId())).containsExactly("IMPORTED", "SUSPENDED");

        // 解冻后给三笔交易都送新鲜信号：零新单、零成交、零持仓、现金不变
        unfreezeAccount(ctx.token(), accountPublicId);
        sendFreshSignalAndPoll(taskByPublicId(existingTaskPublicId), 300);
        sendFreshSignalAndPoll(tradeTaskRepository.findBySubscriptionId(closedLegacy.subscriptionId())
                .orElseThrow(), 300);
        sendFreshSignalAndPoll(tradeTaskRepository.findBySubscriptionId(openLegacy.subscriptionId())
                .orElseThrow(), 300);
        assertThat(ordersOfAccount(account.getId())).isEmpty();
        assertThat(fillsOfAccount(account.getId())).isEmpty();
        assertThat(positionsOfAccount(account.getId())).isEmpty();
        assertThat(accountByPublicId(accountPublicId).getCash()).isEqualByComparingTo("10000");

        System.out.println("R11 f audit=" + auditDetail
                + " tasks=" + tradeTaskRepository.findByAccountId(account.getId()).size()
                + " existing(pause=" + taskByPublicId(existingTaskPublicId).getSuspendedReason() + ")"
                + " closed(enabled=" + closedAfterFreeze.isEnabled()
                + ",pause=" + closedAfterFreeze.getSuspendedReason()
                + ",events=" + eventsByIdAsc(closedAfterFreeze.getId()) + ")"
                + " imported(pause=" + importedTask.getSuspendedReason()
                + ",events=" + eventsByIdAsc(importedTask.getId()) + ")"
                + " orders=" + ordersOfAccount(account.getId()).size());
    }

    // ------------------------------------------------------------------
    // r11g：兼容与隔离（另一账户未冻结存量订阅 / 已开启交易 / 资金桶与配置归属）

    @Test
    void r11g_otherAccountAndNeverFrozenLegacyUnaffected() throws Exception {
        UserContext ctx = newUser();
        String accountA = createAccount(ctx.token(), "R11g冻结账户", "10000");
        String accountB = createAccount(ctx.token(), "R11g未冻结账户", "10000");
        Account accountAEntity = accountByPublicId(accountA);
        Account accountBEntity = accountByPublicId(accountB);

        // 未冻结账户 B：一条从未打开列表的存量订阅 + 一笔开启中的交易
        String symbolB1 = seedInstrument("R11GB1");
        LegacyFixture legacyB = setUpLegacySubscription(ctx, accountB, symbolB1, "5m");
        String symbolB2 = seedInstrument("R11GB2");
        String enabledBPublicId = createEnabledTask(ctx, accountB, symbolB2, "1000", "AUTO");
        StrategySubscription legacyBSubBefore = subscriptionById(legacyB.subscriptionId());
        Map<String, Object> legacyBExecutionBefore = new LinkedHashMap<>(legacyBSubBefore.getExecutionJson());
        TradeTask enabledBBefore = taskByPublicId(enabledBPublicId);
        Long enabledBAllocationBefore = enabledBBefore.getAllocationId();
        List<String> enabledBEventsBefore = eventsByIdAsc(enabledBBefore.getId());
        String enabledBModeBefore = executionModeOf(enabledBBefore);

        // 冻结账户 A：其存量订阅进入暂停集合
        String symbolA = seedInstrument("R11GA");
        LegacyFixture legacyA = setUpLegacySubscription(ctx, accountA, symbolA, "5m");
        freezeAccount(ctx.token(), accountA);

        // 账户 A：导入为暂停，资金桶归属不变且未新建桶
        Account frozenA = accountByPublicId(accountA);
        TradeTask importedA = tradeTaskRepository.findBySubscriptionId(legacyA.subscriptionId()).orElseThrow();
        assertThat(frozenA.getStatus()).isEqualTo("FROZEN");
        assertThat(importedA.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
        assertThat(eventsByIdAsc(importedA.getId())).containsExactly("IMPORTED", "SUSPENDED");
        assertThat(importedA.getAllocationId()).isEqualTo(legacyA.allocationId());
        assertThat(importedA.getAmount()).isEqualByComparingTo("1000");
        assertThat(importedA.getExecutionMode()).isEqualTo(TradeTask.MODE_AUTO);
        StrategyAllocation allocationA = allocationRepository.findById(legacyA.allocationId()).orElseThrow();
        assertThat(allocationA.getAccountId()).isEqualTo(accountAEntity.getId());
        assertThat(allocationA.getStrategyId()).isEqualTo(legacyA.strategyId());
        assertThat(allocationA.getAllocatedAmount()).isEqualByComparingTo("1000");
        assertThat(allocationA.getStatus()).isEqualTo(StrategyAllocation.STATUS_ACTIVE);
        assertThat(allocationRepository.findByAccountIdOrderByCreatedAtAsc(accountAEntity.getId())).hasSize(1);
        assertThat(executionField(subscriptionById(legacyA.subscriptionId()), "allocationPublicId"))
                .isEqualTo(legacyA.allocationPublicId());

        // 账户 B：保持 ACTIVE；其存量订阅未被冻结事务导入、配置未改；已开启交易仍 RUNNING 无暂停原因
        assertThat(accountByPublicId(accountB).getStatus()).isEqualTo("ACTIVE");
        StrategySubscription legacyBSubAfter = subscriptionById(legacyB.subscriptionId());
        assertThat(legacyBSubAfter.getStatus()).isEqualTo("ACTIVE");
        assertThat(legacyBSubAfter.getExecutionJson()).isEqualTo(legacyBExecutionBefore);
        assertThat(executionField(legacyBSubAfter, "allocationPublicId"))
                .isEqualTo(legacyB.allocationPublicId());
        assertThat(tradeTaskRepository.findBySubscriptionId(legacyB.subscriptionId())).isEmpty();

        TradeTask enabledBAfter = taskByPublicId(enabledBPublicId);
        assertThat(enabledBAfter.isEnabled()).isTrue();
        assertThat(enabledBAfter.getSuspendedReason()).isNull();
        assertThat(eventsByIdAsc(enabledBAfter.getId())).isEqualTo(enabledBEventsBefore);
        assertThat(enabledBAfter.getAllocationId()).isEqualTo(enabledBAllocationBefore);
        assertThat(executionModeOf(enabledBAfter)).isEqualTo(enabledBModeBefore);
        assertThat(taskViewStatus(ctx.token(), enabledBPublicId)).isEqualTo("RUNNING");
        assertThat(paperAuditRepository
                .findByUserIdAndAccountPublicId(ctx.userId(), UUID.fromString(accountB),
                        PageRequest.of(0, 50, Sort.by(Sort.Direction.DESC, "id")))
                .getContent().stream().noneMatch(audit -> "FREEZE".equals(audit.getAction()))).isTrue();

        StrategyAllocation allocationB = allocationRepository.findById(legacyB.allocationId()).orElseThrow();
        assertThat(allocationB.getAccountId()).isEqualTo(accountBEntity.getId());
        assertThat(allocationB.getStrategyId()).isEqualTo(legacyB.strategyId());
        assertThat(allocationB.getAllocatedAmount()).isEqualByComparingTo("1000");
        assertThat(allocationB.getStatus()).isEqualTo(StrategyAllocation.STATUS_ACTIVE);
        assertThat(enabledBAfter.getAllocationId()).isNotNull();
        assertThat(allocationRepository.findById(enabledBAfter.getAllocationId()).orElseThrow().getAccountId())
                .isEqualTo(accountBEntity.getId());

        System.out.println("R11 g accountA=" + frozenA.getStatus()
                + " accountB=" + accountByPublicId(accountB).getStatus()
                + " legacyBSub=" + legacyBSubAfter.getStatus()
                + " legacyBTasks=" + (tradeTaskRepository.findBySubscriptionId(legacyB.subscriptionId()).isPresent() ? 1 : 0)
                + " enabledB(view=" + taskViewStatus(ctx.token(), enabledBPublicId)
                + ",pause=" + enabledBAfter.getSuspendedReason() + ")"
                + " A(alloc=" + importedA.getAllocationId() + ",amount=" + importedA.getAmount() + ")");
    }

    // ------------------------------------------------------------------
    // r11h：并发首次列表请求只产生一个交易、无重复日志、每次都取账户锁

    @Test
    void r11h_concurrentListRequestsCreateOneTaskWithoutDuplicateLogs() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R11H");
        String accountPublicId = createAccount(ctx.token(), "R11h并发列表", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);
        freezeAccount(ctx.token(), accountPublicId);
        TradeTask imported = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId()).orElseThrow();
        String importedPublicId = imported.getPublicId().toString();

        // 冻结期间 4 个并发列表请求：幂等、无重复日志、每请求都取账户锁
        Mockito.clearInvocations(accountMembershipLock);
        List<MvcResult> duringFreeze = concurrentLists(ctx, 4);
        for (MvcResult result : duringFreeze) {
            assertThat(result.getResponse().getStatus()).isEqualTo(200);
            JsonNode items = body(result).get("items");
            assertThat(items.size()).isEqualTo(1);
            assertThat(items.get(0).get("publicId").asString()).isEqualTo(importedPublicId);
            assertThat(items.get(0).get("status").asString()).isEqualTo("PAUSED");
            assertThat(items.get(0).get("pauseReason").asString()).isEqualTo("ACCOUNT_FROZEN");
        }
        Mockito.verify(accountMembershipLock, Mockito.times(4)).lock(account.getId());
        assertThat(tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId())).isPresent();
        assertThat(tradeTaskRepository.findByUserId(ctx.userId())).hasSize(1);
        assertThat(taskLogCount(imported.getId())).isEqualTo(2);
        assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED", "SUSPENDED");

        // 解冻后再来 4 个并发列表请求：仍是同一个暂停交易，日志不重复，且每个请求仍取账户锁
        unfreezeAccount(ctx.token(), accountPublicId);
        Mockito.clearInvocations(accountMembershipLock);
        List<MvcResult> afterUnfreeze = concurrentLists(ctx, 4);
        for (MvcResult result : afterUnfreeze) {
            assertThat(result.getResponse().getStatus()).isEqualTo(200);
            JsonNode items = body(result).get("items");
            assertThat(items.size()).isEqualTo(1);
            assertThat(items.get(0).get("publicId").asString()).isEqualTo(importedPublicId);
            assertThat(items.get(0).get("status").asString()).isEqualTo("PAUSED");
            assertThat(items.get(0).get("pauseReason").asString()).isEqualTo("ACCOUNT_FROZEN");
        }
        Mockito.verify(accountMembershipLock, Mockito.times(4)).lock(account.getId());
        assertThat(tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId())).isPresent();
        assertThat(tradeTaskRepository.findByUserId(ctx.userId())).hasSize(1);
        Integer importedLogRows = jdbcTemplate.queryForObject(
                "select count(*) from trade_task_logs where trade_task_id = ? and event = 'IMPORTED'",
                Integer.class, imported.getId());
        assertThat(importedLogRows).isEqualTo(1);
        assertThat(taskLogCount(imported.getId())).isEqualTo(2);
        assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED", "SUSPENDED");

        sendFreshSignalAndPoll(taskByPublicId(importedPublicId), 300);
        assertThat(ordersOfAccount(account.getId())).isEmpty();
        assertThat(fillsOfAccount(account.getId())).isEmpty();

        System.out.println("R11 h duringFreeze=" + duringFreeze.size()
                + " afterUnfreeze=" + afterUnfreeze.size()
                + " tasks=" + tradeTaskRepository.findByUserId(ctx.userId()).size()
                + " importedLogRows=" + importedLogRows
                + " events=" + eventsByIdAsc(imported.getId())
                + " orders=" + ordersOfAccount(account.getId()).size());
    }

    // ------------------------------------------------------------------
    // r11i：旧入口冻结期间拒绝置为运行态

    @Test
    void r11i_oldEntryRejectsRunningConfigWhileFrozen() throws Exception {
        UserContext ctx = newUser();
        String accountFrozen = createAccount(ctx.token(), "R11i冻结账户", "10000");
        String accountUnfrozen = createAccount(ctx.token(), "R11i未冻结账户", "10000");

        SubscriptionFixture subA = createSubscriptionFixture(ctx, seedInstrument("R11IA"), "5m");
        SubscriptionFixture subB = createSubscriptionFixture(ctx, seedInstrument("R11IB"), "5m");
        SubscriptionFixture subPaused = createSubscriptionFixture(ctx, seedInstrument("R11IP"), "5m");
        SubscriptionFixture subUnbound = createSubscriptionFixture(ctx, seedInstrument("R11IU"), "5m");

        // 冻结前绑定（账户 ACTIVE）
        assertThat(patchSubscription(ctx.token(), subA.subscriptionPublicId(),
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountFrozen + "\"}")
                .getResponse().getStatus()).isEqualTo(200);
        assertThat(patchSubscription(ctx.token(), subB.subscriptionPublicId(),
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountFrozen + "\"}")
                .getResponse().getStatus()).isEqualTo(200);
        assertThat(patchSubscription(ctx.token(), subPaused.subscriptionPublicId(),
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountFrozen + "\"}")
                .getResponse().getStatus()).isEqualTo(200);
        assertThat(patchSubscription(ctx.token(), subPaused.subscriptionPublicId(),
                "{\"status\":\"PAUSED\"}").getResponse().getStatus()).isEqualTo(200);
        assertThat(subscriptionById(subPaused.subscriptionId()).getStatus()).isEqualTo("PAUSED");

        freezeAccount(ctx.token(), accountFrozen);

        // 1) 冻结期间 PATCH mode=PAPER 绑定冻结账户 → 422 ACCOUNT_FROZEN
        MvcResult patchFrozen = patchSubscription(ctx.token(), subA.subscriptionPublicId(),
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountFrozen + "\"}");
        assertFrozenRejected(patchFrozen);
        assertThat(subscriptionById(subA.subscriptionId()).getStatus()).isEqualTo("ACTIVE");
        assertThat(executionField(subscriptionById(subA.subscriptionId()), "mode")).isEqualTo("PAPER");

        // 2) 冻结期间 PUT execution mode=PAPER 绑定冻结账户 → 422 ACCOUNT_FROZEN
        MvcResult putFrozen = putExecution(ctx.token(), subA.subscriptionPublicId(),
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountFrozen + "\"}");
        assertFrozenRejected(putFrozen);
        assertThat(executionField(subscriptionById(subA.subscriptionId()), "mode")).isEqualTo("PAPER");

        // 3) 冻结期间 PATCH status=ACTIVE（暂停订阅绑定冻结账户）→ 422 ACCOUNT_FROZEN
        MvcResult activateFrozen = patchSubscription(ctx.token(), subPaused.subscriptionPublicId(),
                "{\"status\":\"ACTIVE\"}");
        assertFrozenRejected(activateFrozen);
        assertThat(subscriptionById(subPaused.subscriptionId()).getStatus()).isEqualTo("PAUSED");

        // 4) 非运行状态写入仍 200：ACTIVE → PAUSED、mode=OFF
        MvcResult pauseActive = patchSubscription(ctx.token(), subB.subscriptionPublicId(),
                "{\"status\":\"PAUSED\"}");
        assertThat(pauseActive.getResponse().getStatus()).isEqualTo(200);
        assertThat(body(pauseActive).get("status").asString()).isEqualTo("PAUSED");
        assertThat(subscriptionById(subB.subscriptionId()).getStatus()).isEqualTo("PAUSED");

        MvcResult modeOff = patchSubscription(ctx.token(), subA.subscriptionPublicId(),
                "{\"mode\":\"OFF\"}");
        assertThat(modeOff.getResponse().getStatus()).isEqualTo(200);
        assertThat(body(modeOff).get("status").asString()).isEqualTo("ACTIVE");
        assertThat(body(modeOff).get("execution").get("mode").asString()).isEqualTo("OFF");
        assertThat(executionField(subscriptionById(subA.subscriptionId()), "mode")).isEqualTo("OFF");

        // 5) 绑定到另一未冻结账户仍 200（原未绑定订阅仍为 ACTIVE + OFF）
        MvcResult bindOther = patchSubscription(ctx.token(), subUnbound.subscriptionPublicId(),
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountUnfrozen + "\"}");
        assertThat(bindOther.getResponse().getStatus()).isEqualTo(200);
        assertThat(body(bindOther).get("status").asString()).isEqualTo("ACTIVE");
        assertThat(body(bindOther).get("execution").get("mode").asString()).isEqualTo("PAPER");
        assertThat(body(bindOther).get("execution").get("accountPublicId").asString())
                .isEqualTo(accountUnfrozen);
        StrategySubscription boundOther = subscriptionById(subUnbound.subscriptionId());
        assertThat(boundOther.getStatus()).isEqualTo("ACTIVE");
        assertThat(executionField(boundOther, "accountPublicId")).isEqualTo(accountUnfrozen);
        assertThat(tradeTaskRepository.findBySubscriptionId(subUnbound.subscriptionId())).isEmpty();

        // 解冻后原请求 200
        unfreezeAccount(ctx.token(), accountFrozen);
        MvcResult patchAfter = patchSubscription(ctx.token(), subA.subscriptionPublicId(),
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountFrozen + "\"}");
        assertThat(patchAfter.getResponse().getStatus()).isEqualTo(200);
        assertThat(body(patchAfter).get("status").asString()).isEqualTo("ACTIVE");
        assertThat(body(patchAfter).get("execution").get("mode").asString()).isEqualTo("PAPER");
        assertThat(body(patchAfter).get("execution").get("accountPublicId").asString())
                .isEqualTo(accountFrozen);

        MvcResult putAfter = putExecution(ctx.token(), subA.subscriptionPublicId(),
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountFrozen + "\"}");
        assertThat(putAfter.getResponse().getStatus()).isEqualTo(200);
        assertThat(body(putAfter).get("execution").get("mode").asString()).isEqualTo("PAPER");

        MvcResult activateAfter = patchSubscription(ctx.token(), subPaused.subscriptionPublicId(),
                "{\"status\":\"ACTIVE\"}");
        assertThat(activateAfter.getResponse().getStatus()).isEqualTo(200);
        assertThat(body(activateAfter).get("status").asString()).isEqualTo("ACTIVE");
        assertThat(subscriptionById(subPaused.subscriptionId()).getStatus()).isEqualTo("ACTIVE");

        System.out.println("R11 i frozenPatch=" + patchFrozen.getResponse().getStatus()
                + " frozenPut=" + putFrozen.getResponse().getStatus()
                + " frozenActivate=" + activateFrozen.getResponse().getStatus()
                + " pauseStatus=" + pauseActive.getResponse().getStatus()
                + " modeOff=" + modeOff.getResponse().getStatus()
                + " bindOther=" + bindOther.getResponse().getStatus()
                + " afterUnfreeze(patch=" + patchAfter.getResponse().getStatus()
                + ",put=" + putAfter.getResponse().getStatus()
                + ",activate=" + activateAfter.getResponse().getStatus() + ")");
    }

    // ------------------------------------------------------------------
    // r11j：旧入口写入与冻结按账户咨询锁串行（正反两个方向）

    @Test
    void r11j_oldEntryHoldsLockThenFreezeImportsPaused() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R11J1");
        String accountPublicId = createAccount(ctx.token(), "R11j旧写先行", "10000");
        Account account = accountByPublicId(accountPublicId);
        seedCandle(symbol, "5m", Instant.now().minusSeconds(86400), 100);
        String strategyPublicId = seedStrategy(ctx.userId(), symbol, "5m");
        String allocationPublicId = createAllocation(ctx.token(), accountPublicId, strategyPublicId, "1000");
        String subscriptionPublicId = createSubscription(ctx.token(), strategyPublicId, symbol, "5m");
        assertThat(putExecutionMode(ctx.token(), accountPublicId, "AUTO").getResponse().getStatus())
                .isEqualTo(200);
        StrategySubscription initialSubscription = subscriptionById(
                subscriptionRepository.findByPublicId(UUID.fromString(subscriptionPublicId))
                        .orElseThrow().getId());
        assertThat(initialSubscription.getStatus()).isEqualTo("ACTIVE");
        assertThat(executionField(initialSubscription, "mode")).isEqualTo("OFF");
        Long allocationId = allocationRepository
                .findByPublicIdAndUserId(UUID.fromString(allocationPublicId), ctx.userId())
                .orElseThrow().getId();

        CountDownLatch oldWriteHeldLock = new CountDownLatch(1);
        CountDownLatch releaseOldWrite = new CountDownLatch(1);
        CountDownLatch freezeEnteredLock = new CountDownLatch(1);
        AtomicReference<Thread> oldWriteThread = new AtomicReference<>();
        AtomicReference<Thread> freezingThread = new AtomicReference<>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == oldWriteThread.get()) {
                call.callRealMethod();
                oldWriteHeldLock.countDown();
                if (!releaseOldWrite.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R11j old write probe timeout");
                }
                return null;
            }
            if (Thread.currentThread() == freezingThread.get()) {
                freezeEnteredLock.countDown();
            }
            call.callRealMethod();
            return null;
        }).when(accountMembershipLock).lock(Mockito.anyLong());

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> oldWriteFuture = pool.submit(() -> {
                oldWriteThread.set(Thread.currentThread());
                return patchSubscription(ctx.token(), subscriptionPublicId,
                        "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountPublicId + "\"}");
            });
            assertThat(oldWriteHeldLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R11j 旧入口写线程应已取得账户锁并暂停").isTrue();
            assertThat(oldWriteFuture.isDone()).isFalse();

            Future<MvcResult> freezeFuture = pool.submit(() -> {
                freezingThread.set(Thread.currentThread());
                return freezeRequest(ctx.token(), accountPublicId);
            });
            assertThat(freezeEnteredLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R11j 冻结线程应进入账户锁调用").isTrue();
            assertStillWaiting(freezeFuture, "R11j-freeze");
            assertThat(oldWriteFuture.isDone()).isFalse();

            releaseOldWrite.countDown();
            MvcResult oldWriteResult = oldWriteFuture.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            assertThat(oldWriteResult.getResponse().getStatus()).isEqualTo(200);
            JsonNode oldWriteBody = body(oldWriteResult);
            assertThat(oldWriteBody.get("status").asString()).isEqualTo("ACTIVE");
            assertThat(oldWriteBody.get("execution").get("mode").asString()).isEqualTo("PAPER");
            assertThat(oldWriteBody.get("execution").get("accountPublicId").asString())
                    .isEqualTo(accountPublicId);

            MvcResult freezeResult = freezeFuture.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(body(freezeResult).get("status").asString()).isEqualTo("FROZEN");
            assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");

            Long subscriptionId = subscriptionRepository.findByPublicId(UUID.fromString(subscriptionPublicId))
                    .orElseThrow().getId();
            TradeTask imported = tradeTaskRepository.findBySubscriptionId(subscriptionId)
                    .orElseThrow(() -> new AssertionError("旧写先提交后冻结应导入该订阅为暂停"));
            assertThat(imported.getOrigin()).isEqualTo(TradeTask.ORIGIN_IMPORTED);
            assertThat(imported.isEnabled()).isTrue();
            assertThat(imported.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
            assertThat(imported.getAllocationId()).isEqualTo(allocationId);
            assertThat(imported.getAmount()).isEqualByComparingTo("1000");
            assertThat(imported.getExecutionMode()).isEqualTo(TradeTask.MODE_AUTO);
            assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED", "SUSPENDED");
            String forwardAudit = latestFreezeAuditDetail(ctx, accountPublicId);
            assertThat(forwardAudit).contains("暂停交易 1 个（解冻后不自动恢复）");
            assertThat(forwardAudit).contains("其中冻结时导入存量订阅 1 个");
            assertThat(forwardAudit).doesNotContain("暂停交易 0 个");
            StrategySubscription afterFreeze = subscriptionById(subscriptionId);
            assertThat(afterFreeze.getStatus()).isEqualTo("ACTIVE");
            assertThat(executionField(afterFreeze, "mode")).isEqualTo("PAPER");
            assertThat(executionField(afterFreeze, "accountPublicId")).isEqualTo(accountPublicId);

            unfreezeAccount(ctx.token(), accountPublicId);
            sendFreshSignalAndPoll(imported, 300);
            assertThat(ordersOfTask(imported.getId())).isEmpty();
            assertThat(ordersOfAccount(account.getId())).isEmpty();
            assertThat(fillsOfAccount(account.getId())).isEmpty();
            assertThat(taskByPublicId(imported.getPublicId().toString()).getSuspendedReason())
                    .isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);

            System.out.println("R11 j forward oldWriteHTTP=" + oldWriteResult.getResponse().getStatus()
                    + " freezeHTTP=" + freezeResult.getResponse().getStatus()
                    + " account=" + accountByPublicId(accountPublicId).getStatus()
                    + " imported(pause=" + imported.getSuspendedReason()
                    + ",events=" + eventsByIdAsc(imported.getId()) + ")"
                    + " orders=" + ordersOfAccount(account.getId()).size());
        } finally {
            releaseOldWrite.countDown();
            pool.shutdownNow();
        }
    }

    @Test
    void r11j_reverseFreezeHoldsLockThenOldEntryGets422() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R11J2");
        String accountPublicId = createAccount(ctx.token(), "R11j冻结先行", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);

        CountDownLatch freezeHeldLock = new CountDownLatch(1);
        CountDownLatch releaseFreeze = new CountDownLatch(1);
        CountDownLatch oldWriteEnteredLock = new CountDownLatch(1);
        AtomicReference<Thread> freezingThread = new AtomicReference<>();
        AtomicReference<Thread> oldWriteThread = new AtomicReference<>();
        Mockito.doAnswer(call -> {
            if (Thread.currentThread() == freezingThread.get()) {
                call.callRealMethod();
                freezeHeldLock.countDown();
                if (!releaseFreeze.await(PROBE_TIMEOUT_SECONDS, TimeUnit.SECONDS)) {
                    throw new AssertionError("R11j reverse freeze probe timeout");
                }
                return null;
            }
            if (Thread.currentThread() == oldWriteThread.get()) {
                oldWriteEnteredLock.countDown();
            }
            call.callRealMethod();
            return null;
        }).when(accountMembershipLock).lock(Mockito.anyLong());

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Future<MvcResult> freezeFuture = pool.submit(() -> {
                freezingThread.set(Thread.currentThread());
                return freezeRequest(ctx.token(), accountPublicId);
            });
            assertThat(freezeHeldLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R11j 冻结线程应已取得账户锁并暂停").isTrue();
            assertThat(freezeFuture.isDone()).isFalse();

            Future<MvcResult> oldWriteFuture = pool.submit(() -> {
                oldWriteThread.set(Thread.currentThread());
                return patchSubscription(ctx.token(), legacy.subscriptionPublicId(),
                        "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountPublicId + "\"}");
            });
            assertThat(oldWriteEnteredLock.await(AWAIT_SECONDS, TimeUnit.SECONDS))
                    .as("R11j 旧入口写线程应进入账户锁调用").isTrue();
            assertStillWaiting(oldWriteFuture, "R11j-reverse-old-write");

            releaseFreeze.countDown();
            MvcResult freezeResult = freezeFuture.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            assertThat(freezeResult.getResponse().getStatus()).isEqualTo(200);
            assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");

            MvcResult oldWriteResult = oldWriteFuture.get(AWAIT_SECONDS, TimeUnit.SECONDS);
            assertFrozenRejected(oldWriteResult);

            TradeTask imported = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId())
                    .orElseThrow(() -> new AssertionError("冻结应导入该存量订阅为暂停"));
            assertThat(imported.isEnabled()).isTrue();
            assertThat(imported.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
            assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED", "SUSPENDED");
            StrategySubscription subscriptionAfter = subscriptionById(legacy.subscriptionId());
            assertThat(subscriptionAfter.getStatus()).isEqualTo("ACTIVE");
            assertThat(executionField(subscriptionAfter, "mode")).isEqualTo("PAPER");
            assertThat(executionField(subscriptionAfter, "accountPublicId")).isEqualTo(accountPublicId);
            assertThat(executionField(subscriptionAfter, "allocationPublicId"))
                    .isEqualTo(legacy.allocationPublicId());

            System.out.println("R11 j reverse freezeHTTP=" + freezeResult.getResponse().getStatus()
                    + " oldWriteHTTP=" + oldWriteResult.getResponse().getStatus()
                    + " account=" + accountByPublicId(accountPublicId).getStatus()
                    + " imported(pause=" + imported.getSuspendedReason()
                    + ",events=" + eventsByIdAsc(imported.getId()) + ")");
        } finally {
            releaseFreeze.countDown();
            pool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // r11k：冻结导入期间异常 → 整笔冻结回滚（全有或全无）

    @Test
    void r11k_importFailureRollsBackWholeFreeze() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R11K");
        String accountPublicId = createAccount(ctx.token(), "R11k冻结回滚", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);
        String triggerName = "r11k_fail_trade_insert";
        String functionName = "r11k_fail_trade_insert_fn";

        jdbcTemplate.execute("drop trigger if exists " + triggerName + " on trade_tasks");
        jdbcTemplate.execute("drop function if exists " + functionName + "()");
        jdbcTemplate.execute("create function " + functionName
                + "() returns trigger language plpgsql as $$ begin raise exception 'r11k injected import failure'; return new; end; $$");
        jdbcTemplate.execute("create trigger " + triggerName
                + " before insert on trade_tasks for each row when (new.account_id = "
                + account.getId() + ") execute function " + functionName + "()");
        Throwable failure = null;
        MvcResult freezeResult = null;
        try {
            try {
                freezeResult = freezeRequest(ctx.token(), accountPublicId);
            } catch (Throwable ex) {
                failure = ex;
            }
        } finally {
            jdbcTemplate.execute("drop trigger if exists " + triggerName + " on trade_tasks");
            jdbcTemplate.execute("drop function if exists " + functionName + "()");
        }
        assertThat(failure != null
                || (freezeResult != null && freezeResult.getResponse().getStatus() >= 500))
                .as("冻结导入抛异常时冻结请求必须失败").isTrue();

        // 整笔冻结回滚：账户仍 ACTIVE、无交易 / 日志 / FREEZE 审计、订阅配置不变
        assertThat(jdbcTemplate.queryForObject(
                "select status from accounts where id = ?", String.class, account.getId()))
                .isEqualTo("ACTIVE");
        assertThat(jdbcTemplate.queryForObject(
                "select count(*) from trade_tasks where user_id = ?", Integer.class, ctx.userId()))
                .isZero();
        assertThat(jdbcTemplate.queryForObject(
                "select count(*) from trade_task_logs where user_id = ?", Integer.class, ctx.userId()))
                .isZero();
        assertThat(jdbcTemplate.queryForObject(
                "select count(*) from paper_audits where user_id = ? and account_public_id = ? and action = 'FREEZE'",
                Integer.class, ctx.userId(), UUID.fromString(accountPublicId))).isZero();
        StrategySubscription subscriptionAfterRollback = subscriptionById(legacy.subscriptionId());
        assertThat(subscriptionAfterRollback.getStatus()).isEqualTo("ACTIVE");
        assertThat(executionField(subscriptionAfterRollback, "mode")).isEqualTo("PAPER");
        assertThat(tradeTaskRepository.findByUserId(ctx.userId())).isEmpty();

        // 移除故障注入后正常冻结成功并导入为暂停
        freezeAccount(ctx.token(), accountPublicId);
        TradeTask imported = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId())
                .orElseThrow(() -> new AssertionError("重试冻结应导入该存量订阅"));
        assertThat(imported.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
        assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED", "SUSPENDED");
        assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");

        System.out.println("R11 k failed=" + (failure != null || (freezeResult != null
                        && freezeResult.getResponse().getStatus() >= 500))
                + " statusAfterFailure=ACTIVE tasks=0 logs=0 audits=0"
                + " retryFreeze=200 imported(pause=" + imported.getSuspendedReason()
                + ",events=" + eventsByIdAsc(imported.getId()) + ")");
    }

    // ------------------------------------------------------------------
    // r11l：冻结导入期间唯一键冲突 → 409 CONFLICT 并整笔冻结回滚

    @Test
    void r11l_uniqueConflictDuringFreezeReturns409AndRollsBack() throws Exception {
        UserContext ctx = newUser();
        String symbol = seedInstrument("R11L");
        String accountPublicId = createAccount(ctx.token(), "R11l唯一键冲突", "10000");
        LegacyFixture legacy = setUpLegacySubscription(ctx, accountPublicId, symbol, "5m");
        Account account = accountByPublicId(accountPublicId);
        String triggerName = "r11l_unique_trade_insert";
        String functionName = "r11l_unique_trade_insert_fn";

        jdbcTemplate.execute("drop trigger if exists " + triggerName + " on trade_tasks");
        jdbcTemplate.execute("drop function if exists " + functionName + "()");
        jdbcTemplate.execute("create function " + functionName
                + "() returns trigger language plpgsql as $$ begin raise exception 'duplicate key value violates unique constraint' using errcode = '23505'; end; $$");
        jdbcTemplate.execute("create trigger " + triggerName
                + " before insert on trade_tasks for each row when (new.account_id = "
                + account.getId() + ") execute function " + functionName + "()");
        MvcResult freezeResult;
        try {
            freezeResult = freezeRequest(ctx.token(), accountPublicId);
        } finally {
            jdbcTemplate.execute("drop trigger if exists " + triggerName + " on trade_tasks");
            jdbcTemplate.execute("drop function if exists " + functionName + "()");
        }
        assertThat(freezeResult.getResponse().getStatus()).isEqualTo(409);
        JsonNode conflictBody = body(freezeResult);
        assertThat(conflictBody.get("code").asString()).isEqualTo("CONFLICT");
        assertThat(conflictBody.get("message").asString())
                .isEqualTo("交易正在被并发创建，请刷新后重试冻结");
        assertThat(conflictBody.get("messageZh").asString())
                .isEqualTo("交易正在被并发创建，请刷新后重试冻结");

        // 整笔冻结回滚：账户仍 ACTIVE、无交易 / 日志 / FREEZE 审计、订阅配置不变
        assertThat(jdbcTemplate.queryForObject(
                "select status from accounts where id = ?", String.class, account.getId()))
                .isEqualTo("ACTIVE");
        assertThat(jdbcTemplate.queryForObject(
                "select count(*) from trade_tasks where user_id = ?", Integer.class, ctx.userId()))
                .isZero();
        assertThat(jdbcTemplate.queryForObject(
                "select count(*) from trade_task_logs where user_id = ?", Integer.class, ctx.userId()))
                .isZero();
        assertThat(jdbcTemplate.queryForObject(
                "select count(*) from paper_audits where user_id = ? and account_public_id = ? and action = 'FREEZE'",
                Integer.class, ctx.userId(), UUID.fromString(accountPublicId))).isZero();
        StrategySubscription subscriptionAfterRollback = subscriptionById(legacy.subscriptionId());
        assertThat(subscriptionAfterRollback.getStatus()).isEqualTo("ACTIVE");
        assertThat(executionField(subscriptionAfterRollback, "mode")).isEqualTo("PAPER");
        assertThat(tradeTaskRepository.findByUserId(ctx.userId())).isEmpty();

        // 移除注入后重试冻结成功并导入为暂停
        freezeAccount(ctx.token(), accountPublicId);
        TradeTask imported = tradeTaskRepository.findBySubscriptionId(legacy.subscriptionId())
                .orElseThrow(() -> new AssertionError("重试冻结应导入该存量订阅"));
        assertThat(imported.getSuspendedReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
        assertThat(eventsByIdAsc(imported.getId())).containsExactly("IMPORTED", "SUSPENDED");
        assertThat(accountByPublicId(accountPublicId).getStatus()).isEqualTo("FROZEN");
        String audit = latestFreezeAuditDetail(ctx, accountPublicId);
        assertThat(audit).contains("暂停交易 1 个（解冻后不自动恢复）");
        assertThat(audit).contains("其中冻结时导入存量订阅 1 个");

        System.out.println("R11 l freezeHTTP=409 message=" + conflictBody.get("message").asString()
                + " statusAfterFailure=ACTIVE tasks=0 logs=0 audits=0"
                + " retryFreeze=200 imported(pause=" + imported.getSuspendedReason()
                + ",events=" + eventsByIdAsc(imported.getId()) + ")"
                + " audit=" + audit);
    }

    // ------------------------------------------------------------------
    // 夹具与请求帮助方法（沿用 r10 口径；新增资金桶绑定与成交帮助）

    private record UserContext(String email, String token, Long userId) {
    }

    private record LegacyFixture(
            Long strategyId,
            String strategyPublicId,
            Long subscriptionId,
            String subscriptionPublicId,
            Long allocationId,
            String allocationPublicId) {
    }

    private record SubscriptionFixture(
            Long strategyId,
            String strategyPublicId,
            Long subscriptionId,
            String subscriptionPublicId) {
    }

    private UserContext newUser() throws Exception {
        String email = "r11-freeze-legacy-" + System.nanoTime() + "@tradepulse.local";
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
                "R11 冻结存量导入测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private String seedStrategy(Long userId, String instrumentId, String interval) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "r11-freeze-legacy-" + UUID.randomUUID(), "CRYPTO",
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

    private String createAllocation(
            String token, String accountPublicId, String strategyPublicId, String amount)
            throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/strategy-allocations")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId
                                + "\",\"strategyPublicId\":\"" + strategyPublicId
                                + "\",\"allocatedAmount\":\"" + amount + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private String createSubscription(
            String token, String strategyPublicId, String symbol, String interval) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/strategy-subscriptions")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"strategyPublicId\":\"" + strategyPublicId
                                + "\",\"instrumentId\":\"" + symbol
                                + "\",\"interval\":\"" + interval + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private SubscriptionFixture createSubscriptionFixture(
            UserContext ctx, String symbol, String interval) throws Exception {
        seedCandle(symbol, interval, Instant.now().minusSeconds(86400), 100);
        String strategyPublicId = seedStrategy(ctx.userId(), symbol, interval);
        String subscriptionPublicId = createSubscription(ctx.token(), strategyPublicId, symbol, interval);
        Strategy strategy = strategyRepository.findByPublicId(UUID.fromString(strategyPublicId)).orElseThrow();
        StrategySubscription subscription =
                subscriptionRepository.findByPublicId(UUID.fromString(subscriptionPublicId)).orElseThrow();
        return new SubscriptionFixture(
                strategy.getId(), strategyPublicId, subscription.getId(), subscriptionPublicId);
    }

    /**
     * 存量订阅搭法：现金 10000 → 资金桶 1000 → 订阅 → PATCH PAPER 绑定账户 →
     * PUT execution 绑定资金桶 → PUT 执行模式 AUTO（已确认风险）；标的 K 线与策略用 5m。
     */
    private LegacyFixture setUpLegacySubscription(
            UserContext ctx, String accountPublicId, String symbol, String interval) throws Exception {
        seedCandle(symbol, interval, Instant.now().minusSeconds(86400), 100);
        String strategyPublicId = seedStrategy(ctx.userId(), symbol, interval);
        String allocationPublicId = createAllocation(ctx.token(), accountPublicId, strategyPublicId, "1000");
        String subscriptionPublicId = createSubscription(ctx.token(), strategyPublicId, symbol, interval);
        MvcResult patched = patchSubscription(ctx.token(), subscriptionPublicId,
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountPublicId + "\"}");
        assertThat(patched.getResponse().getStatus()).isEqualTo(200);
        MvcResult bound = putExecution(ctx.token(), subscriptionPublicId,
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountPublicId
                        + "\",\"allocationPublicId\":\"" + allocationPublicId + "\"}");
        assertThat(bound.getResponse().getStatus()).isEqualTo(200);
        assertThat(putExecutionMode(ctx.token(), accountPublicId, "AUTO").getResponse().getStatus())
                .isEqualTo(200);
        Strategy strategy = strategyRepository.findByPublicId(UUID.fromString(strategyPublicId)).orElseThrow();
        StrategySubscription subscription =
                subscriptionRepository.findByPublicId(UUID.fromString(subscriptionPublicId)).orElseThrow();
        StrategyAllocation allocation = allocationRepository
                .findByPublicIdAndUserId(UUID.fromString(allocationPublicId), ctx.userId()).orElseThrow();
        return new LegacyFixture(strategy.getId(), strategyPublicId, subscription.getId(),
                subscriptionPublicId, allocation.getId(), allocationPublicId);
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
        assertThat(body(result).get("ok").asBoolean()).isTrue();
    }

    private void disableTaskDefault(String token, String taskPublicId) throws Exception {
        MvcResult result = disableRequest(token, taskPublicId);
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
    }

    private void freezeAccount(String token, String accountPublicId) throws Exception {
        MvcResult result = freezeRequest(token, accountPublicId);
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        assertThat(body(result).get("status").asString()).isEqualTo("FROZEN");
    }

    private void unfreezeAccount(String token, String accountPublicId) throws Exception {
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/unfreeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andExpect(status().isOk());
    }

    private MvcResult listTradeTasks(UserContext ctx) throws Exception {
        return mockMvc.perform(get("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andReturn();
    }

    private List<MvcResult> concurrentLists(UserContext ctx, int count) throws Exception {
        ExecutorService pool = Executors.newFixedThreadPool(count);
        CountDownLatch start = new CountDownLatch(1);
        try {
            List<Future<MvcResult>> futures = new ArrayList<>();
            for (int i = 0; i < count; i++) {
                futures.add(pool.submit(() -> {
                    start.await();
                    return listTradeTasks(ctx);
                }));
            }
            start.countDown();
            List<MvcResult> results = new ArrayList<>();
            for (Future<MvcResult> future : futures) {
                results.add(future.get(AWAIT_SECONDS, TimeUnit.SECONDS));
            }
            return results;
        } finally {
            pool.shutdownNow();
        }
    }

    private MvcResult patchSubscription(String token, String publicId, String json) throws Exception {
        return mockMvc.perform(patch("/api/v1/strategy-subscriptions/" + publicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(json))
                .andReturn();
    }

    private MvcResult putExecution(String token, String publicId, String json) throws Exception {
        return mockMvc.perform(put("/api/v1/strategy-subscriptions/" + publicId + "/execution")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(json))
                .andReturn();
    }

    private MvcResult putExecutionMode(String token, String accountPublicId, String mode)
            throws Exception {
        return mockMvc.perform(put("/api/v1/execution-modes")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId
                                + "\",\"mode\":\"" + mode + "\",\"acknowledgedRisk\":true}"))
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
                        .content("{\"reason\":\"r11冻结\",\"cancelOpenOrders\":true}"))
                .andReturn();
    }

    private void assertFrozenRejected(MvcResult result) throws Exception {
        assertThat(result.getResponse().getStatus()).isEqualTo(422);
        JsonNode body = body(result);
        assertThat(body.get("code").asString()).isEqualTo("VALIDATION_ERROR");
        assertThat(body.get("message").asString()).isEqualTo("ACCOUNT_FROZEN");
        assertThat(body.get("messageZh").asString())
                .isEqualTo("账户已冻结，暂不能开启自动交易，请先解冻账户");
        assertThat(result.getResponse().getContentAsString(StandardCharsets.UTF_8))
                .contains("ACCOUNT_FROZEN");
    }

    private String taskViewStatus(String token, String taskPublicId) throws Exception {
        MvcResult result = mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andReturn();
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        return body(result).get("status").asString();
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

    private StrategySubscription subscriptionById(Long id) {
        return subscriptionRepository.findById(id)
                .orElseThrow(() -> new AssertionError("订阅不存在: " + id));
    }

    private static String executionField(StrategySubscription subscription, String key) {
        Map<String, Object> execution = subscription.getExecutionJson();
        if (execution == null) {
            return null;
        }
        Object value = execution.get(key);
        return value == null ? null : String.valueOf(value);
    }

    private List<Order> ordersOfTask(Long taskId) {
        return orderRepository.findByTradeTaskId(taskId);
    }

    private List<Order> ordersOfAccount(Long accountId) {
        return orderRepository.findByAccountIdOrderByCreatedAtDesc(accountId);
    }

    private List<Fill> fillsOfTask(Long taskId) {
        List<Long> orderIds = ordersOfTask(taskId).stream().map(Order::getId).toList();
        return orderIds.isEmpty() ? List.of() : fillRepository.findByOrderIdIn(orderIds);
    }

    private List<Fill> fillsOfAccount(Long accountId) {
        List<Long> orderIds = ordersOfAccount(accountId).stream().map(Order::getId).toList();
        return orderIds.isEmpty() ? List.of() : fillRepository.findByOrderIdIn(orderIds);
    }

    private List<Position> positionsOfAccount(Long accountId) {
        return positionRepository.findByAccountIdOrderByInstrumentIdAsc(accountId);
    }

    /** 运行日志按 id 升序（同事务内日志时间可能相同，按 id 才是确定的事件顺序）。 */
    private List<String> eventsByIdAsc(Long taskId) {
        return tradeTaskLogRepository.findByTradeTaskIdIn(List.of(taskId)).stream()
                .sorted(Comparator.comparing(TradeTaskLog::getId))
                .map(TradeTaskLog::getEvent)
                .toList();
    }

    private int taskLogCount(Long taskId) {
        Integer count = jdbcTemplate.queryForObject(
                "select count(*) from trade_task_logs where trade_task_id = ?",
                Integer.class, taskId);
        return count == null ? 0 : count;
    }

    private List<PositionPlan> plansOfTask(Long taskId) {
        return planRepository.findByTradeTaskId(
                        taskId, PageRequest.of(0, 20, Sort.by(Sort.Direction.DESC, "createdAt", "id")))
                .getContent();
    }

    private String subscriptionStatusOf(TradeTask task) {
        return subscriptionById(task.getSubscriptionId()).getStatus();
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
        saveFreshSignal(task, barOpenOffsetSeconds);
        poller.pollOnce();
    }

    private Signal saveFreshSignal(TradeTask task, long barOpenOffsetSeconds) {
        freshCursorAtHead();
        Instant barOpen = Instant.now().minusSeconds(barOpenOffsetSeconds);
        seedCandle(task.getInstrumentId(), task.getBarInterval(), barOpen, 100);
        return signalRepository.save(new Signal(
                task.getStrategyId(), null, task.getSubscriptionId(),
                task.getInstrumentId(), task.getBarInterval(), "BUY", BigDecimal.ONE, barOpen,
                Map.of("stop", "93", "target", "121"),
                "r11-freeze-legacy-import-test", Instant.now()));
    }

    private void freshCursorAtHead() {
        long maxId = signalRepository.findFirstByOrderByIdDesc().map(Signal::getId).orElse(0L);
        ExecutionTaskCursor cursor = cursorRepository.findById(CURSOR_NAME)
                .orElseGet(() -> ExecutionTaskCursor.of(CURSOR_NAME, 0L));
        cursor.advance(maxId);
        cursorRepository.save(cursor);
    }

    private void resetCursorBefore(long signalId) {
        ExecutionTaskCursor cursor = cursorRepository.findById(CURSOR_NAME).orElseThrow();
        cursor.setLastId(Math.max(0L, signalId - 1));
        cursorRepository.save(cursor);
    }

    private String jsonField(MvcResult result, String field) throws Exception {
        JsonNode value = body(result).get(field);
        if (value == null || value.isNull()) {
            throw new IllegalStateException("Field not found: " + field
                    + " in " + result.getResponse().getContentAsString(StandardCharsets.UTF_8));
        }
        return value.asString();
    }

    private JsonNode body(MvcResult result) throws Exception {
        return jsonMapper.readTree(result.getResponse().getContentAsString(StandardCharsets.UTF_8));
    }

    private static BigDecimal decimal(JsonNode node) {
        if (node == null || node.isNull()) {
            return null;
        }
        return node.isString() ? new BigDecimal(node.asString()) : node.decimalValue();
    }

    // ------------------------------------------------------------------
    // r11d2 成交帮助：真实 Python 执行引擎（无可用解释器时该用例跳过，不做手写落库）

    private Path locateRepoRoot() {
        Path current = Paths.get(System.getProperty("user.dir")).toAbsolutePath();
        while (current != null) {
            if (Files.isDirectory(current.resolve("runtime/python"))
                    && Files.isDirectory(current.resolve("tradepulse-bootstrap"))) {
                return current;
            }
            current = current.getParent();
        }
        return Paths.get("/root/workspace/projects/trade-pulse");
    }

    private Path locatePython(Path repoRoot) {
        String override = System.getenv("PAPER_ENGINE_PYTHON");
        if (override != null && !override.isBlank()) {
            Path candidate = Paths.get(override.trim());
            if (Files.isExecutable(candidate)) {
                return candidate;
            }
        }
        Path local = repoRoot.resolve("runtime/python/.venv/bin/python");
        return Files.isExecutable(local) ? local : null;
    }

    private String postgresDsn() throws Exception {
        String jdbcUrl;
        String user;
        try (Connection connection = jdbcTemplate.getDataSource().getConnection()) {
            DatabaseMetaData meta = connection.getMetaData();
            jdbcUrl = meta.getURL();
            user = meta.getUserName();
        }
        String password = environment.getProperty("spring.datasource.password", "");
        String raw = jdbcUrl.startsWith("jdbc:") ? jdbcUrl.substring(5) : jdbcUrl;
        URI uri = URI.create(raw);
        StringBuilder dsn = new StringBuilder("postgresql://");
        dsn.append(URLEncoder.encode(user, StandardCharsets.UTF_8));
        if (!password.isEmpty()) {
            dsn.append(':').append(URLEncoder.encode(password, StandardCharsets.UTF_8));
        }
        dsn.append('@').append(uri.getHost());
        if (uri.getPort() > 0) {
            dsn.append(':').append(uri.getPort());
        }
        dsn.append(uri.getPath());
        return dsn.toString();
    }

    private void runPythonFill(Path repoRoot, Path python, Order order) throws Exception {
        Path scriptDir = repoRoot.resolve("runtime/python");
        Path output = Files.createTempFile("r11-python-fill-", ".log");
        String code = """
                import sys
                from tradepulse_runtime.execution_engine import db, engine
                conn = db.connect()
                try:
                    claimed = db.claim_public_id(conn, sys.argv[1])
                    if claimed is None:
                        raise RuntimeError("order not claimable")
                    engine.process_order(conn, claimed)
                finally:
                    conn.close()
                """;
        ProcessBuilder builder = new ProcessBuilder(
                python.toString(), "-c", code, order.getPublicId().toString());
        builder.directory(scriptDir.toFile());
        builder.environment().put("PG_DSN", postgresDsn());
        builder.environment().put("PYTHONPATH", scriptDir.toString());
        builder.redirectErrorStream(true);
        builder.redirectOutput(output.toFile());
        Process process = null;
        try {
            process = builder.start();
            boolean finished = process.waitFor(60, TimeUnit.SECONDS);
            String log = Files.readString(output, StandardCharsets.UTF_8);
            if (!finished) {
                process.destroyForcibly();
                throw new AssertionError("R11d Python 执行引擎超时");
            }
            if (process.exitValue() != 0) {
                throw new AssertionError("R11d Python 执行引擎失败 exit=" + process.exitValue()
                        + " output=" + sanitizeEngineOutput(log));
            }
        } finally {
            if (process != null && process.isAlive()) {
                process.destroyForcibly();
            }
            Files.deleteIfExists(output);
        }
    }

    private static String sanitizeEngineOutput(String output) {
        String sanitized = output == null ? "" : output;
        sanitized = sanitized.replaceAll("postgresql://[^\\s\"']+", "postgresql://<redacted>");
        sanitized = sanitized.replaceAll("jdbc:[^\\s\"']+", "jdbc:<redacted>");
        return sanitized.length() > 1500 ? sanitized.substring(0, 1500) : sanitized;
    }
}
