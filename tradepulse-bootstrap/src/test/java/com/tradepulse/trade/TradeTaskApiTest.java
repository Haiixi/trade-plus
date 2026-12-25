package com.tradepulse.trade;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.domain.Side;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.ExecutionModeRepository;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.service.SignalPlanPoller;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.domain.StrategyVersion;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.repo.StrategyVersionRepository;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 交易管理接口（任务说明 §3.3 / §3.4 / §4）：创建校验、订阅复用与占用、开启编排
 * （订阅执行配置 / 资金桶 / 执行模式 / 影子运行）、关闭复位、冻结联动与批量恢复、
 * 删除与归档、明细归因、存量导入幂等、旧订阅接口守卫、信号 → 计划 → 订单全链路归因。
 *
 * <p>测试库是持久化的 Testcontainers（TC_DAEMON）：每个用例注册独立用户，断言按本次
 * 用例的 publicId 过滤，跨运行不受污染。
 */
@SpringBootTest
@AutoConfigureMockMvc
class TradeTaskApiTest {

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private JsonMapper jsonMapper;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private StrategyVersionRepository strategyVersionRepository;

    @Autowired
    private StrategySubscriptionRepository subscriptionRepository;

    @Autowired
    private TradeTaskRepository tradeTaskRepository;

    @Autowired
    private TradeTaskLogRepository tradeTaskLogRepository;

    @Autowired
    private StrategyAllocationRepository allocationRepository;

    @Autowired
    private ExecutionModeRepository executionModeRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private PositionPlanRepository planRepository;

    @Autowired
    private ShadowOrderRepository shadowOrderRepository;

    @Autowired
    private SignalRepository signalRepository;

    @Autowired
    private ConnectionRepository connectionRepository;

    @Autowired
    private ExecutionTaskCursorRepository cursorRepository;

    @Autowired
    private SignalPlanPoller poller;

    @Autowired
    private TransactionTemplate transactionTemplate;

    // ------------------------------------------------------------------
    // 1. 创建：默认未开启，不建桶、不改执行模式、订阅未启用

