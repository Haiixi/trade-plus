package com.tradepulse.trade;

import static org.assertj.core.api.Assertions.assertThat;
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

import org.junit.jupiter.api.Test;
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
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.service.PositionPlanReconciler;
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
 * 第 7 轮缺陷修复回归（F-07 / F-08）：交易关闭或暂停后旧信号计划不再开仓（409 + 389 无新单）、
 * 撤单后计划终态 REJECTED / 重执 409、冻结期间诊断与恢复路径。
 *
 * <p>真实 Spring MockMvc + Testcontainers；轮询器使用真实 {@link SignalPlanPoller#pollOnce()}
 * 生成信号计划，交易通过 API 创建 / 开启 / 关闭 / 冻结 / 解冻 / 恢复。
 */
@SpringBootTest
@AutoConfigureMockMvc
class TradePlanOpeningGuardApiTest {

    private static final String CURSOR_NAME = "signals_plan.last_id";
    private static final long SIGNAL_BAR_OPEN_OFFSET_SECONDS = 340;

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

    @Autowired
    private PositionPlanReconciler reconciler;

    // ------------------------------------------------------------------
    // F-07：交易关闭 / 暂停 / 信号时效守卫

    /** F-07(a)(b)：MANUAL 计划审批后默认关闭 → execute 409；重新开启后 execute 仍 409（信号早于生效时间）。 */
    @Test
    void f07_manualPlanAfterDisableAndReenableIsRejected() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R7A");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "F07关闭账户", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "MANUAL");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        assertThat(plan.getStatus()).isEqualTo("DRAFT");
        approve(ctx.token(), plan.getPublicId().toString());

        // 默认关闭
        disableTaskDefault(ctx.token(), taskPublicId);

        String token = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());
        MvcResult result = execute(ctx.token(), plan.getPublicId().toString(), token);
        assertThat(result.getResponse().getStatus()).isEqualTo(409);
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        assertThat(body.get("code").asString()).isEqualTo("CONFLICT");
        assertThat(body.get("message").asString())
                .isEqualTo("交易已关闭，未执行计划：关闭前的信号计划不再开仓");
        PositionPlan blocked = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(blocked.getStatus()).isEqualTo("APPROVED");
        assertThat(blocked.getExecutionNote())
                .isEqualTo("交易已关闭，未执行计划：关闭前的信号计划不再开仓");
        assertThat(ordersOfTask(task.getId())).isEmpty();

        // 重新开启：新 ENABLED 时间晚于旧信号 bar 收盘时间 → 仍拒绝
        enableTask(ctx.token(), taskPublicId);
        String reopenedToken = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());
        MvcResult reopened = execute(ctx.token(), plan.getPublicId().toString(), reopenedToken);
        assertThat(reopened.getResponse().getStatus()).isEqualTo(409);
        JsonNode reopenedBody = jsonMapper.readTree(reopened.getResponse().getContentAsString());
        assertThat(reopenedBody.get("code").asString()).isEqualTo("CONFLICT");
        assertThat(reopenedBody.get("message").asString())
                .contains("信号早于交易本次生效时间")
                .contains("未执行计划：请等待新的信号计划");
        PositionPlan afterReenable = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(afterReenable.getStatus()).isEqualTo("APPROVED");
        assertThat(afterReenable.getExecutionNote())
                .contains("信号早于交易本次生效时间");
        assertThat(ordersOfTask(task.getId())).isEmpty();
    }

    /** F-07(c)：AUTO 冻结期生成 DRAFT 计划 → 解冻但仍暂停 → 批准后 execute 409（提示先解冻并恢复）。 */
    @Test
    void f07_pausedTradeBlocksExecuteAfterUnfreeze() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R7C");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "F07冻结执行账户", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "AUTO");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));
        freezeAccount(ctx.token(), accountPublicId);

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        assertThat(plan.getStatus()).isEqualTo("DRAFT");
        assertThat(plan.getExecutionNote()).isEqualTo("账户已冻结，未自动执行");
        assertThat(ordersOfTask(task.getId())).isEmpty();

        unfreezeAccount(ctx.token(), accountPublicId);
        assertThat(taskByPublicId(taskPublicId).getSuspendedReason()).isEqualTo("ACCOUNT_FROZEN");

        approve(ctx.token(), plan.getPublicId().toString());
        String token = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());
        MvcResult result = execute(ctx.token(), plan.getPublicId().toString(), token);
        assertThat(result.getResponse().getStatus()).isEqualTo(409);
        String expected = "交易已暂停（原因 ACCOUNT_FROZEN），未执行计划：请先解冻账户并恢复交易，恢复前的信号计划不再开仓";
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        assertThat(body.get("code").asString()).isEqualTo("CONFLICT");
        assertThat(body.get("message").asString()).isEqualTo(expected);
        PositionPlan blocked = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(blocked.getStatus()).isEqualTo("APPROVED");
        assertThat(blocked.getExecutionNote()).isEqualTo(expected);
        assertThat(ordersOfTask(task.getId())).isEmpty();
    }

    /** F-07(d)：冻结后未恢复，直接 auto-execute DRAFT 计划 → 409，不建单。 */
    @Test
    void f07_pausedTradeBlocksAutoExecute() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R7D");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "F07冻结自动账户", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "AUTO");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));
        freezeAccount(ctx.token(), accountPublicId);

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        assertThat(plan.getStatus()).isEqualTo("DRAFT");

        unfreezeAccount(ctx.token(), accountPublicId);
        MvcResult result = mockMvc.perform(
                        post("/api/v1/position-plans/{publicId}/auto-execute", plan.getPublicId().toString())
                                .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andReturn();
        assertThat(result.getResponse().getStatus()).isEqualTo(409);
        String expected = "交易已暂停（原因 ACCOUNT_FROZEN），未执行计划：请先解冻账户并恢复交易，恢复前的信号计划不再开仓";
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        assertThat(body.get("code").asString()).isEqualTo("CONFLICT");
        assertThat(body.get("message").asString()).isEqualTo(expected);
        PositionPlan blocked = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(blocked.getStatus()).isNotEqualTo("EXECUTED");
        assertThat(blocked.getExecutionNote()).isEqualTo(expected);
        assertThat(ordersOfTask(task.getId())).isEmpty();
    }

    /** F-07(e)：解冻后显式恢复，冻结期旧计划批准后 execute → 409（信号早于恢复生效时间）。 */
    @Test
    void f07_resumedTradeBlocksOldPlan() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R7E");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "F07恢复旧计划账户", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "AUTO");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));
        freezeAccount(ctx.token(), accountPublicId);

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        unfreezeAccount(ctx.token(), accountPublicId);
        enableTask(ctx.token(), taskPublicId);
        assertThat(taskByPublicId(taskPublicId).getSuspendedReason()).isNull();

        approve(ctx.token(), plan.getPublicId().toString());
        String token = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());
        MvcResult result = execute(ctx.token(), plan.getPublicId().toString(), token);
        assertThat(result.getResponse().getStatus()).isEqualTo(409);
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        assertThat(body.get("code").asString()).isEqualTo("CONFLICT");
        assertThat(body.get("message").asString()).contains("信号早于交易本次生效时间");
        PositionPlan blocked = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(blocked.getStatus()).isEqualTo("APPROVED");
        assertThat(blocked.getExecutionNote()).contains("信号早于交易本次生效时间");
        assertThat(ordersOfTask(task.getId())).isEmpty();
    }

    /** F-07(f) 正向对照：恢复后新收盘的信号，MANUAL 审批执行成功。 */
    @Test
    void f07_freshManualSignalAfterResumeExecutes() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R7FM");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "F07人工正向账户", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "MANUAL");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        freezeAccount(ctx.token(), accountPublicId);
        unfreezeAccount(ctx.token(), accountPublicId);
        enableTask(ctx.token(), taskPublicId);
        // 模拟恢复发生在一段时间之前，新信号 bar 收盘晚于生效时间
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(180));

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        assertThat(plan.getStatus()).isEqualTo("DRAFT");
        approve(ctx.token(), plan.getPublicId().toString());
        String token = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());
        MvcResult result = execute(ctx.token(), plan.getPublicId().toString(), token);
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        PositionPlan executed = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(executed.getStatus()).isEqualTo("EXECUTED");
        assertThat(executed.getOrderPublicId()).isNotNull();
        List<Order> orders = ordersOfTask(task.getId());
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getStatus()).isEqualTo("NEW");
        assertThat(orders.get(0).getTradeTaskId()).isEqualTo(task.getId());
    }

    /** F-07(f) 正向对照：恢复后新收盘的信号，AUTO 自动执行成功。 */
    @Test
    void f07_freshAutoSignalAfterResumeExecutes() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R7FA");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "F07自动正向账户", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "AUTO");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        freezeAccount(ctx.token(), accountPublicId);
        unfreezeAccount(ctx.token(), accountPublicId);
        enableTask(ctx.token(), taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(180));

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        assertThat(plan.getStatus()).isEqualTo("EXECUTED");
        assertThat(plan.getAutoAttemptedAt()).isNotNull();
        List<Order> orders = ordersOfTask(task.getId());
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getStatus()).isEqualTo("NEW");
        assertThat(orders.get(0).isAutoExecuted()).isTrue();
        assertThat(shadowOrderRepository.findByTradeTaskId(task.getId())).isEmpty();
    }

    /** F-07(g)：无交易归因的手动计划不受守卫影响，仍可执行。 */
    @Test
    void f07_manualPlanWithoutTradeTaskStillExecutes() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R7G");
        String accountPublicId = createAccount(ctx.token(), "F07手动计划账户", "10000");

        String planPublicId = saveManualPlan(
                ctx.token(), accountPublicId, instrumentId, "LONG", "100", "90", "130", "10000");
        approve(ctx.token(), planPublicId);
        PositionPlan plan = planRepository.findByPublicIdAndUserId(
                UUID.fromString(planPublicId), ctx.userId()).orElseThrow();
        String token = precheckToken(ctx.token(), accountPublicId, instrumentId, plan);
        MvcResult result = execute(ctx.token(), planPublicId, token);
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        PositionPlan executed = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(executed.getStatus()).isEqualTo("EXECUTED");
        assertThat(executed.getOrderPublicId()).isNotNull();
        Order order = orderRepository.findByPublicId(executed.getOrderPublicId()).orElseThrow();
        assertThat(order.getStatus()).isEqualTo("NEW");
        assertThat(order.getTradeTaskId()).isNull();
    }

    /** F-07(h)：交易关闭后已有反向持仓时，只平仓分支仍放行。 */
    @Test
    void f07_closeOnlyStillExecutesWhileTradeDisabled() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R7H");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "F07只平账户", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(340), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "MANUAL");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        disableTaskDefault(ctx.token(), taskPublicId);
        assertThat(taskByPublicId(taskPublicId).isEnabled()).isFalse();

        Account account = accountByPublicId(accountPublicId);
        Position longRow = new Position(
                account.getId(), instrumentId, new BigDecimal("1"), new BigDecimal("100"), null);
        longRow.setDirection("LONG");
        longRow.setLeverage(2);
        longRow.setMargin(new BigDecimal("50"));
        // V66 D3：只平仓分支按交易归属选本交易份额，伪造持仓归到当前交易
        longRow.setTradeTaskId(task.getId());
        positionRepository.save(longRow);

        String planPublicId = saveManualPlan(
                ctx.token(), accountPublicId, instrumentId, "SHORT", "100", "107", "79", "1000");
        PositionPlan plan = planRepository.findByPublicIdAndUserId(
                UUID.fromString(planPublicId), ctx.userId()).orElseThrow();
        plan.setTradeTaskId(task.getId());
        planRepository.save(plan);

        approve(ctx.token(), planPublicId);
        PositionPlan approved = planRepository.findById(plan.getId()).orElseThrow();
        String token = precheckToken(ctx.token(), accountPublicId, instrumentId, approved);
        MvcResult result = execute(ctx.token(), planPublicId, token);
        assertThat(result.getResponse().getStatus()).isEqualTo(200);
        PositionPlan executed = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(executed.getStatus()).isEqualTo("EXECUTED");
        assertThat(executed.getExecutionNote()).contains("反向信号：仅平仓 1");
        List<Order> orders = ordersOfTask(task.getId());
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getSide()).isEqualTo("SELL");
        assertThat(orders.get(0).getPositionEffect()).isEqualTo("CLOSE");
        assertThat(orders.get(0).getStatus()).isEqualTo("NEW");
    }

    /** F-07(i)：运行中签发预检令牌 → 关闭交易 → 用原令牌执行 → 409 且零新单。 */
    @Test
    void f07_tokenIssuedBeforeDisableIsRejected() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R7I");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "F07先令牌账户", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "MANUAL");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        approve(ctx.token(), plan.getPublicId().toString());
        // 运行中签发令牌
        String token = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());

        disableTaskDefault(ctx.token(), taskPublicId);
        MvcResult result = execute(ctx.token(), plan.getPublicId().toString(), token);
        assertThat(result.getResponse().getStatus()).isEqualTo(409);
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        assertThat(body.get("code").asString()).isEqualTo("CONFLICT");
        assertThat(body.get("message").asString())
                .isEqualTo("交易已关闭，未执行计划：关闭前的信号计划不再开仓");
        PositionPlan blocked = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(blocked.getStatus()).isEqualTo("APPROVED");
        assertThat(blocked.getExecutionNote())
                .isEqualTo("交易已关闭，未执行计划：关闭前的信号计划不再开仓");
        assertThat(ordersOfTask(task.getId())).isEmpty();
    }

    // ------------------------------------------------------------------
    // F-08：已撤单订单与计划终态一致

    /** F-08：订单 CANCELLED → 对账终止计划为 REJECTED（新文案）→ 重复对账不变 → 执行 409 零新单。 */
    @Test
    void f08_cancelledOrderReconcileTerminatesPlanAndRepeatIsIdempotent() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R8C");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "F08撤单账户", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "AUTO");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(180));

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        assertThat(plan.getStatus()).isEqualTo("EXECUTED");
        assertThat(plan.getOrderPublicId()).isNotNull();

        mockMvc.perform(post("/api/v1/paper/orders/{publicId}/cancel", plan.getOrderPublicId().toString())
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("CANCELLED"));

        reconciler.reconcileOrders();

        String expectedNote = "订单已撤销：订单已取消；计划不再执行，不会补单";
        PositionPlan terminated = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(terminated.getStatus()).isEqualTo("REJECTED");
        assertThat(terminated.getExecutionNote()).isEqualTo(expectedNote);

        // 重复对账幂等
        reconciler.reconcileOrders();
        PositionPlan still = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(still.getStatus()).isEqualTo("REJECTED");
        assertThat(still.getExecutionNote()).isEqualTo(expectedNote);

        // 终态计划执行 409，零新单
        MvcResult result = mockMvc.perform(
                        post("/api/v1/position-plans/{publicId}/execute", plan.getPublicId().toString())
                                .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token()))
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"orderToken\":\"any-token\"}"))
                .andReturn();
        assertThat(result.getResponse().getStatus()).isEqualTo(409);
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        assertThat(body.get("code").asString()).isEqualTo("CONFLICT");
        List<Order> orders = ordersOfTask(task.getId());
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getStatus()).isEqualTo("CANCELLED");
    }

    /** F-08：APPROVED 计划指向既有 CANCELLED 订单时重执 → 409，计划终态 REJECTED，不重复下单。 */
    @Test
    void f08_reExecutingApprovedPlanWithCancelledOrderReturnsConflict() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R8R");
        String strategyId = seedStrategy(ctx.userId(), instrumentId, "5m");
        String accountPublicId = createAccount(ctx.token(), "F08重执账户", "10000");
        seedCandle(instrumentId, "5m", Instant.now().minusSeconds(3 * 86400), 100);

        String taskPublicId = createTask(
                ctx.token(), accountPublicId, strategyId, instrumentId, "5m", "1000", "MANUAL");
        enableTask(ctx.token(), taskPublicId);
        TradeTask task = taskByPublicId(taskPublicId);
        backdateEnabledLogs(task.getId(), Instant.now().minusSeconds(150));

        PositionPlan plan = pollNewSignalPlan(task, "BUY", "93", "121");
        approve(ctx.token(), plan.getPublicId().toString());
        String firstToken = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());
        assertThat(execute(ctx.token(), plan.getPublicId().toString(), firstToken)
                .getResponse().getStatus()).isEqualTo(200);
        PositionPlan executed = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(executed.getStatus()).isEqualTo("EXECUTED");
        UUID orderPublicId = executed.getOrderPublicId();
        assertThat(orderPublicId).isNotNull();

        mockMvc.perform(post("/api/v1/paper/orders/{publicId}/cancel", orderPublicId.toString())
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.token())))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("CANCELLED"));

        // 模拟旧版对账把已撤单计划回退为 APPROVED 的存量状态
        PositionPlan reverted = planRepository.findById(plan.getId()).orElseThrow();
        reverted.moveTo(PositionPlan.Status.APPROVED);
        planRepository.save(reverted);

        String retryToken = precheckToken(
                ctx.token(), accountPublicId, instrumentId, planRepository.findById(plan.getId()).orElseThrow());
        MvcResult result = execute(ctx.token(), plan.getPublicId().toString(), retryToken);
        assertThat(result.getResponse().getStatus()).isEqualTo(409);
        JsonNode body = jsonMapper.readTree(result.getResponse().getContentAsString());
        assertThat(body.get("code").asString()).isEqualTo("CONFLICT");
        assertThat(body.get("message").asString())
                .isEqualTo("原订单已撤销，未重复下单：请等待新的信号计划或重新计算");

        PositionPlan terminated = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(terminated.getStatus()).isEqualTo("REJECTED");
        assertThat(terminated.getExecutionNote())
                .isEqualTo("原订单已撤销，未重复下单；计划不再执行");
        List<Order> orders = ordersOfTask(task.getId());
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getStatus()).isEqualTo("CANCELLED");
    }

    /** F-08：存量 APPROVED 计划仍指向 CANCELLED 订单 → 对账清理为终态 REJECTED，重复对账不变。 */
    @Test
    void f08_legacyApprovedPlanPointingAtCancelledOrderIsSwept() throws Exception {
        UserContext ctx = newUser();
        String instrumentId = seedInstrument("R8L");
        String accountPublicId = createAccount(ctx.token(), "F08存量清理账户", "10000");

        String planPublicId = saveManualPlan(
                ctx.token(), accountPublicId, instrumentId, "LONG", "100", "90", "130", "10000");
        approve(ctx.token(), planPublicId);
        PositionPlan plan = planRepository.findByPublicIdAndUserId(
                UUID.fromString(planPublicId), ctx.userId()).orElseThrow();

        Account account = accountByPublicId(accountPublicId);
        Instant now = Instant.now();
        Order cancelled = new Order(
                UUID.randomUUID(), account.getId(), instrumentId, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "CANCELLED", "PAPER",
                "plan-legacy-" + UUID.randomUUID(), now.minusSeconds(120), now.minusSeconds(60));
        cancelled.setRejectReason("关闭交易撤销");
        orderRepository.save(cancelled);
        plan.setOrderPublicId(cancelled.getPublicId());
        planRepository.save(plan);

        reconciler.reconcileOrders();

        String expectedNote = "订单已撤销：关闭交易撤销；计划不再执行，不会补单";
        PositionPlan swept = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(swept.getStatus()).isEqualTo("REJECTED");
        assertThat(swept.getExecutionNote()).isEqualTo(expectedNote);

        reconciler.reconcileOrders();
        PositionPlan unchanged = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(unchanged.getStatus()).isEqualTo("REJECTED");
        assertThat(unchanged.getExecutionNote()).isEqualTo(expectedNote);
    }

    // ------------------------------------------------------------------
    // helpers

    private record UserContext(String email, String token, Long userId) {
    }

    private record PolledPlan(PositionPlan plan, Signal signal) {
    }

    private UserContext newUser() throws Exception {
        String email = "r7-guard-" + System.nanoTime() + "@tradepulse.local";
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
                "R7 守卫测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private String seedStrategy(Long userId, String instrumentId, String interval) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "r7-guard-" + UUID.randomUUID(), "CRYPTO",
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
                        .content("{\"reason\":\"r7冻结\",\"cancelOpenOrders\":true}"))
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
                Map.of("stop", stop, "target", target), "r7-guard-test", Instant.now()));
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

    private String saveManualPlan(
            String token, String accountPublicId, String instrumentId,
            String side, String entry, String stop, String target, String equity) throws Exception {
        String body = "{\"plan\":{\"accountPublicId\":\"" + accountPublicId
                + "\",\"instrumentId\":\"" + instrumentId
                + "\",\"equity\":\"" + equity
                + "\",\"leverage\":2,\"side\":\"" + side
                + "\",\"stopMode\":\"PRICE\",\"entry\":\"" + entry
                + "\",\"stop\":\"" + stop
                + "\",\"target\":\"" + target
                + "\",\"period\":\"INTRADAY\",\"riskLevel\":\"MEDIUM\"},\"note\":\"R7 测试计划\"}";
        MvcResult result = mockMvc.perform(post("/api/v1/position-plans")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("DRAFT"))
                .andReturn();
        return jsonField(result, "publicId");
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
