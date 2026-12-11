package com.tradepulse.position.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.containsString;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.alert.domain.AlertEvent;
import com.tradepulse.alert.repo.AlertEventRepository;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.service.PositionPlanReconciler;
import com.tradepulse.position.service.PositionRiskMonitor;

/** 计划生命周期（V39）：审批人与 TTL 过期、执行 409、订单被拒回退、过期扫描；持仓监控止损告警。 */
@SpringBootTest
@AutoConfigureMockMvc
class PositionPlanLifecycleApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private PositionPlanRepository planRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private AlertEventRepository alertEventRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private PositionPlanReconciler reconciler;

    @Autowired
    private PositionRiskMonitor monitor;

    private Long seedUserId() {
        return userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow().getId();
    }

    private Account newAccount(Long userId) {
        return accountRepository.save(new Account(
                UUID.randomUUID(), userId, "PAPER", "CRYPTO", "USDT",
                new BigDecimal("10000"), "lifecycle-it-" + UUID.randomUUID(), Instant.now()));
    }

    private String loginAccessToken() throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/auth/login")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + SEED_EMAIL + "\",\"password\":\"" + SEED_PASSWORD + "\"}"))
                .andExpect(status().isOk())
                .andReturn();
        return jsonField(result, "accessToken");
    }

    private Account createAccount(String token) throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/paper/accounts")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"assetClass\":\"CRYPTO\",\"cash\":\"10000\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return accountRepository.findByPublicId(UUID.fromString(jsonField(result, "publicId")))
                .orElseThrow();
    }

    /** 保存一份 DRAFT 计划（止损价 90 / 止盈 130 / LONG），返回 publicId。 */
    private String savePlan(String token, Account account) throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/position-plans")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"plan\":{\"accountPublicId\":\"" + account.getPublicId()
                                        + "\",\"instrumentId\":\"ETH-USDT\",\"equity\":\"10000\",\"leverage\":2,"
                                        + "\"side\":\"LONG\",\"stopMode\":\"PRICE\",\"entry\":\"100\",\"stop\":\"90\","
                                        + "\"target\":\"130\",\"period\":\"INTRADAY\",\"riskLevel\":\"MEDIUM\"},"
                                        + "\"note\":\"生命周期测试\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("DRAFT"))
                .andReturn();
        return jsonField(result, "publicId");
    }

    private PositionPlan reload(UUID planPublicId, Long userId) {
        return planRepository.findByPublicIdAndUserId(planPublicId, userId).orElseThrow();
    }

    /** B19：区域止损计划落库 zone_public_id / stop_source=ZONE；手动止损记 MANUAL。 */
    @Test
    void savePlanRecordsZoneReferenceAndStopSource() throws Exception {
        String token = loginAccessToken();
        Account account = createAccount(token);
        UUID zonePublicId = UUID.randomUUID();

        MvcResult result = mockMvc.perform(
                        post("/api/v1/position-plans")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"plan\":{\"accountPublicId\":\"" + account.getPublicId()
                                        + "\",\"instrumentId\":\"ETH-USDT\",\"equity\":\"10000\",\"leverage\":2,"
                                        + "\"side\":\"LONG\",\"stopMode\":\"ZONE\",\"entry\":\"100\","
                                        + "\"zonePublicId\":\"" + zonePublicId + "\","
                                        + "\"zoneTop\":\"98\",\"zoneBottom\":\"95\",\"atr\":\"2\","
                                        + "\"target\":\"113.75\",\"period\":\"INTRADAY\",\"riskLevel\":\"MEDIUM\"},"
                                        + "\"note\":\"区域止损计划\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.stopMode").value("ZONE"))
                .andExpect(jsonPath("$.zonePublicId").value(zonePublicId.toString()))
                .andExpect(jsonPath("$.stopSource").value("ZONE"))
                .andReturn();

        UUID planPublicId = UUID.fromString(jsonField(result, "publicId"));
        PositionPlan zonePlan = reload(planPublicId, account.getUserId());
        assertThat(zonePlan.getZonePublicId()).isEqualTo(zonePublicId);
        assertThat(zonePlan.getStopSource()).isEqualTo("ZONE");
        assertThat(zonePlan.getInput()).contains("\"zoneTop\": \"98.0\"");
        assertThat(zonePlan.getInput()).contains("\"zoneBottom\": \"95.0\"");
        assertThat(zonePlan.getInput()).contains("\"stopSource\": \"ZONE\"");

        String manualPlanPublicId = savePlan(token, account);
        PositionPlan manualPlan = reload(UUID.fromString(manualPlanPublicId), account.getUserId());
        assertThat(manualPlan.getZonePublicId()).isNull();
        assertThat(manualPlan.getStopSource()).isEqualTo("MANUAL");
    }

    /** 计算接口返回结构化调整建议（需求 §16.5）：LIQ_BUFFER 拦截 → 调杠杆建议 kind/check/value。 */
    @Test
    void calculateReturnsStructuredAdjustments() throws Exception {
        String token = loginAccessToken();

        // 杠杆 10 + 6% 止损幅度：LIQ_BUFFER 拦截 → LEVERAGE 建议降到 9（维持保证金率 0.005 时 10 过不了）
        mockMvc.perform(
                        post("/api/v1/position-plans/calculate")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"instrumentId\":\"ETH-USDT\",\"equity\":\"10000\",\"leverage\":10,"
                                        + "\"side\":\"LONG\",\"stopMode\":\"PRICE\",\"entry\":\"100\",\"stop\":\"94\","
                                        + "\"period\":\"INTRADAY\",\"riskLevel\":\"MEDIUM\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.verdict.allowed").value(false))
                .andExpect(jsonPath("$.verdict.adjustments[0].kind").value("LEVERAGE"))
                .andExpect(jsonPath("$.verdict.adjustments[0].check").value("LIQ_BUFFER"))
                .andExpect(jsonPath("$.verdict.adjustments[0].value").value("9"))
                // LIQ_BUFFER 已拿到结构化建议：不再给文字建议（二选一约定），其余检查全部通过
                .andExpect(jsonPath("$.verdict.suggestions").isEmpty());
    }

    @Test
    void approveReturnsApproverAndExpiry() throws Exception {
        String token = loginAccessToken();
        Account account = createAccount(token);
        String planPublicId = savePlan(token, account);

        mockMvc.perform(
                        post("/api/v1/position-plans/{publicId}/approve", planPublicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("APPROVED"))
                .andExpect(jsonPath("$.approvedBy").value(account.getUserId().intValue()))
                .andExpect(jsonPath("$.approvedAt").isNotEmpty())
                .andExpect(jsonPath("$.expiresAt").isNotEmpty());

        PositionPlan plan = reload(UUID.fromString(planPublicId), account.getUserId());
        assertThat(plan.getApprovedBy()).isEqualTo(account.getUserId());
        assertThat(plan.getApprovedAt()).isNotNull();
        // TTL 默认 24 小时
        assertThat(plan.getExpiresAt()).isAfter(Instant.now().plusSeconds(23 * 3600));
        assertThat(plan.getExpiresAt()).isBefore(Instant.now().plusSeconds(25 * 3600));
    }

    @Test
    void executeExpiredPlanReturnsConflictAndMarksExpired() throws Exception {
        String token = loginAccessToken();
        Account account = createAccount(token);
        String planPublicId = savePlan(token, account);

        mockMvc.perform(
                        post("/api/v1/position-plans/{publicId}/approve", planPublicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk());

        // 把 expires_at 改到过去（审批 TTL 已过）
        PositionPlan plan = reload(UUID.fromString(planPublicId), account.getUserId());
        plan.setApprovedAt(Instant.now().minusSeconds(25 * 3600));
        plan.setExpiresAt(Instant.now().minusSeconds(60));
        planRepository.save(plan);

        mockMvc.perform(
                        post("/api/v1/position-plans/{publicId}/execute", planPublicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"orderToken\":\"expired-plan-token\"}"))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("CONFLICT"))
                .andExpect(jsonPath("$.message", containsString("计划已过期")));

        assertThat(reload(UUID.fromString(planPublicId), account.getUserId()).getStatus())
                .isEqualTo(PositionPlan.Status.EXPIRED.name());
    }

    @Test
    void expireScanMovesExpiredApprovedPlanToExpired() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        PositionPlan plan = PositionPlan.draft(
                userId, account.getId(), "ETH-USDT", "PRICE",
                "{\"instrumentId\":\"ETH-USDT\",\"side\":\"LONG\",\"period\":\"INTRADAY\"}",
                "{\"qty\":\"1\"}", "{\"allowed\":true}");
        plan.moveTo(PositionPlan.Status.APPROVED);
        plan.setApprovedBy(userId);
        plan.setApprovedAt(Instant.now().minusSeconds(25 * 3600));
        plan.setExpiresAt(Instant.now().minusSeconds(60));
        plan = planRepository.save(plan);

        reconciler.expirePlans();

        assertThat(planRepository.findById(plan.getId()).orElseThrow().getStatus())
                .isEqualTo(PositionPlan.Status.EXPIRED.name());
    }

    @Test
    void orderReconcileRevertsExecutedPlanWhoseOrderWasRejected() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        PositionPlan plan = PositionPlan.draft(
                userId, account.getId(), "ETH-USDT", "PRICE",
                "{\"instrumentId\":\"ETH-USDT\",\"side\":\"LONG\",\"period\":\"INTRADAY\"}",
                "{\"qty\":\"1\"}", "{\"allowed\":true}");
        plan.moveTo(PositionPlan.Status.EXECUTED);
        plan.setApprovedBy(userId);
        plan.setApprovedAt(Instant.now().minusSeconds(60));
        plan.setExpiresAt(Instant.now().plusSeconds(3600));
        Order order = new Order(
                UUID.randomUUID(), account.getId(), "ETH-USDT", "BUY", new BigDecimal("1"), new BigDecimal("100"),
                "REJECTED", "PAPER", "plan-reconcile-" + UUID.randomUUID(),
                Instant.now().minusSeconds(300), Instant.now().minusSeconds(120));
        order.setRejectReason("预检余额不足");
        order = orderRepository.save(order);
        plan.setOrderPublicId(order.getPublicId());
        plan = planRepository.save(plan);

        reconciler.reconcileOrders();

        PositionPlan reverted = planRepository.findById(plan.getId()).orElseThrow();
        assertThat(reverted.getStatus()).isEqualTo(PositionPlan.Status.APPROVED.name());
        assertThat(reverted.getExecutionNote())
                .contains("订单被拒：预检余额不足")
                .contains("已回退为待执行，需重新预检");
        // 回退幂等：离开 EXECUTED 后下一轮不再命中
        reconciler.reconcileOrders();
        assertThat(planRepository.findById(plan.getId()).orElseThrow().getStatus())
                .isEqualTo(PositionPlan.Status.APPROVED.name());
    }

    /** 监控集成：多头持仓的计划止损价 110 高于 K 线收盘 90 → 跑一次监控后落 SL_TP_TRIGGERED 事件。 */
    @Test
    void monitorPublishesStopLossAlertWhenCandleClosesBelowPlanStop() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        String instrumentId = "TEST:MON:" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.now();
        positionRepository.save(new Position(
                account.getId(), instrumentId, new BigDecimal("1"), new BigDecimal("100"), null));

        PositionPlan plan = PositionPlan.draft(
                account.getUserId(), account.getId(), instrumentId, "PRICE",
                "{\"instrumentId\":\"" + instrumentId + "\",\"leverage\":2,\"side\":\"LONG\","
                        + "\"stopMode\":\"PRICE\",\"entry\":\"100\",\"stop\":\"110\",\"target\":null,"
                        + "\"period\":\"INTRADAY\",\"riskLevel\":null}",
                "{\"qty\":\"1\"}", "{\"allowed\":true}");
        plan.moveTo(PositionPlan.Status.EXECUTED);
        plan.setApprovedBy(account.getUserId());
        plan.setApprovedAt(now);
        plan.setExpiresAt(now.plusSeconds(3600));
        planRepository.save(plan);

        // 标记价来源：1d → 1h 最新收盘；插入 1h 收盘 90 < 止损 110 → 触发止损告警
        candleRepository.save(new Candle(
                instrumentId, "TEST", "1h", now.minusSeconds(3600),
                new BigDecimal("95"), new BigDecimal("96"), new BigDecimal("89"), new BigDecimal("90"),
                new BigDecimal("100"), "TEST", now, now));

        monitor.monitor();

        List<AlertEvent> events = alertEventRepository.findAll().stream()
                .filter(event -> "SL_TP_TRIGGERED".equals(event.getEventType()))
                .filter(event -> event.getEventKey().startsWith("sl-tp:" + account.getId() + ":"))
                .toList();
        assertThat(events).isNotEmpty();
        AlertEvent event = events.get(0);
        assertThat(event.getLevel()).isEqualTo("WARN");
        assertThat(event.getTitle()).contains("止损").contains(instrumentId);
        assertThat(event.getPayload()).contains("\"instrumentId\":\"" + instrumentId + "\"").contains("\"interval\":\"1h\"");
    }

    private static String jsonField(MvcResult result, String field) throws Exception {
        String json = result.getResponse().getContentAsString();
        String needle = "\"" + field + "\":\"";
        int start = json.indexOf(needle);
        if (start < 0) {
            throw new IllegalStateException("Field not found: " + field + " in " + json);
        }
        start += needle.length();
        int end = json.indexOf('"', start);
        return json.substring(start, end);
    }
}