    @Test
    void create_leavesEverythingOff() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TT1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "交易创建账户", "10000");

        MvcResult result = mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBody(accountPublicId, strategyId, instrumentId, "1d", "2000")))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.enabled").value(false))
                .andExpect(jsonPath("$.status").value("OFF"))
                .andExpect(jsonPath("$.origin").value("MANUAL"))
                .andExpect(jsonPath("$.archived").value(false))
                .andExpect(jsonPath("$.executionMode").value("AUTO"))
                .andExpect(jsonPath("$.amount").value("2000"))
                .andExpect(jsonPath("$.usedAmount").value("0"))
                .andExpect(jsonPath("$.allocatedAmount").value(jsonNull()))
                .andExpect(jsonPath("$.accountPublicId").value(accountPublicId))
                .andExpect(jsonPath("$.strategyStatus").value("ACTIVE"))
                .andExpect(jsonPath("$.interval").value("1d"))
                .andReturn();

        String publicId = jsonField(result, "publicId");
        TradeTask task = taskByPublicId(publicId);

        // 不建桶
        assertThat(allocationRepository.findByAccountIdAndStrategyId(
                task.getAccountId(), task.getStrategyId())).isEmpty();
        // 不改执行模式（没有模式行）
        assertThat(executionModeRepository.findByAccountIdAndStrategyIdAndInstrumentId(
                task.getAccountId(), task.getStrategyId(), instrumentId)).isEmpty();
        // 新建订阅保持 PAUSED / OFF
        StrategySubscription subscription = subscriptionRepository.findById(task.getSubscriptionId()).orElseThrow();
        assertThat(subscription.getStatus()).isEqualTo("PAUSED");
        assertThat(subscription.getExecutionJson()).containsEntry("mode", "OFF");
        // 写 CREATED 日志
        assertThat(tradeTaskLogRepository.findByTradeTaskIdOrderByCreatedAtDesc(task.getId()))
                .anySatisfy(logRow -> assertThat(logRow.getEvent()).isEqualTo("CREATED"));
        // 名称缺省「策略名 · 标的 · 周期」
        assertThat(jsonField(result, "name")).contains(" · ");
    }

    /** 创建校验：跨用户账户 / 策略、标的资产类别不一致、非法周期、金额 ≤ 0。 */
    @Test
    void create_rejectsInvalidInput() throws Exception {
        UserContext ctx = newUser();
        UserContext other = newUser();
        String instrumentId = seedInstrument("TT2");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String ownAccount = createAccount(ctx.token(), "校验账户", "5000");
        String foreignAccount = createAccount(other.token(), "他人账户", "5000");
        String foreignStrategyId = seedStrategy(other.userId(), instrumentId);

        // 跨用户账户
        mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBody(foreignAccount, strategyId, instrumentId, "1d", "100")))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.messageZh").value("账户不存在"));

        // 跨用户策略
        mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBody(ownAccount, foreignStrategyId, instrumentId, "1d", "100")))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.messageZh").value("策略不存在"));

        // 标的资产类别与策略不一致（CN_STOCK 标的 vs CRYPTO 策略）
        String cnInstrument = "SSE:600000" + UUID.randomUUID().toString().substring(0, 4);
        instrumentRepository.save(new Instrument(
                cnInstrument, AssetClass.CN_STOCK, "SSE", "600000", "测试股票", null,
                "CNY", "SPOT", "ACTIVE", Instant.now(), Instant.now()));
        mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBody(ownAccount, strategyId, cnInstrument, "1d", "100")))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(org.hamcrest.Matchers.containsString("不一致")));

        // 非法周期
        mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBody(ownAccount, strategyId, instrumentId, "30m", "100")))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(org.hamcrest.Matchers.containsString("interval")));

        // 金额 ≤ 0
        mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBody(ownAccount, strategyId, instrumentId, "1d", "0")))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(org.hamcrest.Matchers.containsString("amount")));
    }

    /** 同键订阅已存在时复用；已被另一交易占用时 409。 */
    @Test
    void create_reusesSubscription_andOccupiedGives409() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TT3");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "订阅复用账户", "10000");

        // 先用旧接口建一个同键订阅（OFF）
        MvcResult subscriptionResult = mockMvc.perform(post("/api/v1/strategy-subscriptions")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"strategyPublicId\":\"" + strategyId
                                + "\",\"instrumentId\":\"" + instrumentId + "\",\"interval\":\"1d\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        UUID existingSubscriptionId = UUID.fromString(jsonField(subscriptionResult, "publicId"));

        // 第一个交易复用它
        MvcResult first = mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBody(accountPublicId, strategyId, instrumentId, "1d", "500")))
                .andExpect(status().isCreated())
                .andReturn();
        TradeTask firstTask = taskByPublicId(jsonField(first, "publicId"));
        assertThat(firstTask.getSubscriptionId())
                .isEqualTo(subscriptionRepository.findByPublicId(existingSubscriptionId).orElseThrow().getId());

        // 同键第二个交易 → 409（订阅已被占用）
        mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBody(accountPublicId, strategyId, instrumentId, "1d", "500")))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.messageZh").value(org.hamcrest.Matchers.containsString("已被另一个交易使用")));
    }

    // ------------------------------------------------------------------
    // 2. 开启编排

    @Test
    void enable_writesSubscriptionAllocationAndExecutionMode() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TE1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "开启账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "2000");

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.ok").value(true))
                .andExpect(jsonPath("$.noticeZh").doesNotExist())
                .andExpect(jsonPath("$.task.enabled").value(true))
                .andExpect(jsonPath("$.task.status").value("RUNNING"))
                .andExpect(jsonPath("$.task.allocatedAmount").value("2000"))
                .andExpect(jsonPath("$.task.sharedBucket").value(true))
                .andExpect(jsonPath("$.task.allocationPublicId").isNotEmpty());

        TradeTask task = taskByPublicId(taskPublicId);
        // 桶已建：账户 × 策略，金额 = 交易金额；第一个建桶的交易是整桶型
        StrategyAllocation allocation = allocationRepository
                .findByAccountIdAndStrategyId(task.getAccountId(), task.getStrategyId()).orElseThrow();
        assertThat(allocation.getAllocatedAmount()).isEqualByComparingTo("2000");
        assertThat(task.getAllocationId()).isEqualTo(allocation.getId());
        assertThat(task.isSharedBucket()).isTrue();
        // 订阅 ACTIVE，整桶型 execution_json 不写 maxNotional
        StrategySubscription subscription = subscriptionRepository.findById(task.getSubscriptionId()).orElseThrow();
        assertThat(subscription.getStatus()).isEqualTo("ACTIVE");
        Map<String, Object> json = subscription.getExecutionJson();
        assertThat(json.get("mode")).isEqualTo("PAPER");
        assertThat(json.get("accountPublicId")).isEqualTo(accountPublicId);
        assertThat(json.get("allocationPublicId")).isEqualTo(allocation.getPublicId().toString());
        assertThat(json.containsKey("maxNotional")).isFalse();
        assertThat(json.containsKey("connectionPublicId")).isFalse();
        // 执行模式 AUTO（无限额）
        ExecutionMode mode = executionModeRepository
                .findByAccountIdAndStrategyIdAndInstrumentId(task.getAccountId(), task.getStrategyId(), instrumentId)
                .orElseThrow();
        assertThat(mode.getMode()).isEqualTo("AUTO");
        assertThat(mode.isAcknowledgedRisk()).isTrue();
        // 日志 ENABLED
        assertThat(tradeTaskLogRepository.findByTradeTaskIdOrderByCreatedAtDesc(task.getId()))
                .anySatisfy(logRow -> assertThat(logRow.getEvent()).isEqualTo("ENABLED"));
    }

    /**
     * 同账户同策略的资金桶模型（需求 §5.3）：第一个交易建桶为整桶型（不占子额度、execution_json
     * 无 maxNotional）；第二个交易金额 ≤ 桶金额即可开启且是子额度型、桶金额不变、execution_json
     * 写 maxNotional=amount；第三个交易受「桶 − 第二个交易金额」约束。
     */
    @Test
    void enable_secondTradeSubjectToBucketRemainder() throws Exception {
        UserContext ctx = newUser();
        String instrumentA = seedInstrument("TE2");
        String instrumentB = seedInstrument("TE3");
        String instrumentC = seedInstrument("TE9");
        String strategyId = seedStrategy(ctx.userId(), instrumentA);
        String accountPublicId = createAccount(ctx.token(), "桶额度账户", "20000");
        seedCandle(instrumentA, "1d", 100);
        seedCandle(instrumentB, "1d", 100);
        seedCandle(instrumentC, "1d", 100);
        String first = createTask(ctx.token(), accountPublicId, strategyId, instrumentA, "1d", "6000");
        String second = createTask(ctx.token(), accountPublicId, strategyId, instrumentB, "1d", "4000");
        String third = createTask(ctx.token(), accountPublicId, strategyId, instrumentC, "1d", "3000");

        // 第一个开启：建桶 6000，整桶型，execution_json 无 maxNotional
        mockMvc.perform(post("/api/v1/trade-tasks/" + first + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.task.sharedBucket").value(true));
        TradeTask firstTask = taskByPublicId(first);
        assertThat(firstTask.isSharedBucket()).isTrue();
        StrategyAllocation bucket = allocationRepository.findById(firstTask.getAllocationId()).orElseThrow();
        assertThat(bucket.getAllocatedAmount()).isEqualByComparingTo("6000");
        Map<String, Object> firstJson = subscriptionRepository
                .findById(firstTask.getSubscriptionId()).orElseThrow().getExecutionJson();
        assertThat(firstJson.containsKey("maxNotional")).isFalse();

        // 第二个开启：4000 ≤ 桶剩余（整桶型不占子额度 → 6000）→ 子额度型，桶金额不变，maxNotional=4000
        mockMvc.perform(post("/api/v1/trade-tasks/" + second + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.task.sharedBucket").value(false));
        TradeTask secondTask = taskByPublicId(second);
        assertThat(secondTask.isSharedBucket()).isFalse();
        assertThat(secondTask.getAllocationId()).isEqualTo(firstTask.getAllocationId());
        assertThat(allocationRepository.findById(bucket.getId()).orElseThrow().getAllocatedAmount())
                .isEqualByComparingTo("6000");
        Map<String, Object> secondJson = subscriptionRepository
                .findById(secondTask.getSubscriptionId()).orElseThrow().getExecutionJson();
        assertThat(String.valueOf(secondJson.get("maxNotional"))).isEqualTo("4000");

        // 第三个开启：3000 > 桶剩余（6000 − 4000 = 2000）→ AMOUNT_EXCEEDS_BUCKET
        MvcResult rejected = mockMvc.perform(post("/api/v1/trade-tasks/" + third + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.ok").value(false))
                .andExpect(jsonPath("$.failures[0].code").value("AMOUNT_EXCEEDS_BUCKET"))
                .andExpect(jsonPath("$.failures[0].hintZh")
                        .value("调低金额，或到账户详情的资金分配里调高该策略的额度"))
                .andReturn();
        assertThat(responseBody(rejected)).contains("剩余");

        // 调低到剩余额度内 → 可开启（子额度型）
        mockMvc.perform(patch("/api/v1/trade-tasks/" + third)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{\"amount\":\"2000\"}"))
                .andExpect(status().isOk());
        mockMvc.perform(post("/api/v1/trade-tasks/" + third + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.task.sharedBucket").value(false))
                .andExpect(jsonPath("$.task.status").value("RUNNING"));
    }

    /** 开启中改金额同步订阅执行配置；整桶型被显式改金额后转为子额度型并被校验。 */
    @Test
    void patch_amountSyncsExecutionJsonAndConvertsSharedBucket() throws Exception {
        UserContext ctx = newUser();
        String instrumentA = seedInstrument("TP1");
        String instrumentB = seedInstrument("TP2");
        String strategyId = seedStrategy(ctx.userId(), instrumentA);
        String accountPublicId = createAccount(ctx.token(), "改金额账户", "20000");
        seedCandle(instrumentA, "1d", 100);
        seedCandle(instrumentB, "1d", 100);
        String first = createTask(ctx.token(), accountPublicId, strategyId, instrumentA, "1d", "6000");
        String second = createTask(ctx.token(), accountPublicId, strategyId, instrumentB, "1d", "4000");
        enableTask(ctx.token(), first);
        enableTask(ctx.token(), second);
        TradeTask firstTask = taskByPublicId(first);
        TradeTask secondTask = taskByPublicId(second);
        assertThat(firstTask.isSharedBucket()).isTrue();
        assertThat(secondTask.isSharedBucket()).isFalse();

        // 开启中把子额度型交易的金额 4000 → 3000：订阅 maxNotional 同步为 3000
        mockMvc.perform(patch("/api/v1/trade-tasks/" + second)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{\"amount\":\"3000\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.amount").value("3000"))
                .andExpect(jsonPath("$.sharedBucket").value(false));
        Map<String, Object> secondJson = subscriptionRepository
                .findById(secondTask.getSubscriptionId()).orElseThrow().getExecutionJson();
        assertThat(String.valueOf(secondJson.get("maxNotional"))).isEqualTo("3000");

        // 整桶型交易改金额 7000 > 桶剩余（6000 − 3000 = 3000）→ 拒绝
        mockMvc.perform(patch("/api/v1/trade-tasks/" + first)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{\"amount\":\"7000\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh")
                        .value(org.hamcrest.Matchers.containsString("调高该策略的额度")));

        // 改到剩余额度内 → 成功且转为子额度型，订阅 maxNotional 同步
        mockMvc.perform(patch("/api/v1/trade-tasks/" + first)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{\"amount\":\"3000\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.amount").value("3000"))
                .andExpect(jsonPath("$.sharedBucket").value(false));
        Map<String, Object> firstJson = subscriptionRepository
                .findById(firstTask.getSubscriptionId()).orElseThrow().getExecutionJson();
        assertThat(String.valueOf(firstJson.get("maxNotional"))).isEqualTo("3000");
    }

    /** 未开启且引用的桶已被释放时，改金额不再被拒（allocationId 清空，下次开启重新判定）。 */
    @Test
    void patch_amountAllowedWhenBucketReleased() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TP3");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "释放桶账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        UUID allocationPublicId = allocationRepository.findById(task.getAllocationId()).orElseThrow().getPublicId();
        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk());

        // 直接删除资金桶（无持仓与在途计划 → 204）
        mockMvc.perform(delete("/api/v1/strategy-allocations/" + allocationPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isNoContent());
        assertThat(allocationRepository.findById(task.getAllocationId())).isEmpty();

        // 桶已释放：改金额不再被拒
        mockMvc.perform(patch("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{\"amount\":\"800\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.amount").value("800"))
                .andExpect(jsonPath("$.allocationPublicId").value(org.hamcrest.Matchers.nullValue()));
    }

    /**
     * 存量导入的同桶整桶型交易（B-F1/B-F6）：两个无 maxNotional 的存量订阅导入后都是整桶型
     * （amount=桶金额、共享同一个桶），导入不改写订阅 execution_json；冻结 → 解冻 →
     * resume-by-reason 全部恢复，且恢复后订阅 execution_json 仍无 maxNotional（不改变运行口径）。
     */
    @Test
    void import_sameBucketLegacySubscriptions_resumeAfterUnfreeze() throws Exception {
        UserContext ctx = newUser();
        String instrumentA = seedInstrument("TV1");
        String instrumentB = seedInstrument("TV2");
        String strategyId = seedStrategy(ctx.userId(), instrumentA);
        String accountPublicId = createAccount(ctx.token(), "导入同桶账户", "20000");
        seedCandle(instrumentA, "1d", 100);
        seedCandle(instrumentB, "1d", 100);

        // 预置资金桶（不经交易）：POST /api/v1/strategy-allocations
        mockMvc.perform(post("/api/v1/strategy-allocations")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId
                                + "\",\"strategyPublicId\":\"" + strategyId
                                + "\",\"allocatedAmount\":\"2000\"}"))
                .andExpect(status().isCreated());

        // 两个存量订阅（同策略不同标的，execution_json = PAPER + accountPublicId，无 maxNotional）
        String[] subscriptionPublicIds = new String[2];
        String[] instruments = {instrumentA, instrumentB};
        java.util.Map<String, java.util.Map<String, Object>> originalJson = new java.util.LinkedHashMap<>();
        for (int i = 0; i < 2; i++) {
            MvcResult created = mockMvc.perform(post("/api/v1/strategy-subscriptions")
                            .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                            .contentType(MediaType.APPLICATION_JSON)
                            .content("{\"strategyPublicId\":\"" + strategyId
                                    + "\",\"instrumentId\":\"" + instruments[i] + "\",\"interval\":\"1d\"}"))
                    .andExpect(status().isCreated())
                    .andReturn();
            String subscriptionPublicId = jsonField(created, "publicId");
            mockMvc.perform(patch("/api/v1/strategy-subscriptions/" + subscriptionPublicId)
                            .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                            .contentType(MediaType.APPLICATION_JSON)
                            .content("{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountPublicId + "\"}"))
                    .andExpect(status().isOk());
            subscriptionPublicIds[i] = subscriptionPublicId;
            originalJson.put(subscriptionPublicId, new java.util.LinkedHashMap<>(
                    subscriptionRepository.findByPublicId(UUID.fromString(subscriptionPublicId))
                            .orElseThrow().getExecutionJson()));
        }

        // 导入：两条 IMPORTED 交易，都是整桶型、amount=桶金额 2000、共享同一桶
        MvcResult list = mockMvc.perform(get("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.summary.total").value(2))
                .andReturn();
        JsonNode items = jsonNodeBody(list).get("items");
        String[] importedIds = new String[2];
        for (int i = 0; i < 2; i++) {
            assertThat(items.get(i).get("origin").asString()).isEqualTo("IMPORTED");
            assertThat(items.get(i).get("enabled").asBoolean()).isTrue();
            assertThat(items.get(i).get("sharedBucket").asBoolean()).isTrue();
            assertThat(items.get(i).get("amount").asString()).isEqualTo("2000");
            importedIds[i] = items.get(i).get("publicId").asString();
        }
        TradeTask firstImported = taskByPublicId(importedIds[0]);
        TradeTask secondImported = taskByPublicId(importedIds[1]);
        assertThat(firstImported.getAllocationId()).isEqualTo(secondImported.getAllocationId());

        // 导入不改写订阅 execution_json（仍是 {mode:PAPER, accountPublicId}）
        for (String subscriptionPublicId : subscriptionPublicIds) {
            assertThat(subscriptionRepository.findByPublicId(UUID.fromString(subscriptionPublicId))
                    .orElseThrow().getExecutionJson()).isEqualTo(originalJson.get(subscriptionPublicId));
        }

        // 冻结 → 两条都 ACCOUNT_FROZEN；解冻 → 仍暂停；resume-by-reason 全部恢复
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/freeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isOk());
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/unfreeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk());
        mockMvc.perform(post("/api/v1/trade-tasks/resume-by-reason")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId + "\",\"reason\":\"ACCOUNT_FROZEN\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.resumed").value(2))
                .andExpect(jsonPath("$.failed").isEmpty());

        // 恢复后：整桶型 execution_json 无 maxNotional（存量订阅不新增名义上限），桶金额不变
        for (int i = 0; i < 2; i++) {
            mockMvc.perform(get("/api/v1/trade-tasks/" + importedIds[i])
                            .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.status").value("RUNNING"))
                    .andExpect(jsonPath("$.sharedBucket").value(true));
            TradeTask imported = taskByPublicId(importedIds[i]);
            Map<String, Object> json = subscriptionRepository
                    .findById(imported.getSubscriptionId()).orElseThrow().getExecutionJson();
            assertThat(json.get("mode")).isEqualTo("PAPER");
            assertThat(json.containsKey("maxNotional")).isFalse();
            assertThat(json.containsKey("allocationPublicId")).isTrue();
        }
        assertThat(allocationRepository.findByAccountIdAndStrategyId(
                firstImported.getAccountId(), firstImported.getStrategyId()).orElseThrow()
                .getAllocatedAmount()).isEqualByComparingTo("2000");
    }

    /**
     * V66 D3：关闭交易只撤销 trade_task_id == 本交易的 NEW 模拟单；同账户 × 同策略 × 同标的
     * 但无交易归属（trade_task_id 为空）的旧式存量挂单不得推定归属，保持 NEW；别的交易 / 标的也不受影响。
     */
    @Test
    void disable_onlyCancelsOwnTradeOrders_notUnownedLegacyOrders() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TW1");
        String otherInstrumentId = seedInstrument("TW2");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "存量挂单账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        seedCandle(otherInstrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);

        // 同账户、同策略、同标但归属未定（trade_task_id 为空）的旧式存量挂单：不应被推定归属并撤销
        Order unownedLegacy = orderRepository.save(new Order(
                UUID.randomUUID(), task.getAccountId(), instrumentId, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "NEW", "PAPER",
                "trade-legacy-" + UUID.randomUUID(), Instant.now(), Instant.now()));
        unownedLegacy.setStrategyId(task.getStrategyId());
        orderRepository.save(unownedLegacy);
        // 别的交易的 NEW 挂单：不应被撤（同账户同标的另建一笔真实交易）
        String otherTaskPublicId = createTask(ctx.token(), accountPublicId, strategyId,
                otherInstrumentId, "1d", "500");
        enableTask(ctx.token(), otherTaskPublicId);
        TradeTask otherTask = taskByPublicId(otherTaskPublicId);
        Order otherTrade = orderRepository.save(new Order(
                UUID.randomUUID(), task.getAccountId(), instrumentId, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "NEW", "PAPER",
                "trade-other-" + UUID.randomUUID(), Instant.now(), Instant.now()));
        otherTrade.setStrategyId(task.getStrategyId());
        otherTrade.setTradeTaskId(otherTask.getId());
        orderRepository.save(otherTrade);
        // 别的标的的 NEW 挂单：不应被撤
        Order otherInstrument = orderRepository.save(new Order(
                UUID.randomUUID(), task.getAccountId(), otherInstrumentId, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "NEW", "PAPER",
                "trade-other-instrument-" + UUID.randomUUID(), Instant.now(), Instant.now()));
        otherInstrument.setStrategyId(task.getStrategyId());
        orderRepository.save(otherInstrument);
        // 本交易名下的 NEW 模拟单：应被撤销
        Order own = orderRepository.save(new Order(
                UUID.randomUUID(), task.getAccountId(), instrumentId, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "NEW", "PAPER",
                "trade-own-" + UUID.randomUUID(), Instant.now(), Instant.now()));
        own.setTradeTaskId(task.getId());
        orderRepository.save(own);

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk());

        assertThat(orderRepository.findById(unownedLegacy.getId()).orElseThrow().getStatus()).isEqualTo("NEW");
        assertThat(orderRepository.findById(otherTrade.getId()).orElseThrow().getStatus()).isEqualTo("NEW");
        assertThat(orderRepository.findById(otherInstrument.getId()).orElseThrow().getStatus()).isEqualTo("NEW");
        assertThat(orderRepository.findById(own.getId()).orElseThrow().getStatus()).isEqualTo("CANCELLED");
    }

    /** 账户下有开启中的交易时非强制删除 → 409（B-F5）；关闭后可删。 */
    @Test
    void deleteAccount_blockedWhenEnabledTradeExists() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TY1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "删除守卫账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        enableTask(ctx.token(), taskPublicId);

        mockMvc.perform(delete("/api/v1/paper/accounts/" + accountPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.messageZh")
                        .value(org.hamcrest.Matchers.containsString("开启中的交易")));

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk());
        mockMvc.perform(delete("/api/v1/paper/accounts/" + accountPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isNoContent());
        assertThat(tradeTaskRepository.findByPublicId(UUID.fromString(taskPublicId))).isEmpty();
    }

    /** 开启中的交易不能直接删除（B-F9，接口层兜底）：409；关闭后再删 204。 */
    @Test
    void delete_enabledTradeBlocked_thenDeletableAfterDisable() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TZ1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "删除开启守卫账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        enableTask(ctx.token(), taskPublicId);

        mockMvc.perform(delete("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.messageZh").value("开启中的交易要先关闭再删除"));

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk());
        mockMvc.perform(delete("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isNoContent());
        assertThat(tradeTaskRepository.findByPublicId(UUID.fromString(taskPublicId))).isEmpty();
    }

    /** 新建桶超现金 → ALLOCATION_OVER_BUDGET。 */
    @Test
    void enable_overCashGivesAllocationOverBudget() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TE4");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "超现金账户", "100");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.ok").value(false))
                .andExpect(jsonPath("$.failures[0].code").value("ALLOCATION_OVER_BUDGET"))
                .andExpect(jsonPath("$.failures[0].hintZh").value("调低金额或先入金"));

        // 交易保持未开启
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.enabled").value(false))
                .andExpect(jsonPath("$.status").value("OFF"));
    }

    /** 冻结账户 → ACCOUNT_FROZEN；解冻后仍为暂停，enable 恢复。 */
    @Test
    void enable_frozenAccount_thenResumeAfterUnfreeze() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TE5");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "冻结账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");

        // 冻结（先开启再冻结才能看到 ACCOUNT_FROZEN 暂停；这里先冻结校验开启被拒）
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/freeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{\"reason\":\"测试\"}"))
                .andExpect(status().isOk());
        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.failures[0].code").value("ACCOUNT_FROZEN"))
                .andExpect(jsonPath("$.failures[0].hintZh").value("先解冻账户"));

        // 解冻后可以开启
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/unfreeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk());
        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.task.status").value("RUNNING"));

        // 再次冻结：交易被联动置为 ACCOUNT_FROZEN 暂停（需求 §6）
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/freeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{\"reason\":\"二次冻结\"}"))
                .andExpect(status().isOk());
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("PAUSED"))
                .andExpect(jsonPath("$.pauseReason").value("ACCOUNT_FROZEN"));

        // 解冻后仍为暂停（Q-7 不自动恢复），enable 恢复
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/unfreeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk());
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("PAUSED"))
                .andExpect(jsonPath("$.pauseReason").value("ACCOUNT_FROZEN"));
        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.task.status").value("RUNNING"));
        // 恢复记 RESUMED
        TradeTask task = taskByPublicId(taskPublicId);
        assertThat(tradeTaskLogRepository.findByTradeTaskIdOrderByCreatedAtDesc(task.getId()))
                .anySatisfy(logRow -> assertThat(logRow.getEvent()).isEqualTo("RESUMED"));
    }

    /** 无 K 线 → NO_CANDLE_DATA。 */
    @Test
    void enable_withoutCandlesGivesNoCandleData() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TE6");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "无K线账户", "10000");
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.failures[0].code").value("NO_CANDLE_DATA"))
                .andExpect(jsonPath("$.failures[0].hintZh").value("换周期或换标的"));
    }

    /** 策略非 ACTIVE → STRATEGY_UNAVAILABLE。 */
    @Test
    void enable_pausedStrategyGivesStrategyUnavailable() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TE7");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "策略暂停账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        // 策略置为 PAUSED
        Strategy strategy = strategyRepository.findById(taskByPublicId(taskPublicId).getStrategyId()).orElseThrow();
        strategy.setStatus("PAUSED");
        strategyRepository.save(strategy);

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.failures[0].code").value("STRATEGY_UNAVAILABLE"))
                .andExpect(jsonPath("$.failures[0].hintZh").value("去策略页处理"));
        // 状态推导：读取时也应暂停（本例未开启所以是 OFF；开启后再暂停的场景在冻结用例覆盖）
    }

    // ------------------------------------------------------------------
    // 3. 实盘账户：影子运行

    @Test
    void enable_liveAccount_shadowRunFlow() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TL1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        seedCandle(instrumentId, "1d", 100);

        // 实盘账户（授权 PENDING 即可开启）
        String accountPublicId = createLiveAccount(ctx.token(), "实盘账户");
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "300");

        // 缺风险声明 → RISK_ACK_REQUIRED
        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.failures[0].code").value("RISK_ACK_REQUIRED"))
                .andExpect(jsonPath("$.failures[0].hintZh").value("勾选风险声明"));

        // 带声明 → 开启成功，status=SHADOW，noticeZh 提示影子运行
        MvcResult enabled = mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"acknowledgedRisk\":true}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.ok").value(true))
                .andExpect(jsonPath("$.noticeZh").value(org.hamcrest.Matchers.containsString("影子运行")))
                .andExpect(jsonPath("$.task.status").value("SHADOW"))
                .andReturn();

        TradeTask task = taskByPublicId(taskPublicId);
        StrategySubscription subscription = subscriptionRepository.findById(task.getSubscriptionId()).orElseThrow();
        assertThat(subscription.getStatus()).isEqualTo("ACTIVE");
        Map<String, Object> json = subscription.getExecutionJson();
        assertThat(json.get("mode")).isEqualTo("LIVE");
        assertThat(json.get("accountPublicId")).isEqualTo(accountPublicId);
        // 不带 connectionPublicId：不让旧链路拿它去下真单
        assertThat(json.containsKey("connectionPublicId")).isFalse();
        assertThat(json.containsKey("allocationPublicId")).isTrue();
    }

    /** 实盘账户没有授权 → AUTH_REQUIRED；授权失效 → AUTH_INVALID。 */
    @Test
    void enable_liveAccountAuthFailures() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TL2");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        seedCandle(instrumentId, "1d", 100);
        String accountPublicId = createLiveAccount(ctx.token(), "无授权实盘");
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "300");

        // 删掉绑定连接：模拟「没有绑定授权」
        Connection connection = connectionRepository.findByAccountId(
                accountByPublicId(accountPublicId).getId()).orElseThrow();
        connectionRepository.delete(connection);

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.failures[0].code").value("AUTH_REQUIRED"))
                .andExpect(jsonPath("$.failures[0].hintZh").value("在账户页完成交易所授权"));

        // 授权失效 → AUTH_INVALID
        Connection invalid = new Connection(
                UUID.randomUUID(), ctx.userId(), "BINANCE", "TESTNET", "失效连接",
                "SPOT_READ,SPOT_TRADE", "INVALID", null, null, Instant.now());
        invalid.setAccountId(accountByPublicId(accountPublicId).getId());
        connectionRepository.save(invalid);
        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.failures[0].code").value("AUTH_INVALID"))
                .andExpect(jsonPath("$.failures[0].hintZh").value("重新授权或测试连接"));
    }

    // ------------------------------------------------------------------
    // 4. 关闭

    @Test
    void disable_resetsEverythingAndCancelsNewPaperOrders() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TD1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "关闭账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        enableTask(ctx.token(), taskPublicId);

        // 该交易名下一笔 NEW 模拟挂单
        TradeTask task = taskByPublicId(taskPublicId);
        Order openOrder = orderRepository.save(new Order(
                UUID.randomUUID(), task.getAccountId(), instrumentId, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "NEW", "PAPER",
                "trade-disable-" + UUID.randomUUID(), Instant.now(), Instant.now()));
        openOrder.setTradeTaskId(task.getId());
        orderRepository.save(openOrder);

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.enabled").value(false))
                .andExpect(jsonPath("$.status").value("OFF"));

        // 订阅 PAUSED / OFF
        StrategySubscription subscription = subscriptionRepository.findById(task.getSubscriptionId()).orElseThrow();
        assertThat(subscription.getStatus()).isEqualTo("PAUSED");
        assertThat(subscription.getExecutionJson()).containsEntry("mode", "OFF");
        // 执行模式精确作用域复位 MANUAL
        ExecutionMode mode = executionModeRepository
                .findByAccountIdAndStrategyIdAndInstrumentId(
                        task.getAccountId(), task.getStrategyId(), instrumentId).orElseThrow();
        assertThat(mode.getMode()).isEqualTo("MANUAL");
        // NEW 模拟单被撤销
        assertThat(orderRepository.findById(openOrder.getId()).orElseThrow().getStatus())
                .isEqualTo("CANCELLED");
        // 日志 DISABLED
        assertThat(tradeTaskLogRepository.findByTradeTaskIdOrderByCreatedAtDesc(task.getId()))
                .anySatisfy(logRow -> assertThat(logRow.getEvent()).isEqualTo("DISABLED"));
    }

    /** 关闭时可选同时平仓（§5.4 T10）：生成一笔归到本交易的 SELL 模拟单。 */
    @Test
    void disable_withClosePositionsCreatesSellOrder() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TD2");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "平仓账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);

        Position held = new Position(
                task.getAccountId(), instrumentId, new BigDecimal("100"), new BigDecimal("90"), null);
        held.setAllocationId(task.getAllocationId());
        held.setTradeTaskId(task.getId());
        positionRepository.save(held);

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"closePositions\":true}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.enabled").value(false));

        List<Order> orders = orderRepository.findByTradeTaskId(task.getId());
        assertThat(orders).hasSize(1);
        Order closing = orders.get(0);
        assertThat(closing.getSide()).isEqualTo("SELL");
        assertThat(closing.getStatus()).isEqualTo("NEW");
        assertThat(closing.getQuantity()).isEqualByComparingTo("100");
        assertThat(closing.getAllocationId()).isEqualTo(task.getAllocationId());
    }

    /**
     * V66 D3：共享桶下 A 停用并平仓只平 A 自己的份额、只撤 A 自己的 NEW 挂单；
     * B 的持仓与交易状态、B 的 NEW 单、同账户×策略×标的的无归属 NEW 单都不受影响；
     * 桶统计按两条所有权累计，关闭 A 只释放 A 的占用。
     */
    @Test
    void disable_sharedBucketClosesOnlyOwnShareAndReleasesOnlyOwnUsedAmount() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TD7");
        String strategyAId = seedStrategy(ctx.userId(), instrumentId);
        String strategyBId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "共享桶停用账户", "20000");
        seedCandle(instrumentId, "1d", 100);
        String taskAPublicId = createTask(ctx.token(), accountPublicId, strategyAId, instrumentId, "1d", "8000");
        enableTask(ctx.token(), taskAPublicId);
        String taskBPublicId = createTask(ctx.token(), accountPublicId, strategyBId, instrumentId, "1d", "4000");
        enableTask(ctx.token(), taskBPublicId);
        TradeTask taskA = taskByPublicId(taskAPublicId);
        TradeTask taskB = taskByPublicId(taskBPublicId);
        // 模拟共享桶：B 的持仓挂到 A 的桶上（同一账户 × 标的 × 桶）
        taskB.setAllocationId(taskA.getAllocationId());
        tradeTaskRepository.save(taskB);

        Position rowA = new Position(
                taskA.getAccountId(), instrumentId, new BigDecimal("20"), new BigDecimal("100"), null);
        rowA.setDirection("LONG");
        rowA.setAllocationId(taskA.getAllocationId());
        rowA.setTradeTaskId(taskA.getId());
        rowA = positionRepository.save(rowA);
        Position rowB = new Position(
                taskB.getAccountId(), instrumentId, new BigDecimal("30"), new BigDecimal("100"), null);
        rowB.setDirection("LONG");
        rowB.setAllocationId(taskA.getAllocationId());
        rowB.setTradeTaskId(taskB.getId());
        rowB = positionRepository.save(rowB);
        Position unowned = new Position(
                taskA.getAccountId(), instrumentId, new BigDecimal("10"), new BigDecimal("100"), null);
        unowned.setDirection("LONG");
        unowned.setAllocationId(taskA.getAllocationId());
        unowned = positionRepository.save(unowned);

        // 桶占用 = (20 + 30 + 10) × 100 = 6000
        StrategyAllocation bucket = allocationRepository.findById(taskA.getAllocationId()).orElseThrow();
        MvcResult statsBefore = mockMvc.perform(get("/api/v1/strategy-allocations/" + bucket.getPublicId() + "/stats")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andReturn();
        assertThat(decimal(jsonNodeBody(statsBefore).get("usedAmount"))).isEqualByComparingTo("6000");

        // 无归属 NEW 单（同账户×策略×标的）与 B 的 NEW 单都不应被撤销
        Order unownedOrder = orderRepository.save(new Order(
                UUID.randomUUID(), taskA.getAccountId(), instrumentId, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "NEW", "PAPER",
                "unowned-new-" + UUID.randomUUID(), Instant.now(), Instant.now()));
        unownedOrder.setStrategyId(taskA.getStrategyId());
        orderRepository.save(unownedOrder);
        Order orderB = orderRepository.save(new Order(
                UUID.randomUUID(), taskB.getAccountId(), instrumentId, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "NEW", "PAPER",
                "b-new-" + UUID.randomUUID(), Instant.now(), Instant.now()));
        orderB.setTradeTaskId(taskB.getId());
        orderB.setStrategyId(taskB.getStrategyId());
        orderRepository.save(orderB);

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskAPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"closePositions\":true}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.enabled").value(false));

        // 只生成 A 的一笔平仓单，落库即带 A 的归属与桶
        List<Order> ordersA = orderRepository.findByTradeTaskId(taskA.getId());
        assertThat(ordersA).hasSize(1);
        Order closing = ordersA.get(0);
        assertThat(closing.getSide()).isEqualTo("SELL");
        assertThat(closing.getStatus()).isEqualTo("NEW");
        assertThat(closing.getQuantity()).isEqualByComparingTo("20");
        assertThat(closing.getAllocationId()).isEqualTo(taskA.getAllocationId());
        assertThat(closing.getTradeTaskId()).isEqualTo(taskA.getId());
        // B 与无归属行未被平；B 交易仍开启
        assertThat(positionRepository.findById(rowB.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("30");
        assertThat(positionRepository.findById(unowned.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("10");
        assertThat(taskByPublicId(taskBPublicId).isEnabled()).isTrue();
        // 无归属 NEW 单与 B 的 NEW 单都保持 NEW
        assertThat(orderRepository.findById(unownedOrder.getId()).orElseThrow().getStatus()).isEqualTo("NEW");
        assertThat(orderRepository.findById(orderB.getId()).orElseThrow().getStatus()).isEqualTo("NEW");
        // 停用产生的平仓单只有 A 一笔：B 与同桶无归属行都没有被生成平仓单
        List<Order> closeOrders = orderRepository
                .findByAccountIdAndInstrumentIdAndDirectionAndStatus(
                        taskA.getAccountId(), instrumentId, "LONG", "NEW")
                .stream()
                .filter(o -> "CLOSE".equals(o.getPositionEffect()))
                .toList();
        assertThat(closeOrders).hasSize(1);
        assertThat(closeOrders.get(0).getTradeTaskId()).isEqualTo(taskA.getId());

        // 桶统计仍统计全部（A 尚未成交）：6000；成交后（模拟减少 A 的 20×100）只释放 A 的 2000
        MvcResult statsStill = mockMvc.perform(get("/api/v1/strategy-allocations/" + bucket.getPublicId() + "/stats")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andReturn();
        assertThat(decimal(jsonNodeBody(statsStill).get("usedAmount"))).isEqualByComparingTo("6000");
        positionRepository.delete(rowA);
        MvcResult statsAfterA = mockMvc.perform(get("/api/v1/strategy-allocations/" + bucket.getPublicId() + "/stats")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andReturn();
        assertThat(decimal(jsonNodeBody(statsAfterA).get("usedAmount"))).isEqualByComparingTo("4000");
        assertThat(rowA.getId()).isNotNull();
    }

    /**
     * V66 D3：同账户 × 策略 × 标的共享执行模式作用域；停用 A 不得把同作用域仍开启的 B 推导为
     * PAUSED / EXECUTION_MODE_OFF，B 的运行状态与执行模式行保持原值。B 为最后一笔开启交易时
     * 仍按旧口径复位 MANUAL。
     */
    @Test
    void disable_sharedExecutionModeScope_keepsSiblingTradeRunning() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TD9");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "共享执行模式账户", "10000");
        seedCandle(instrumentId, "5m", 100);
        seedCandle(instrumentId, "15m", 100);
        String taskBPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "15m", "1000");
        enableTask(ctx.token(), taskBPublicId);
        String taskAPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000");
        enableTask(ctx.token(), taskAPublicId);

        // 两笔同作用域交易都已开启且 RUNNING
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskAPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("RUNNING"));
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskBPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("RUNNING"));

        // 停用 A：共享作用域仍有开启中的 B → 执行模式行保持 AUTO，B 状态不变
        mockMvc.perform(post("/api/v1/trade-tasks/" + taskAPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("OFF"));
        TradeTask taskA = taskByPublicId(taskAPublicId);
        ExecutionMode shared = executionModeRepository
                .findByAccountIdAndStrategyIdAndInstrumentId(
                        taskA.getAccountId(), taskA.getStrategyId(), instrumentId)
                .orElseThrow();
        assertThat(shared.getMode()).isEqualTo("AUTO");
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskBPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.enabled").value(true))
                .andExpect(jsonPath("$.status").value("RUNNING"))
                .andExpect(jsonPath("$.pauseReason").value(jsonNull()));

        // B 为同作用域最后一笔开启交易：停用后按旧口径复位 MANUAL
        mockMvc.perform(post("/api/v1/trade-tasks/" + taskBPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("OFF"));
        TradeTask taskB = taskByPublicId(taskBPublicId);
        ExecutionMode reset = executionModeRepository
                .findByAccountIdAndStrategyIdAndInstrumentId(
                        taskB.getAccountId(), taskB.getStrategyId(), instrumentId)
                .orElseThrow();
        assertThat(reset.getMode()).isEqualTo("MANUAL");
    }

    /**
     * V66 D3：交易详情视图的 usedAmount / unrealizedPnl 只计本交易份额行，
     * 同账户其他交易/无归属份额不出现也不计入。
     */
    @Test
    void detailView_usedAmountAndUnrealizedCountOnlyOwnTradeShare() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TD8");
        String strategyAId = seedStrategy(ctx.userId(), instrumentId);
        String strategyBId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "份额统计账户", "20000");
        seedCandle(instrumentId, "1d", 110);
        String taskAPublicId = createTask(ctx.token(), accountPublicId, strategyAId, instrumentId, "1d", "8000");
        enableTask(ctx.token(), taskAPublicId);
        String taskBPublicId = createTask(ctx.token(), accountPublicId, strategyBId, instrumentId, "1d", "4000");
        enableTask(ctx.token(), taskBPublicId);
        TradeTask taskA = taskByPublicId(taskAPublicId);
        TradeTask taskB = taskByPublicId(taskBPublicId);
        taskB.setAllocationId(taskA.getAllocationId());
        tradeTaskRepository.save(taskB);

        Position rowA = new Position(
                taskA.getAccountId(), instrumentId, new BigDecimal("2"), new BigDecimal("100"), null);
        rowA.setDirection("LONG");
        rowA.setAllocationId(taskA.getAllocationId());
        rowA.setTradeTaskId(taskA.getId());
        positionRepository.save(rowA);
        Position rowB = new Position(
                taskB.getAccountId(), instrumentId, new BigDecimal("5"), new BigDecimal("100"), null);
        rowB.setDirection("LONG");
        rowB.setAllocationId(taskA.getAllocationId());
        rowB.setTradeTaskId(taskB.getId());
        positionRepository.save(rowB);
        Position unowned = new Position(
                taskA.getAccountId(), instrumentId, new BigDecimal("3"), new BigDecimal("100"), null);
        unowned.setDirection("LONG");
        unowned.setAllocationId(taskA.getAllocationId());
        positionRepository.save(unowned);

        // A: usedAmount = 2 × 100 = 200；浮盈 = (110 − 100) × 2 = 20
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskAPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.usedAmount").value("200"))
                .andExpect(jsonPath("$.unrealizedPnl").value("20"));
        // B: usedAmount = 5 × 100 = 500；浮盈 = (110 − 100) × 5 = 50
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskBPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.usedAmount").value("500"))
                .andExpect(jsonPath("$.unrealizedPnl").value("50"));
    }

    /** 不勾选同时平仓时保持旧行为：不动持仓。 */
    @Test
    void disable_withoutClosePositionsKeepsPosition() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TD3");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "保留持仓账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        positionRepository.save(new Position(
                task.getAccountId(), instrumentId, new BigDecimal("100"), new BigDecimal("90"), null));

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk());

        assertThat(orderRepository.findByTradeTaskId(task.getId())).isEmpty();
        assertThat(positionRepository.findByAccountIdOrderByInstrumentIdAsc(task.getAccountId()))
                .anyMatch(p -> instrumentId.equals(p.getInstrumentId()));
    }

    /** 本交易桶内只有空头：平仓单为 BUY + SHORT + CLOSE，数量取空头持仓、桶仍为本交易的桶。 */
    @Test
    void disable_withClosePositionsClosesShortHeldByTrade() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TD4");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "平空账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);

        Position shortHeld = new Position(
                task.getAccountId(), instrumentId, new BigDecimal("30"), new BigDecimal("110"), null);
        shortHeld.setDirection("SHORT");
        shortHeld.setAllocationId(task.getAllocationId());
        shortHeld.setTradeTaskId(task.getId());
        positionRepository.save(shortHeld);

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"closePositions\":true}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.enabled").value(false));

        List<Order> orders = orderRepository.findByTradeTaskId(task.getId());
        assertThat(orders).hasSize(1);
        Order closing = orders.get(0);
        assertThat(closing.getSide()).isEqualTo("BUY");
        assertThat(closing.getDirection()).isEqualTo("SHORT");
        assertThat(closing.getPositionEffect()).isEqualTo("CLOSE");
        assertThat(closing.getStatus()).isEqualTo("NEW");
        assertThat(closing.getQuantity()).isEqualByComparingTo("30");
        assertThat(closing.getAllocationId()).isEqualTo(task.getAllocationId());
    }

    /** 同标的多桶各一行多头：只平本交易桶那一行，别的桶的持仓不动也不生成平仓单。 */
    @Test
    void disable_withClosePositionsLeavesOtherBucketRows() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TD5");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "多桶平仓账户", "20000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);

        Position inTaskBucket = new Position(
                task.getAccountId(), instrumentId, new BigDecimal("100"), new BigDecimal("90"), null);
        inTaskBucket.setAllocationId(task.getAllocationId());
        inTaskBucket.setTradeTaskId(task.getId());
        positionRepository.save(inTaskBucket);

        // 同一标的在另一个资金桶（别的策略）再放一行：不在本交易名下
        String otherStrategyId = seedStrategy(ctx.userId(), instrumentId);
        StrategyAllocation otherBucket = allocationRepository.save(StrategyAllocation.of(
                ctx.userId(), task.getAccountId(),
                strategyRepository.findByPublicId(UUID.fromString(otherStrategyId)).orElseThrow().getId(),
                new BigDecimal("3000"), null));
        Position otherBucketRow = new Position(
                task.getAccountId(), instrumentId, new BigDecimal("50"), new BigDecimal("95"), null);
        otherBucketRow.setAllocationId(otherBucket.getId());
        positionRepository.save(otherBucketRow);

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"closePositions\":true}"))
                .andExpect(status().isOk());

        List<Order> orders = orderRepository.findByTradeTaskId(task.getId());
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getQuantity()).isEqualByComparingTo("100");
        assertThat(orders.get(0).getAllocationId()).isEqualTo(task.getAllocationId());
        assertThat(positionRepository.findById(otherBucketRow.getId()).orElseThrow().getQuantity())
                .isEqualByComparingTo("50");
    }

    /** 本交易桶内没有持仓：勾选同时平仓也不生成平仓单，交易照常关闭。 */
    @Test
    void disable_withClosePositionsWithoutPositionInBucketClosesNothing() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TD6");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "空桶账户", "20000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);

        String otherStrategyId = seedStrategy(ctx.userId(), instrumentId);
        StrategyAllocation otherBucket = allocationRepository.save(StrategyAllocation.of(
                ctx.userId(), task.getAccountId(),
                strategyRepository.findByPublicId(UUID.fromString(otherStrategyId)).orElseThrow().getId(),
                new BigDecimal("3000"), null));
        Position otherBucketRow = new Position(
                task.getAccountId(), instrumentId, new BigDecimal("40"), new BigDecimal("95"), null);
        otherBucketRow.setAllocationId(otherBucket.getId());
        positionRepository.save(otherBucketRow);

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"closePositions\":true}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.enabled").value(false))
                .andExpect(jsonPath("$.status").value("OFF"));

        assertThat(orderRepository.findByTradeTaskId(task.getId())).isEmpty();
        assertThat(positionRepository.findById(otherBucketRow.getId())).isPresent();
    }

    // ------------------------------------------------------------------
    // 5. 冻结联动批量恢复

    @Test
    void resumeByReason_restoresAllFrozenTrades() throws Exception {
        UserContext ctx = newUser();
        String instrumentA = seedInstrument("TR1");
        String instrumentB = seedInstrument("TR2");
        // 两个不同策略：桶是账户 × 策略唯一，同策略会让第二个交易受桶剩余额度约束
        String strategyA = seedStrategy(ctx.userId(), instrumentA);
        String strategyB = seedStrategy(ctx.userId(), instrumentB);
        String accountPublicId = createAccount(ctx.token(), "批量恢复账户", "20000");
        seedCandle(instrumentA, "1d", 100);
        seedCandle(instrumentB, "1d", 100);
        String taskA = createTask(ctx.token(), accountPublicId, strategyA, instrumentA, "1d", "1000");
        String taskB = createTask(ctx.token(), accountPublicId, strategyB, instrumentB, "1d", "1000");
        enableTask(ctx.token(), taskA);
        enableTask(ctx.token(), taskB);

        // 冻结 → 两个交易都 ACCOUNT_FROZEN
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/freeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isOk());
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskA).header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.pauseReason").value("ACCOUNT_FROZEN"));
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskB).header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.pauseReason").value("ACCOUNT_FROZEN"));

        // 解冻后不自动恢复，resume-by-reason 批量恢复
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/unfreeze")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk());
        mockMvc.perform(post("/api/v1/trade-tasks/resume-by-reason")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId + "\",\"reason\":\"ACCOUNT_FROZEN\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.resumed").value(2))
                .andExpect(jsonPath("$.failed").isEmpty());
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskA).header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.status").value("RUNNING"));
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskB).header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.status").value("RUNNING"));
    }

    // ------------------------------------------------------------------
    // 6. 删除 / 归档

    @Test
    void delete_guardsRecordsAndReleasesAllocation() throws Exception {
        UserContext ctx = newUser();
        String instrumentA = seedInstrument("TX1");
        String instrumentB = seedInstrument("TX2");
        String strategyId = seedStrategy(ctx.userId(), instrumentA);
        String accountPublicId = createAccount(ctx.token(), "删除账户", "10000");
        seedCandle(instrumentA, "1d", 100);
        seedCandle(instrumentB, "1d", 100);

        // A：有订单记录 → 只能归档
        String withRecords = createTask(ctx.token(), accountPublicId, strategyId, instrumentA, "1d", "500");
        TradeTask taskA = taskByPublicId(withRecords);
        Order order = orderRepository.save(new Order(
                UUID.randomUUID(), taskA.getAccountId(), instrumentA, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "FILLED", "PAPER",
                "trade-del-" + UUID.randomUUID(), Instant.now(), Instant.now()));
        order.setTradeTaskId(taskA.getId());
        orderRepository.save(order);
        mockMvc.perform(delete("/api/v1/trade-tasks/" + withRecords)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.messageZh").value("该交易已有运行记录，只能归档，不能删除"));
        // 归档可用
        mockMvc.perform(post("/api/v1/trade-tasks/" + withRecords + "/archive")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.archived").value(true));
        // 归档后默认列表看不到
        mockMvc.perform(get("/api/v1/trade-tasks").header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.publicId == '" + withRecords + "')]").isEmpty());
        // 已归档过滤可见
        mockMvc.perform(get("/api/v1/trade-tasks?archived=true")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.items[?(@.publicId == '" + withRecords + "')]").isNotEmpty());

        // B：无记录 + 开启过（桶存在）→ releaseAllocation=true 删除并释放桶
        String clean = createTask(ctx.token(), accountPublicId, strategyId, instrumentB, "1d", "500");
        enableTask(ctx.token(), clean);
        TradeTask taskB = taskByPublicId(clean);
        assertThat(taskB.getAllocationId()).isNotNull();
        mockMvc.perform(post("/api/v1/trade-tasks/" + clean + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk());
        mockMvc.perform(delete("/api/v1/trade-tasks/" + clean + "?releaseAllocation=true")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isNoContent());
        assertThat(tradeTaskRepository.findByPublicId(taskB.getPublicId())).isEmpty();
        assertThat(allocationRepository.findById(taskB.getAllocationId())).isEmpty();
    }

    // ------------------------------------------------------------------
    // 7. 明细接口：归因不串

    @Test
    void detailEndpoints_attributeOnlyThisTrade() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TM1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "明细账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "5000");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);

        // 别的交易的订单 + 同账户手动单：不应出现在本交易明细里
        Order ownOrder = orderRepository.save(new Order(
                UUID.randomUUID(), task.getAccountId(), instrumentId, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "FILLED", "PAPER",
                "trade-own-" + UUID.randomUUID(), Instant.now(), Instant.now()));
        ownOrder.setTradeTaskId(task.getId());
        orderRepository.save(ownOrder);
        orderRepository.save(new Order(
                UUID.randomUUID(), task.getAccountId(), instrumentId, "SELL",
                new BigDecimal("1"), new BigDecimal("110"), "FILLED", "PAPER",
                "trade-manual-" + UUID.randomUUID(), Instant.now(), Instant.now()));

        // 订单明细：只含本交易订单
        MvcResult orders = mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId + "/orders")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(1))
                .andReturn();
        assertThat(responseBody(orders)).contains("trade-own-");
        assertThat(responseBody(orders)).doesNotContain("trade-manual-");

        // 成交明细（经订单归因）与统计：fees 来自 fills
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId + "/fills")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(0));

        // 信号 / 计划 / 影子 / 日志：空但结构完整
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId + "/signals")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items").isArray())
                .andExpect(jsonPath("$.total").value(0));
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId + "/plans")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(0));
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId + "/logs")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(2));

        // 持仓页签：桶 × 标的过滤
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId + "/positions")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(0));
    }

    /** 持仓页签只返回本交易资金桶的行：同桶多空两行都在，别的桶的行不返回。 */
    @Test
    void positions_returnsOnlyRowsOfThisTradeBucket() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TM2");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "持仓桶账户", "20000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);

        Position longRow = new Position(
                task.getAccountId(), instrumentId, new BigDecimal("10"), new BigDecimal("100"), null);
        longRow.setDirection("LONG");
        longRow.setAllocationId(task.getAllocationId());
        longRow.setTradeTaskId(task.getId());
        positionRepository.save(longRow);
        Position shortRow = new Position(
                task.getAccountId(), instrumentId, new BigDecimal("4"), new BigDecimal("110"), null);
        shortRow.setDirection("SHORT");
        shortRow.setAllocationId(task.getAllocationId());
        shortRow.setTradeTaskId(task.getId());
        positionRepository.save(shortRow);
        Position otherBucketRow = new Position(
                task.getAccountId(), instrumentId, new BigDecimal("7"), new BigDecimal("105"), null);
        String otherStrategyId = seedStrategy(ctx.userId(), instrumentId);
        StrategyAllocation otherBucket = allocationRepository.save(StrategyAllocation.of(
                ctx.userId(), task.getAccountId(),
                strategyRepository.findByPublicId(UUID.fromString(otherStrategyId)).orElseThrow().getId(),
                new BigDecimal("3000"), null));
        otherBucketRow.setAllocationId(otherBucket.getId());
        positionRepository.save(otherBucketRow);

        MvcResult result = mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId + "/positions")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(2))
                .andReturn();
        JsonNode items = jsonNodeBody(result).get("items");
        assertThat(items).hasSize(2);
        java.util.List<String> sides = new java.util.ArrayList<>();
        for (JsonNode item : items) {
            sides.add(item.get("side").asString());
            assertThat(item.get("quantity").asString()).isIn("10", "4");
        }
        assertThat(sides).containsExactlyInAnyOrder("LONG", "SHORT");
    }

    /**
     * V66 D3：共享桶下 A、B 各自只看到自己的持仓行（含 positionId / tradeTaskPublicId / tradeTaskName），
     * 同桶归属未定（trade_task_id 为空）的存量行不出现在 A 的持仓页签。
     */
    @Test
    void positions_sharedBucketShowsOnlyOwnShareAndExcludesUnownedRow() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TM3");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "共享桶持仓账户", "20000");
        seedCandle(instrumentId, "1d", 100);
        String strategyBId = seedStrategy(ctx.userId(), instrumentId);
        String taskAPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "8000");
        enableTask(ctx.token(), taskAPublicId);
        String taskBPublicId = createTask(ctx.token(), accountPublicId, strategyBId, instrumentId, "1d", "4000");
        enableTask(ctx.token(), taskBPublicId);
        TradeTask taskA = taskByPublicId(taskAPublicId);
        TradeTask taskB = taskByPublicId(taskBPublicId);
        assertThat(taskA.getAllocationId()).isNotNull();
        // 共享桶：B 与 A 指向同一资金桶（同账户 × 标的 × 桶）
        taskB.setAllocationId(taskA.getAllocationId());
        tradeTaskRepository.save(taskB);
        taskB = taskByPublicId(taskBPublicId);
        assertThat(taskB.getAllocationId()).isEqualTo(taskA.getAllocationId());

        Position rowA = new Position(
                taskA.getAccountId(), instrumentId, new BigDecimal("7"), new BigDecimal("100"), null);
        rowA.setDirection("LONG");
        rowA.setAllocationId(taskA.getAllocationId());
        rowA.setTradeTaskId(taskA.getId());
        rowA = positionRepository.save(rowA);
        Position rowB = new Position(
                taskB.getAccountId(), instrumentId, new BigDecimal("3"), new BigDecimal("100"), null);
        rowB.setDirection("LONG");
        rowB.setAllocationId(taskA.getAllocationId());
        rowB.setTradeTaskId(taskB.getId());
        rowB = positionRepository.save(rowB);
        // 同桶无归属存量行：不得出现在任何交易的页签
        Position unowned = new Position(
                taskA.getAccountId(), instrumentId, new BigDecimal("5"), new BigDecimal("99"), null);
        unowned.setDirection("LONG");
        unowned.setAllocationId(taskA.getAllocationId());
        unowned = positionRepository.save(unowned);

        var bodyA = jsonNodeBody(mockMvc.perform(
                        get("/api/v1/trade-tasks/" + taskAPublicId + "/positions")
                                .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(1))
                .andReturn());
        JsonNode itemA = bodyA.get("items").get(0);
        assertThat(itemA.get("positionId").asLong()).isEqualTo(rowA.getId());
        assertThat(itemA.get("tradeTaskPublicId").asString()).isEqualTo(taskAPublicId);
        assertThat(itemA.get("tradeTaskName").asString()).isEqualTo(taskA.getName());
        assertThat(itemA.get("quantity").asString()).isEqualTo("7");

        var bodyB = jsonNodeBody(mockMvc.perform(
                        get("/api/v1/trade-tasks/" + taskBPublicId + "/positions")
                                .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(1))
                .andReturn());
        JsonNode itemB = bodyB.get("items").get(0);
        assertThat(itemB.get("positionId").asLong()).isEqualTo(rowB.getId());
        assertThat(itemB.get("tradeTaskPublicId").asString()).isEqualTo(taskBPublicId);
        assertThat(itemB.get("quantity").asString()).isEqualTo("3");
        assertThat(unowned.getId()).isNotNull();
    }

    // ------------------------------------------------------------------
    // 8. 存量懒迁移

    @Test
    void list_importsLegacySubscriptionsIdempotently() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TI1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "导入账户", "10000");

        // 旧链路：订阅 ACTIVE + PAPER 执行配置（PUT execution 带 maxNotional）
        MvcResult subscriptionResult = mockMvc.perform(post("/api/v1/strategy-subscriptions")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"strategyPublicId\":\"" + strategyId
                                + "\",\"instrumentId\":\"" + instrumentId + "\",\"interval\":\"1d\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        String subscriptionPublicId = jsonField(subscriptionResult, "publicId");
        mockMvc.perform(put("/api/v1/strategy-subscriptions/" + subscriptionPublicId + "/execution")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountPublicId
                                + "\",\"maxNotional\":\"300\"}"))
                .andExpect(status().isOk());

        // 第一次 list：懒迁移出 IMPORTED 交易（金额取 maxNotional）
        MvcResult first = mockMvc.perform(get("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.summary.total").value(1))
                .andReturn();
        String importedPublicId = jsonNodeBody(first).get("items").get(0).get("publicId").asString();
        assertThat(jsonNodeBody(first).get("items").get(0).get("origin").asString()).isEqualTo("IMPORTED");
        assertThat(jsonNodeBody(first).get("items").get(0).get("enabled").asBoolean()).isTrue();
        assertThat(jsonNodeBody(first).get("items").get(0).get("amount").asString()).isEqualTo("300");
        // 导入的交易执行方式：无模式行 → MANUAL
        assertThat(jsonNodeBody(first).get("items").get(0).get("executionMode").asString()).isEqualTo("MANUAL");
        // 日志 IMPORTED
        TradeTask imported = taskByPublicId(importedPublicId);
        assertThat(tradeTaskLogRepository.findByTradeTaskIdOrderByCreatedAtDesc(imported.getId()))
                .anySatisfy(logRow -> assertThat(logRow.getEvent()).isEqualTo("IMPORTED"));

        // 第二次 list：幂等（不重复导入）
        mockMvc.perform(get("/api/v1/trade-tasks").header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.summary.total").value(1))
                .andExpect(jsonPath("$.items[0].publicId").value(importedPublicId));

        // 手动创建的交易不受影响（同键订阅被 IMPORTED 交易占用 → 409）
        mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBody(accountPublicId, strategyId, instrumentId, "1d", "100")))
                .andExpect(status().isConflict());
    }

    // ------------------------------------------------------------------
    // 9. 旧接口守卫：订阅被交易引用时 409

    @Test
    void legacySubscriptionDelete_blockedWhenTradeUsesIt() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TS1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "旧接口账户", "10000");
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        TradeTask task = taskByPublicId(taskPublicId);
        String subscriptionPublicId = subscriptionRepository.findById(task.getSubscriptionId())
                .orElseThrow().getPublicId().toString();

        mockMvc.perform(delete("/api/v1/strategy-subscriptions/" + subscriptionPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.messageZh").value("该订阅已被交易使用，请在交易管理中处理"));

        // 删除交易后可以删订阅
        mockMvc.perform(delete("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isNoContent());
        mockMvc.perform(delete("/api/v1/strategy-subscriptions/" + subscriptionPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isNoContent());
    }

    // ------------------------------------------------------------------
    // 10. 端到端：开启的交易 → 信号 → 计划 → 订单 全链路归因

    @Test
    void endToEnd_signalPlanOrderCarryTradeTaskId() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TE2E");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "端到端账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "5000");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);

        // 游标置于当前最大信号 id：模拟已部署系统
        long maxId = signalRepository.findFirstByOrderByIdDesc().map(Signal::getId).orElse(0L);
        ExecutionTaskCursor cursor = cursorRepository.findById("signals_plan.last_id")
                .orElseGet(() -> ExecutionTaskCursor.of("signals_plan.last_id", 0L));
        cursor.advance(maxId);
        cursorRepository.save(cursor);

        // 插入一条信号（同订阅、同标的、同周期，带止损止盈）
        Candle bar = candleRepository
                .findByInstrumentIdAndBarIntervalOrderByOpenTimeAsc(instrumentId, "1d").get(0);
        Signal signal = signalRepository.save(new Signal(
                task.getStrategyId(), null, task.getSubscriptionId(), instrumentId, "1d", "BUY",
                new BigDecimal("1"), bar.getOpenTime(),
                // 入场 100、止损 80（距离 20%）：显式放宽 B15 的 8% 缺省上限，避免被误拒
                Map.of("stop", "80", "target", "130", "max_stop_pct", "0.5"), "trade-task-e2e",
                Instant.now()));

        poller.pollOnce();

        // 计划带 trade_task_id 且自动执行
        var plans = planRepository.findAll().stream()
                .filter(p -> signal.getId().equals(p.getSignalId())).toList();
        assertThat(plans).hasSize(1);
        assertThat(plans.get(0).getTradeTaskId()).isEqualTo(task.getId());
        assertThat(plans.get(0).getOrderPublicId()).isNotNull();

        // 订单带 trade_task_id 与桶归因
        Order order = orderRepository.findByPublicId(plans.get(0).getOrderPublicId()).orElseThrow();
        assertThat(order.getTradeTaskId()).isEqualTo(task.getId());
        assertThat(order.getAllocationId()).isEqualTo(task.getAllocationId());

        // 明细接口能看到全链路
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId + "/plans")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(1))
                .andExpect(jsonPath("$.items[0].status").value("EXECUTED"));
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId + "/orders")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(1))
                .andExpect(jsonPath("$.items[0].autoExecuted").value(true))
                // 订单页签关联信号（需求 §5.8）
                .andExpect(jsonPath("$.items[0].signal.id").value(signal.getId()))
                .andExpect(jsonPath("$.items[0].signal.side").value("BUY"));
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId + "/signals")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(1));
        // 计划页签带止损止盈与数量
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId + "/plans")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.items[0].entry").value("100"))
                .andExpect(jsonPath("$.items[0].stop").value("80"))
                .andExpect(jsonPath("$.items[0].qty").isNotEmpty());

        // 视图统计：订单数 1、未实现盈亏按桶 × 标的
        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.ordersCount").value(1))
                .andExpect(jsonPath("$.lastOrderAt").isNotEmpty())
                .andExpect(jsonPath("$.lastSignalAt").isNotEmpty())
                .andExpect(jsonPath("$.usedAmount").isNotEmpty())
                .andExpect(jsonPath("$.blockedCount").value(0))
                .andExpect(jsonPath("$.maxDrawdown").value("0"))
                .andExpect(jsonPath("$.status").value("RUNNING"));
    }

    /**
     * 明细汇总补齐（需求 §5.8）：最大回撤按平仓顺序的已实现盈亏峰值回撤，
     * 拦截次数只统计 AUTO_REJECTED / PLAN_REJECTED（MANUAL 等不算）。
     */
    @Test
    void detail_maxDrawdownAndBlockedCount() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TDD1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "回撤账户", "20000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "5000");
        TradeTask task = taskByPublicId(taskPublicId);

        // 第一笔 +10（100 → 110），第二笔 -20（100 → 80）：峰值 10 回落到 -10，回撤 20
        Instant t0 = Instant.parse("2026-12-01T01:00:00Z");
        saveFilled(task, instrumentId, "BUY", "1", "100", t0);
        saveFilled(task, instrumentId, "SELL", "1", "110", t0.plusSeconds(60));
        saveFilled(task, instrumentId, "BUY", "1", "100", t0.plusSeconds(120));
        saveFilled(task, instrumentId, "SELL", "1", "80", t0.plusSeconds(180));

        // 拦截：两条风控 / 计划拒绝 + 一条 MANUAL（不计入）
        shadowOrderRepository.save(shadowFor(task, instrumentId, ShadowOrder.Reason.AUTO_REJECTED, t0));
        shadowOrderRepository.save(shadowFor(task, instrumentId, ShadowOrder.Reason.PLAN_REJECTED, t0.plusSeconds(1)));
        shadowOrderRepository.save(shadowFor(task, instrumentId, ShadowOrder.Reason.MANUAL, t0.plusSeconds(2)));

        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.realizedPnl").value("-10"))
                .andExpect(jsonPath("$.closedTrades").value(2))
                .andExpect(jsonPath("$.winCount").value(1))
                .andExpect(jsonPath("$.maxDrawdown").value("20"))
                .andExpect(jsonPath("$.blockedCount").value(2))
                .andExpect(jsonPath("$.profitFactor").value("0.5"))
                .andExpect(jsonPath("$.expectancy").value("-5"));
    }

    /**
     * 运行诊断（需求 §5.8 / T9）：未开启 → BLOCKED；开启但没信号 → WARNING；
     * 有信号且无异常 → HEALTHY；最近一次自动执行被拒 → WARNING 并给出原因。
     */
    @Test
    void diagnosis_explainsWhyNoOrders() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TDG1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "诊断账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        TradeTask task = taskByPublicId(taskPublicId);

        JsonNode body = diagnosisBody(ctx.token(), taskPublicId);
        assertThat(body.get("status").asString()).isEqualTo("BLOCKED");
        assertThat(checkLevel(body, "ENABLED")).isEqualTo("BLOCK");

        enableTask(ctx.token(), taskPublicId);
        body = diagnosisBody(ctx.token(), taskPublicId);
        assertThat(body.get("status").asString()).isEqualTo("WARNING");
        assertThat(checkLevel(body, "ENABLED")).isEqualTo("OK");
        assertThat(checkLevel(body, "SIGNAL")).isEqualTo("WARN");

        // 有信号 → 只保留 INFO，整体 HEALTHY
        Signal diagnosisSignal = signalRepository.save(new Signal(
                task.getStrategyId(), null, task.getSubscriptionId(), instrumentId, "1d", "BUY",
                new BigDecimal("1"), Instant.now().minusSeconds(60),
                Map.of("stop", "90", "target", "120"), "diagnosis-test", Instant.now()));
        body = diagnosisBody(ctx.token(), taskPublicId);
        assertThat(body.get("status").asString()).isEqualTo("HEALTHY");
        assertThat(checkLevel(body, "SIGNAL")).isEqualTo("INFO");
        assertThat(body.get("recentFlow").get("signal").isNull()).isFalse();

        // 最近一次自动执行被拒 → WARNING，文案带拒绝原因
        ShadowOrder rejected = ShadowOrder.open(
                task.getUserId(), task.getAccountId(), task.getStrategyId(), null,
                diagnosisSignal.getId(), null, instrumentId, task.getBarInterval(), "INTRADAY",
                Side.LONG, new BigDecimal("100"), null, null,
                null, null, ShadowOrder.Reason.AUTO_REJECTED, "单笔名义超过上限");
        rejected.setTradeTaskId(task.getId());
        shadowOrderRepository.save(rejected);

        body = diagnosisBody(ctx.token(), taskPublicId);
        assertThat(body.get("status").asString()).isEqualTo("WARNING");
        assertThat(checkLevel(body, "LAST_REJECTION")).isEqualTo("WARN");
        assertThat(checkMessage(body, "LAST_REJECTION")).contains("单笔名义超过上限");
        assertThat(body.get("recentFlow").get("lastShadow").get("reason").asString())
                .isEqualTo("AUTO_REJECTED");
    }

    /** T12：用交易参数创建回测（策略 / 标的 / 周期 / 金额取自交易）。 */
    @Test
    void backtest_createsJobFromTradeParameters() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TBT1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "回测账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");
        TradeTask task = taskByPublicId(taskPublicId);

        var strategy = strategyRepository.findById(task.getStrategyId()).orElseThrow();
        strategyVersionRepository.save(new StrategyVersion(
                strategy, 1, "PYTHON",
                "def on_bar(ctx):\n    pass\n",
                "def on_bar(ctx):\n    pass\n",
                "OK", null, Instant.now()));

        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/backtest")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.strategyPublicId").value(strategyId))
                .andExpect(jsonPath("$.instrumentId").value(instrumentId))
                .andExpect(jsonPath("$.interval").value("1d"))
                .andExpect(jsonPath("$.initialCash").value("500"))
                .andExpect(jsonPath("$.status").value("PENDING"))
                .andExpect(jsonPath("$.paramsHash").isNotEmpty());
    }

    /** 批量关闭（T10）：逐条执行；不存在的交易记失败，不影响其它交易。 */
    @Test
    void disableBatch_reportsPartialSuccess() throws Exception {
        UserContext ctx = newUser();
        String instrumentA = seedInstrument("TBA1");
        String instrumentB = seedInstrument("TBA2");
        String strategyA = seedStrategy(ctx.userId(), instrumentA);
        String strategyB = seedStrategy(ctx.userId(), instrumentB);
        String accountPublicId = createAccount(ctx.token(), "批量关闭账户", "10000");
        seedCandle(instrumentA, "1d", 100);
        seedCandle(instrumentB, "1d", 100);
        String taskA = createTask(ctx.token(), accountPublicId, strategyA, instrumentA, "1d", "500");
        String taskB = createTask(ctx.token(), accountPublicId, strategyB, instrumentB, "1d", "500");

        mockMvc.perform(post("/api/v1/trade-tasks/disable-batch")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"publicIds\":[\"" + taskA + "\",\"" + taskB
                                + "\",\"00000000-0000-0000-0000-000000000000\"],"
                                + "\"closePositions\":false}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.requested").value(3))
                .andExpect(jsonPath("$.disabled").value(2))
                .andExpect(jsonPath("$.failed.length()").value(1));

        assertThat(taskByPublicId(taskA).isEnabled()).isFalse();
        assertThat(taskByPublicId(taskB).isEnabled()).isFalse();
    }

    private JsonNode diagnosisBody(String token, String taskPublicId) throws Exception {        MvcResult result = mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId + "/diagnosis")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token)))
                .andExpect(status().isOk())
                .andReturn();
        return jsonNodeBody(result);
    }

    private String checkLevel(JsonNode body, String code) {
        for (JsonNode check : body.get("checks")) {
            if (code.equals(check.get("code").asString())) {
                return check.get("level").asString();
            }
        }
        throw new AssertionError("diagnosis check not found: " + code);
    }

    private String checkMessage(JsonNode body, String code) {
        for (JsonNode check : body.get("checks")) {
            if (code.equals(check.get("code").asString())) {
                return check.get("message").asString();
            }
        }
        throw new AssertionError("diagnosis check not found: " + code);
    }

    private void saveFilled(
            TradeTask task, String instrumentId, String side, String qty, String price, Instant at) {
        Order order = orderRepository.save(new Order(
                UUID.randomUUID(), task.getAccountId(), instrumentId, side,
                new BigDecimal(qty), new BigDecimal(price), "FILLED", "PAPER",
                "trade-dd-" + UUID.randomUUID(), at, at));
        order.setTradeTaskId(task.getId());
        orderRepository.save(order);
    }

    private ShadowOrder shadowFor(
            TradeTask task, String instrumentId, ShadowOrder.Reason reason, Instant at) {
        // 影子订单对 signals(id) 有外键：先造一条真实信号，不能再用 0 占位。
        Signal source = signalRepository.save(new Signal(
                task.getStrategyId(), null, task.getSubscriptionId(), instrumentId,
                task.getBarInterval(), "BUY", BigDecimal.ONE, at, Map.of(),
                "trade-task-shadow", Instant.now()));
        ShadowOrder shadow = ShadowOrder.open(
                task.getUserId(), task.getAccountId(), task.getStrategyId(), null,
                source.getId(), null, instrumentId, task.getBarInterval(), "INTRADAY",
                Side.LONG, new BigDecimal("100"), null, null,
                null, null, reason, "测试拦截");
        shadow.setTradeTaskId(task.getId());
        shadow.setOpenedAt(at);
        return shadow;
    }

    /** 交易未开启 / 已暂停时：计划的派发被交易守卫拦截，不自动执行。 */
    @Test
    void endToEnd_disabledTradeBlocksAutoDispatch() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("TE2X");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "守卫账户", "10000");
        seedCandle(instrumentId, "1d", 100);
        String taskPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "5000");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);

        // 开启后直接关订阅不关交易？不——走正路：关闭交易（订阅 OFF），再手工把订阅置回 ACTIVE 模拟旧入口改动
        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/disable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk());
        StrategySubscription subscription = subscriptionRepository.findById(task.getSubscriptionId()).orElseThrow();
        subscription.setStatus("ACTIVE");
        subscription.setExecutionJson(Map.of(
                "mode", "PAPER",
                "accountPublicId", accountPublicId,
                "maxNotional", "5000"));
        subscriptionRepository.save(subscription);

        long maxId = signalRepository.findFirstByOrderByIdDesc().map(Signal::getId).orElse(0L);
        ExecutionTaskCursor cursor = cursorRepository.findById("signals_plan.last_id")
                .orElseGet(() -> ExecutionTaskCursor.of("signals_plan.last_id", 0L));
        cursor.advance(maxId);
        cursorRepository.save(cursor);
        Candle bar = candleRepository
                .findByInstrumentIdAndBarIntervalOrderByOpenTimeAsc(instrumentId, "1d").get(0);
        Signal signal = signalRepository.save(new Signal(
                task.getStrategyId(), null, task.getSubscriptionId(), instrumentId, "1d", "BUY",
                new BigDecimal("1"), bar.getOpenTime(),
                // 入场 100、止损 80（距离 20%）：显式放宽 B15 的 8% 缺省上限，避免被误拒
                Map.of("stop", "80", "target", "130", "max_stop_pct", "0.5"), "trade-task-guard",
                Instant.now()));

        poller.pollOnce();

        // 计划仍会生成（订阅 ACTIVE），但派发被交易守卫拦截：不自动执行、记 MANUAL 影子与说明
        var plans = planRepository.findAll().stream()
                .filter(p -> signal.getId().equals(p.getSignalId())).toList();
        assertThat(plans).hasSize(1);
        assertThat(plans.get(0).getStatus()).isEqualTo("DRAFT");
        assertThat(plans.get(0).getExecutionNote()).isEqualTo("交易未开启或已暂停，未自动执行");
        assertThat(shadowOrderRepository.findBySignalId(signal.getId())).isPresent();
        assertThat(orderRepository.findByTradeTaskId(task.getId())).isEmpty();

        // 运行日志（B-F4）能看到「为什么没下单」：MANUAL 影子并入时间线
        MvcResult logs = mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId + "/logs")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andReturn();
        assertThat(responseBody(logs)).contains("交易未开启或已暂停，未自动执行");
        assertThat(responseBody(logs)).contains("\"event\":\"MANUAL\"");
    }

    // ------------------------------------------------------------------
    // 11. 列表过滤与 summary

    @Test
    void list_filtersAndSummary() throws Exception {
        UserContext ctx = newUser();
        String instrumentA = seedInstrument("TF1");
        String instrumentB = seedInstrument("TF2");
        String strategyId = seedStrategy(ctx.userId(), instrumentA);
        String accountPublicId = createAccount(ctx.token(), "过滤账户", "20000");
        seedCandle(instrumentA, "1d", 100);
        seedCandle(instrumentB, "1h", 100);
        String running = createTask(ctx.token(), accountPublicId, strategyId, instrumentA, "1d", "1000");
        enableTask(ctx.token(), running);
        String off = createTask(ctx.token(), accountPublicId, strategyId, instrumentB, "1h", "1000");

        // status=RUNNING
        MvcResult result = mockMvc.perform(get("/api/v1/trade-tasks?status=RUNNING")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.summary.total").value(1))
                .andExpect(jsonPath("$.summary.running").value(1))
                .andExpect(jsonPath("$.summary.off").value(0))
                .andReturn();
        assertThat(responseBody(result)).contains(instrumentA);

        // interval / instrumentId 过滤
        mockMvc.perform(get("/api/v1/trade-tasks?interval=1h")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.summary.total").value(1));
        // mode=PAPER 按账户模式
        mockMvc.perform(get("/api/v1/trade-tasks?mode=PAPER")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.summary.total").value(2));
        // q 名称模糊（缺省名称截断到 64 字，用稳定前缀匹配 A 而不是 B）
        mockMvc.perform(get("/api/v1/trade-tasks?q=BINANCE:SPOT:TF1")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.summary.total").value(1));
        // 分页
        mockMvc.perform(get("/api/v1/trade-tasks?page=0&size=1")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.items.length()").value(1))
                .andExpect(jsonPath("$.total").value(2));

        // 给运行中的交易补一笔完整平仓：BUY 1@100 → SELL 1@110，今日已实现 +10
        TradeTask runningTask = taskByPublicId(running);
        Instant now = Instant.now();
        Order buy = orderRepository.save(new Order(
                UUID.randomUUID(), runningTask.getAccountId(), instrumentA, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "FILLED", "PAPER",
                "trade-pnl-buy-" + UUID.randomUUID(), now.minusSeconds(120), now.minusSeconds(120)));
        buy.setTradeTaskId(runningTask.getId());
        orderRepository.save(buy);
        Order sell = orderRepository.save(new Order(
                UUID.randomUUID(), runningTask.getAccountId(), instrumentA, "SELL",
                new BigDecimal("1"), new BigDecimal("110"), "FILLED", "PAPER",
                "trade-pnl-sell-" + UUID.randomUUID(), now.minusSeconds(60), now.minusSeconds(60)));
        sell.setTradeTaskId(runningTask.getId());
        orderRepository.save(sell);

        // 汇总：已实现 / 今日 / 累计 / 手续费 / 平仓数 / 胜率
        mockMvc.perform(get("/api/v1/trade-tasks?sort=totalPnl&dir=desc")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.summary.realizedPnl").value("10"))
                .andExpect(jsonPath("$.summary.todayPnl").value("10"))
                .andExpect(jsonPath("$.summary.totalPnl").value("10"))
                .andExpect(jsonPath("$.summary.fees").value("0"))
                .andExpect(jsonPath("$.summary.closedTrades").value(1))
                .andExpect(jsonPath("$.summary.winCount").value(1))
                .andExpect(jsonPath("$.summary.winRate").value("1"))
                .andExpect(jsonPath("$.items[0].publicId").value(running));

        // 盈亏升序：无盈亏的 off 交易排前面
        mockMvc.perform(get("/api/v1/trade-tasks?sort=totalPnl&dir=asc")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.items[0].publicId").value(off));

        // 创建日期范围（含首尾）；非法日期忽略
        String today = java.time.LocalDate.now(java.time.ZoneOffset.UTC).toString();
        String tomorrow = java.time.LocalDate.now(java.time.ZoneOffset.UTC).plusDays(1).toString();
        mockMvc.perform(get("/api/v1/trade-tasks?from=" + today + "&to=" + today)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.summary.total").value(2));
        mockMvc.perform(get("/api/v1/trade-tasks?from=" + tomorrow)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.summary.total").value(0));
        mockMvc.perform(get("/api/v1/trade-tasks?from=2026-99-99")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(jsonPath("$.summary.total").value(2));
    }

    // ------------------------------------------------------------------
    // R20：真实执行意图与 Deepcoin 执行连接路由（保存时结构校验）

    @Test
    void create_realWithValidDeepcoinRoute_persistsAndReturnsConnection() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("DRC1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "真实路由账户", "10000");
        Account account = accountByPublicId(accountPublicId);
        Connection connection = seedDeepcoinConnection(
                ctx.userId(), account.getId(), "DEEPCOIN", "MAINNET", "ACTIVE");

        MvcResult result = mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBodyWithExecution(
                                accountPublicId, strategyId, instrumentId, "1d", "1000",
                                "REAL", connection.getPublicId().toString())))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.executionChannel").value("REAL"))
                .andExpect(jsonPath("$.executionConnection.publicId")
                        .value(connection.getPublicId().toString()))
                .andExpect(jsonPath("$.executionConnection.venue").value("DEEPCOIN"))
                .andExpect(jsonPath("$.executionConnection.network").value("MAINNET"))
                .andExpect(jsonPath("$.executionConnection.label").value(connection.getLabel()))
                .andExpect(jsonPath("$.executionConnection.status").value("ACTIVE"))
                .andExpect(jsonPath("$.executionConnection.statusReason").value(jsonNull()))
                .andReturn();
        String publicId = jsonField(result, "publicId");

        TradeTask task = taskByPublicId(publicId);
        assertThat(task.getExecutionChannel()).isEqualTo("REAL");
        assertThat(task.getExecutionConnectionId()).isEqualTo(connection.getId());
    }

    @Test
    void create_shadowDefaultsAndExplicitShadowClearsConnection() throws Exception {
        UserContext ctx = newUser();
        String accountPublicId = createAccount(ctx.token(), "影子路由账户", "10000");
        Account account = accountByPublicId(accountPublicId);

        String instrumentA = seedInstrument("DRS1");
        String strategyA = seedStrategy(ctx.userId(), instrumentA);
        MvcResult defaultShadow = mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBody(accountPublicId, strategyA, instrumentA, "1d", "500")))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.executionChannel").value("SHADOW"))
                .andExpect(jsonPath("$.executionConnection").value(jsonNull()))
                .andExpect(jsonPath("$.status").value("OFF"))
                .andExpect(jsonPath("$.enabled").value(false))
                .andReturn();
        TradeTask shadowTask = taskByPublicId(jsonField(defaultShadow, "publicId"));
        assertThat(shadowTask.getExecutionChannel()).isEqualTo("SHADOW");
        assertThat(shadowTask.getExecutionConnectionId()).isNull();

        String instrumentB = seedInstrument("DRS2");
        String strategyB = seedStrategy(ctx.userId(), instrumentB);
        Connection connection = seedDeepcoinConnection(
                ctx.userId(), account.getId(), "DEEPCOIN", "MAINNET", "ACTIVE");
        MvcResult explicitShadow = mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBodyWithExecution(
                                accountPublicId, strategyB, instrumentB, "1d", "500",
                                "SHADOW", connection.getPublicId().toString())))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.executionChannel").value("SHADOW"))
                .andExpect(jsonPath("$.executionConnection").value(jsonNull()))
                .andReturn();
        TradeTask explicitTask = taskByPublicId(jsonField(explicitShadow, "publicId"));
        assertThat(explicitTask.getExecutionChannel()).isEqualTo("SHADOW");
        assertThat(explicitTask.getExecutionConnectionId())
                .as("SHADOW 保存时清空连接")
                .isNull();
    }

    @Test
    void create_realRouteValidation_returns422WithStableCodes() throws Exception {
        UserContext ctx = newUser();
        UserContext other = newUser();
        String instrumentId = seedInstrument("DRV1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        // 一个账户至多绑定一个连接（uq_exchange_connections_account），每个用例用独立账户
        String missingAccount = createAccount(ctx.token(), "校验-缺连接", "10000");
        String notOwnedAccount = createAccount(ctx.token(), "校验-非本人", "10000");
        Account notOwnedHost = accountByPublicId(notOwnedAccount);
        String mismatchAccount = createAccount(ctx.token(), "校验-错账户", "10000");
        String hostAccountPid = createAccount(ctx.token(), "校验-连接宿主", "10000");
        Account connectionHost = accountByPublicId(hostAccountPid);
        String venueAccount = createAccount(ctx.token(), "校验-非DEEPCOIN", "10000");
        Account venueHost = accountByPublicId(venueAccount);
        String testnetAccount = createAccount(ctx.token(), "校验-TESTNET", "10000");
        Account testnetHost = accountByPublicId(testnetAccount);
        String pendingAccount = createAccount(ctx.token(), "校验-未校验", "10000");
        Account pendingHost = accountByPublicId(pendingAccount);

        Connection otherOwned = seedDeepcoinConnection(
                other.userId(), notOwnedHost.getId(), "DEEPCOIN", "MAINNET", "ACTIVE");
        Connection wrongAccount = seedDeepcoinConnection(
                ctx.userId(), connectionHost.getId(), "DEEPCOIN", "MAINNET", "ACTIVE");
        Connection nullAccount = seedDeepcoinConnection(
                ctx.userId(), null, "DEEPCOIN", "MAINNET", "ACTIVE");
        Connection binance = seedDeepcoinConnection(
                ctx.userId(), venueHost.getId(), "BINANCE", "MAINNET", "ACTIVE");
        Connection testnet = seedDeepcoinConnection(
                ctx.userId(), testnetHost.getId(), "DEEPCOIN", "TESTNET", "ACTIVE");
        Connection pending = seedDeepcoinConnection(
                ctx.userId(), pendingHost.getId(), "DEEPCOIN", "MAINNET", "PENDING");

        assertCreateRouteRejected(ctx.token(), missingAccount, strategyId, instrumentId,
                "REAL", null, "ROUTE_CONNECTION_MISSING");
        assertCreateRouteRejected(ctx.token(), missingAccount, strategyId, instrumentId,
                "REAL", UUID.randomUUID().toString(), "ROUTE_CONNECTION_MISSING");
        assertCreateRouteRejected(ctx.token(), notOwnedAccount, strategyId, instrumentId,
                "REAL", otherOwned.getPublicId().toString(), "ROUTE_CONNECTION_NOT_OWNED");
        assertCreateRouteRejected(ctx.token(), mismatchAccount, strategyId, instrumentId,
                "REAL", wrongAccount.getPublicId().toString(), "ROUTE_CONNECTION_ACCOUNT_MISMATCH");
        assertCreateRouteRejected(ctx.token(), mismatchAccount, strategyId, instrumentId,
                "REAL", nullAccount.getPublicId().toString(), "ROUTE_CONNECTION_ACCOUNT_MISMATCH");
        assertCreateRouteRejected(ctx.token(), venueAccount, strategyId, instrumentId,
                "REAL", binance.getPublicId().toString(), "ROUTE_CONNECTION_VENUE");
        assertCreateRouteRejected(ctx.token(), testnetAccount, strategyId, instrumentId,
                "REAL", testnet.getPublicId().toString(), "ROUTE_CONNECTION_NETWORK");
        assertCreateRouteRejected(ctx.token(), pendingAccount, strategyId, instrumentId,
                "REAL", pending.getPublicId().toString(), "ROUTE_CONNECTION_NOT_ACTIVE");

        // 非法枚举值走 400；结构校验失败不产生交易记录
        mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBodyWithExecution(
                                missingAccount, strategyId, instrumentId, "1d", "500", "LIVE", null)))
                .andExpect(status().isBadRequest());
        assertThat(tradeTaskRepository.findByUserIdOrderByCreatedAtDesc(ctx.userId()))
                .as("结构校验失败不得创建交易")
                .isEmpty();
    }

    @Test
    void patch_realRouteSwitchesAndValidatesConnection() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("DRP1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "路由编辑账户", "10000");
        Account account = accountByPublicId(accountPublicId);
        Connection connection = seedDeepcoinConnection(
                ctx.userId(), account.getId(), "DEEPCOIN", "MAINNET", "PENDING");
        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "1d", "500");

        mockMvc.perform(get("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.executionChannel").value("SHADOW"))
                .andExpect(jsonPath("$.executionConnection").value(jsonNull()));

        // 未校验（PENDING）连接不能绑定为 REAL 路由
        mockMvc.perform(patch("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"executionChannel\":\"REAL\",\"executionConnectionPublicId\":\""
                                + connection.getPublicId() + "\"}"))
                .andExpect(status().is(422))
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value("ROUTE_CONNECTION_NOT_ACTIVE"));
        TradeTask task = taskByPublicId(taskPublicId);
        assertThat(task.getExecutionChannel()).isEqualTo("SHADOW");
        assertThat(task.getExecutionConnectionId()).isNull();

        connection.setStatus("ACTIVE");
        connectionRepository.saveAndFlush(connection);

        mockMvc.perform(patch("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"executionChannel\":\"REAL\",\"executionConnectionPublicId\":\""
                                + connection.getPublicId() + "\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.executionChannel").value("REAL"))
                .andExpect(jsonPath("$.executionConnection.publicId")
                        .value(connection.getPublicId().toString()))
                .andExpect(jsonPath("$.executionConnection.status").value("ACTIVE"));
        task = taskByPublicId(taskPublicId);
        assertThat(task.getExecutionChannel()).isEqualTo("REAL");
        assertThat(task.getExecutionConnectionId()).isEqualTo(connection.getId());

        mockMvc.perform(patch("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"executionChannel\":\"SHADOW\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.executionChannel").value("SHADOW"))
                .andExpect(jsonPath("$.executionConnection").value(jsonNull()));
        task = taskByPublicId(taskPublicId);
        assertThat(task.getExecutionChannel()).isEqualTo("SHADOW");
        assertThat(task.getExecutionConnectionId()).isNull();
    }

    @Test
    void patch_realTaskAccountChange_requiresMatchingRouteConnection() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("DRA1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "换账户路由账户", "10000");
        String otherAccountPublicId = createAccount(ctx.token(), "换账户目标账户", "10000");
        Account account = accountByPublicId(accountPublicId);
        Connection connection = seedDeepcoinConnection(
                ctx.userId(), account.getId(), "DEEPCOIN", "MAINNET", "ACTIVE");

        MvcResult created = mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBodyWithExecution(
                                accountPublicId, strategyId, instrumentId, "1d", "500",
                                "REAL", connection.getPublicId().toString())))
                .andExpect(status().isCreated())
                .andReturn();
        String taskPublicId = jsonField(created, "publicId");

        mockMvc.perform(patch("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + otherAccountPublicId + "\"}"))
                .andExpect(status().is(422))
                .andExpect(jsonPath("$.message").value("ROUTE_CONNECTION_ACCOUNT_MISMATCH"));
        TradeTask reloaded = taskByPublicId(taskPublicId);
        assertThat(reloaded.getAccountId()).as("校验失败不得换账户").isEqualTo(account.getId());
    }

    @Test
    void patch_enabledTask_rejectsRealChannelOrConnectionChanges() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("DRE1");
        String strategyId = seedStrategy(ctx.userId(), instrumentId);
        String accountPublicId = createAccount(ctx.token(), "开启中路由账户", "10000");
        Account account = accountByPublicId(accountPublicId);
        Connection first = seedDeepcoinConnection(
                ctx.userId(), account.getId(), "DEEPCOIN", "MAINNET", "ACTIVE");
        // 第二连接不绑定账户：只用于验证「开启中换连接」被拒（先于路由校验）
        Connection second = seedDeepcoinConnection(
                ctx.userId(), null, "DEEPCOIN", "MAINNET", "ACTIVE");

        MvcResult created = mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBodyWithExecution(
                                accountPublicId, strategyId, instrumentId, "1d", "500",
                                "REAL", first.getPublicId().toString())))
                .andExpect(status().isCreated())
                .andReturn();
        String taskPublicId = jsonField(created, "publicId");
        TradeTask task = taskByPublicId(taskPublicId);
        task.setEnabled(true);
        tradeTaskRepository.saveAndFlush(task);

        mockMvc.perform(patch("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"executionChannel\":\"SHADOW\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh")
                        .value(org.hamcrest.Matchers.containsString("先关闭")));

        mockMvc.perform(patch("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"executionConnectionPublicId\":\"" + second.getPublicId() + "\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh")
                        .value(org.hamcrest.Matchers.containsString("先关闭")));

        // 同值提交不算变更
        mockMvc.perform(patch("/api/v1/trade-tasks/" + taskPublicId)
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"executionChannel\":\"REAL\",\"executionConnectionPublicId\":\""
                                + first.getPublicId() + "\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.executionChannel").value("REAL"))
                .andExpect(jsonPath("$.executionConnection.publicId")
                        .value(first.getPublicId().toString()));

        TradeTask reloaded = taskByPublicId(taskPublicId);
        assertThat(reloaded.getExecutionChannel()).isEqualTo("REAL");
        assertThat(reloaded.getExecutionConnectionId()).isEqualTo(first.getId());
    }

    // ------------------------------------------------------------------
    // helpers

    private record UserContext(String email, String token, Long userId) {
    }

    private UserContext newUser() throws Exception {
        String email = "trade-" + System.nanoTime() + "@tradepulse.local";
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
        String instrumentId = "BINANCE:SPOT:" + prefix + UUID.randomUUID().toString().substring(0, 6).toUpperCase();
        Instant now = Instant.now();
        instrumentRepository.save(new Instrument(
                instrumentId, AssetClass.CRYPTO, "BINANCE", prefix + "USDT",
                "交易测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private String seedStrategy(Long userId, String instrumentId) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "trade-it-" + UUID.randomUUID(), "CRYPTO",
                instrumentId, "1d", "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(Map.of("mode", "OFF"));
        return strategyRepository.save(strategy).getPublicId().toString();
    }

    private void seedCandle(String instrumentId, String interval, long close) {
        BigDecimal closePrice = BigDecimal.valueOf(close);
        Instant barTime = Instant.now().minusSeconds(3600).truncatedTo(ChronoUnit.MINUTES);
        candleRepository.save(new Candle(
                instrumentId, "BINANCE", interval, barTime,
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

    private String createLiveAccount(String token, String name) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/accounts")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"category\":\"CRYPTO\",\"mode\":\"LIVE\",\"venue\":\"BINANCE\",\"name\":\""
                                + name + "\",\"cash\":\"1000\",\"authorization\":{\"apiKey\":\"k-"
                                + System.nanoTime() + "\",\"apiSecret\":\"s-" + System.nanoTime() + "\"}}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.authStatus").value("PENDING"))
                .andReturn();
        return jsonField(result, "publicId");
    }

    private static String createBody(
            String accountPublicId, String strategyPublicId, String instrumentId,
            String interval, String amount) {
        return "{\"accountPublicId\":\"" + accountPublicId + "\",\"strategyPublicId\":\"" + strategyPublicId
                + "\",\"instrumentId\":\"" + instrumentId + "\",\"interval\":\"" + interval
                + "\",\"amount\":\"" + amount + "\"}";
    }

    private static String createBodyWithExecution(
            String accountPublicId,
            String strategyPublicId,
            String instrumentId,
            String interval,
            String amount,
            String executionChannel,
            String executionConnectionPublicId) {
        StringBuilder body = new StringBuilder(createBody(
                accountPublicId, strategyPublicId, instrumentId, interval, amount));
        if (executionChannel != null) {
            body.insert(body.length() - 1, ",\"executionChannel\":\"" + executionChannel + "\"");
        }
        if (executionConnectionPublicId != null) {
            body.insert(body.length() - 1,
                    ",\"executionConnectionPublicId\":\"" + executionConnectionPublicId + "\"");
        }
        return body.toString();
    }

    private Connection seedDeepcoinConnection(
            Long userId, Long accountId, String venue, String network, String status) {
        Connection connection = new Connection(
                UUID.randomUUID(),
                userId,
                venue,
                network,
                "dc-conn-" + System.nanoTime(),
                "SPOT_READ,SPOT_TRADE",
                status,
                null,
                null,
                Instant.now());
        connection.setAccountId(accountId);
        return connectionRepository.saveAndFlush(connection);
    }

    private void assertCreateRouteRejected(
            String token,
            String accountPublicId,
            String strategyId,
            String instrumentId,
            String executionChannel,
            String connectionPublicId,
            String expectedCode) throws Exception {
        mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBodyWithExecution(
                                accountPublicId, strategyId, instrumentId, "1d", "500",
                                executionChannel, connectionPublicId)))
                .andExpect(status().is(422))
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value(expectedCode));
    }

    private String createTask(
            String token, String accountPublicId, String strategyPublicId,
            String instrumentId, String interval, String amount) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(createBody(accountPublicId, strategyPublicId, instrumentId, interval, amount)))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private void enableTask(String token, String taskPublicId) throws Exception {
        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isOk());
    }

    private TradeTask taskByPublicId(String publicId) {
        return tradeTaskRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow();
    }

    private Account accountByPublicId(String publicId) {
        return accountRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow();
    }

    private static BigDecimal decimal(JsonNode node) {
        return new BigDecimal(node.asString());
    }

    private String jsonField(MvcResult result, String field) throws Exception {
        JsonNode value = jsonNodeBody(result).get(field);
        if (value == null || value.isNull()) {
            throw new IllegalStateException("Field not found: " + field
                    + " in " + result.getResponse().getContentAsString());
        }
        return value.asString();
    }

    private JsonNode jsonNodeBody(MvcResult result) throws Exception {
        return jsonMapper.readTree(result.getResponse().getContentAsString());
    }

    private String responseBody(MvcResult result) throws Exception {
        return result.getResponse().getContentAsString();
    }

    private static org.hamcrest.Matcher<Object> jsonNull() {
        return org.hamcrest.Matchers.nullValue();
    }
}
