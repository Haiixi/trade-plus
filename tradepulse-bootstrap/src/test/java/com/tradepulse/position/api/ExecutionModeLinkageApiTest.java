package com.tradepulse.position.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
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
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.alert.repo.AlertEventRepository;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.ExecutionAudit;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.repo.ExecutionAuditRepository;
import com.tradepulse.position.repo.ExecutionModeRepository;
import com.tradepulse.position.repo.RiskStateRepository;
import com.tradepulse.position.service.ExecutionModeGuard;
import com.tradepulse.position.service.RiskStateService;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 执行模式联动（需求 §6.1 第 4 / 5 / 6 条）：
 * 熔断 → 全部执行模式强制 MANUAL + FORCE_MANUAL 审计；监听器写入独立于调用方事务；
 * 连续被风控拒绝 → 标的（或账户默认）降级 MANUAL + 告警；autoExecuted 标记只在自动执行单上。
 */
@SpringBootTest
@AutoConfigureMockMvc
class ExecutionModeLinkageApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    /** 计划参数与 PositionPlanLifecycleApiTest 相同（verdict allowed，预检可通过）。 */
    private static final String PLAN_BODY_TEMPLATE = "{\"plan\":{\"accountPublicId\":\"%s\","
            + "\"instrumentId\":\"%s\",\"equity\":\"10000\",\"leverage\":2,\"side\":\"LONG\","
            + "\"stopMode\":\"PRICE\",\"entry\":\"100\",\"stop\":\"90\",\"target\":\"130\","
            + "\"period\":\"INTRADAY\",\"riskLevel\":\"MEDIUM\"},\"note\":\"执行模式联动测试\"}";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private ExecutionModeRepository executionModeRepository;

    @Autowired
    private ExecutionAuditRepository executionAuditRepository;

    @Autowired
    private AlertEventRepository alertEventRepository;

    @Autowired
    private RiskStateRepository riskStateRepository;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private com.tradepulse.position.repo.PositionPlanRepository planRepository;

    @Autowired
    private RiskStateService riskStateService;

    @Autowired
    private PlatformTransactionManager transactionManager;

    private final JsonMapper jsonMapper = JsonMapper.builder().build();

    // —— 场景 1：熔断 TRIGGER → 全部执行模式强制 MANUAL + FORCE_MANUAL 审计；重复 TRIGGER 不新增 ——

    @Test
    void killSwitchForcesAllExecutionModesToManualAndAuditsOnce() throws Exception {
        String token = loginAccessToken();
        Account account = newAccount(seedUserId());
        ExecutionMode defaultRow = saveMode(account, null, null, ExecutionMode.Mode.AUTO);
        ExecutionMode instrumentRow = saveMode(account, null, "ETH-USDT", ExecutionMode.Mode.AUTO_LIMITED);

        mockMvc.perform(post("/api/v1/risk/kill-switch")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .param("accountPublicId", account.getPublicId().toString())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"action\":\"TRIGGER\",\"reason\":\"联动测试熔断\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.killed").value(true));

        assertThat(reloadMode(defaultRow.getId()).getMode()).isEqualTo("MANUAL");
        assertThat(reloadMode(instrumentRow.getId()).getMode()).isEqualTo("MANUAL");
        List<ExecutionAudit> audits = forceManualAudits(account.getId());
        assertThat(audits).hasSize(2);
        assertThat(audits).allSatisfy(audit -> {
            assertThat(audit.getAction()).isEqualTo(ExecutionModeGuard.ACTION_FORCE_MANUAL);
            assertThat(audit.getDetail()).contains("reason=联动测试熔断;");
        });

        // 已是熔断：再次 TRIGGER 不再降级、不再新增审计
        mockMvc.perform(post("/api/v1/risk/kill-switch")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .param("accountPublicId", account.getPublicId().toString())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"action\":\"TRIGGER\",\"reason\":\"重复触发\"}"))
                .andExpect(status().isOk());

        assertThat(forceManualAudits(account.getId())).hasSize(2);
    }

    // —— 场景 2：调用方事务回滚后，熔断联动降级仍然生效（监听器写独立事务） ——

    @Test
    void forcedManualSurvivesCallerTransactionRollback() {
        Long userId = seedUserId();
        Account account = newAccount(userId);
        ExecutionMode defaultRow = saveMode(account, null, null, ExecutionMode.Mode.AUTO);

        TransactionTemplate template = new TransactionTemplate(transactionManager);
        try {
            template.executeWithoutResult(status -> {
                riskStateService.trigger(account.getId(), "回滚测试熔断", false);
                throw new IllegalStateException("外层事务故意回滚");
            });
            throw new AssertionError("内层 RuntimeException 未抛出");
        } catch (IllegalStateException expected) {
            // 外层事务已回滚
        }

        assertThat(riskStateRepository.findById(account.getId()).orElseThrow().killed()).isTrue();
        assertThat(reloadMode(defaultRow.getId()).getMode()).isEqualTo("MANUAL");
        assertThat(forceManualAudits(account.getId())).hasSize(1);
    }

    // —— 场景 3：连续 3 次自动单被风控拒绝 → 降级 MANUAL + 告警；第 4 次返回 AUTO_NOT_ALLOWED ——

    @Test
    void threeConsecutiveAutoRejectionsDegradeToManualAndAlert() throws Exception {
        String token = loginAccessToken();
        Account account = newAccount(seedUserId());
        String instrumentId = ensureCryptoInstrument("AUTOIT");
        ExecutionMode defaultRow = saveMode(account, null, null, ExecutionMode.Mode.AUTO);
        // 冷静期拦截自动单（COOLDOWN 不触发熔断联动，拒绝只来自第 6 条的计数）
        cooldown(token, account, 30);

        String firstPlan = savePlan(token, account, instrumentId);
        String secondPlan = savePlan(token, account, instrumentId);
        String thirdPlan = savePlan(token, account, instrumentId);

        for (String planId : List.of(firstPlan, secondPlan, thirdPlan)) {
            autoExecuteExpectingRiskRejection(token, planId);
        }

        assertThat(reloadMode(defaultRow.getId()).getMode()).isEqualTo("MANUAL");
        List<ExecutionAudit> audits = forceManualAudits(account.getId());
        assertThat(audits).hasSize(1);
        // 降级的是账户默认行（无标的级行）：detail 记 instrument=-，instrumentId 在告警 payload 里
        assertThat(audits.get(0).getDetail()).contains("instrument=-");

        long downgradeAlerts = alertEventRepository.findAll().stream()
                .filter(event -> "RISK_LIMIT_BREACH".equals(event.getEventType()))
                .filter(event -> event.getTitle().contains("自动执行已降级为 MANUAL"))
                .filter(event -> event.getPayload().contains("\"accountId\":" + account.getId()))
                .filter(event -> event.getPayload().contains("\"instrumentId\":\"" + instrumentId + "\""))
                .count();
        assertThat(downgradeAlerts).isEqualTo(1);

        // 降级生效后：第 4 次自动执行返回 AUTO_NOT_ALLOWED
        String fourthPlan = savePlan(token, account, instrumentId);
        MvcResult result = mockMvc.perform(post("/api/v1/position-plans/{publicId}/auto-execute", fourthPlan)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.code").value("AUTO_NOT_ALLOWED"))
                .andReturn();
        assertThat(result.getResponse().getContentAsString()).contains("MANUAL");
    }

    // —— 场景 3 补充：被拒 2 次 → 成功 1 次（计数清零）→ 再被拒 2 次不降级 ——

    @Test
    void successBetweenRejectionsResetsCounterAndAvoidsDegrade() throws Exception {
        String token = loginAccessToken();
        Account account = newAccount(seedUserId());
        String instrumentId = ensureCryptoInstrument("AUTOSU");
        ExecutionMode defaultRow = saveMode(account, null, null, ExecutionMode.Mode.AUTO);
        cooldown(token, account, 30);

        autoExecuteExpectingRiskRejection(token, savePlan(token, account, instrumentId));
        autoExecuteExpectingRiskRejection(token, savePlan(token, account, instrumentId));

        // RESET 清掉冷静期，随后一次成功的自动执行清零计数
        mockMvc.perform(post("/api/v1/risk/kill-switch")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .param("accountPublicId", account.getPublicId().toString())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"action\":\"RESET\"}"))
                .andExpect(status().isOk());
        String successPlan = savePlan(token, account, instrumentId);
        mockMvc.perform(post("/api/v1/position-plans/{publicId}/auto-execute", successPlan)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("EXECUTED"));

        cooldown(token, account, 30);
        autoExecuteExpectingRiskRejection(token, savePlan(token, account, instrumentId));
        autoExecuteExpectingRiskRejection(token, savePlan(token, account, instrumentId));

        // 2 + 2（中间成功清零）< 阈值 3：不降级、无 FORCE_MANUAL 审计、无降级告警
        assertThat(reloadMode(defaultRow.getId()).getMode()).isEqualTo("AUTO");
        assertThat(forceManualAudits(account.getId())).isEmpty();
        assertThat(alertEventRepository.findAll().stream()
                .filter(event -> event.getTitle().contains("自动执行已降级为 MANUAL"))
                .filter(event -> event.getPayload().contains("\"accountId\":" + account.getId()))
                .count()).isZero();
    }

    // —— 场景 4：autoExecuted 标记只在自动执行单上（响应与落库一致） ——

    @Test
    void autoExecutedMarkerOnlyOnAutoExecutedOrders() throws Exception {
        String token = loginAccessToken();
        Account account = newAccount(seedUserId());
        String instrumentId = ensureCryptoInstrument("AUTOMK");
        saveMode(account, null, null, ExecutionMode.Mode.AUTO);

        // 自动执行：订单 autoExecuted = true
        String autoPlan = savePlan(token, account, instrumentId);
        MvcResult autoResult = mockMvc.perform(
                        post("/api/v1/position-plans/{publicId}/auto-execute", autoPlan)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("EXECUTED"))
                .andReturn();
        String autoOrderPublicId = jsonField(autoResult, "orderPublicId");
        assertThat(orderRepository.findByPublicId(UUID.fromString(autoOrderPublicId)).orElseThrow().isAutoExecuted())
                .isTrue();

        // 人工「预检 → execute」：autoExecuted = false（预检参数用计划计算出的 qty，保证令牌绑定一致）
        String manualPlan = savePlan(token, account, instrumentId);
        mockMvc.perform(post("/api/v1/position-plans/{publicId}/approve", manualPlan)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk());
        String planQty = jsonMapper.readTree(planRepository
                        .findByPublicIdAndUserId(UUID.fromString(manualPlan), seedUserId())
                        .orElseThrow()
                        .getComputed())
                .get("qty").asString();
        MvcResult precheck = mockMvc.perform(post("/api/v1/risk/precheck")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + account.getPublicId()
                                + "\",\"instrumentId\":\"" + instrumentId
                                + "\",\"side\":\"LONG\",\"qty\":\"" + planQty
                                + "\",\"entry\":\"100\",\"stop\":\"90\","
                                + "\"leverage\":2,\"period\":\"INTRADAY\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(true))
                .andReturn();
        String orderToken = jsonField(precheck, "orderToken");
        MvcResult manualResult = mockMvc.perform(
                        post("/api/v1/position-plans/{publicId}/execute", manualPlan)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"orderToken\":\"" + orderToken + "\"}"))
                .andExpect(status().isOk())
                .andReturn();
        String manualOrderPublicId = jsonField(manualResult, "orderPublicId");
        assertThat(orderRepository.findByPublicId(UUID.fromString(manualOrderPublicId)).orElseThrow().isAutoExecuted())
                .isFalse();

        // 直接下单：autoExecuted = false（响应与落库一致）
        MvcResult directResult = mockMvc.perform(post("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + account.getPublicId()
                                + "\",\"instrumentId\":\"" + instrumentId
                                + "\",\"side\":\"BUY\",\"quantity\":\"0.01\",\"price\":\"100\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.autoExecuted").value(false))
                .andReturn();
        String directOrderPublicId = jsonField(directResult, "publicId");
        assertThat(orderRepository.findByPublicId(UUID.fromString(directOrderPublicId)).orElseThrow().isAutoExecuted())
                .isFalse();

        // 订单列表响应：自动单 autoExecuted=true，人工 / 直接单 false
        MvcResult orders = mockMvc.perform(get("/api/v1/paper/orders")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .param("accountPublicId", account.getPublicId().toString()))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode items = jsonMapper.readTree(orders.getResponse().getContentAsString()).get("items");
        assertThat(items.size()).isEqualTo(3);
        assertThat(markerValue(items, autoOrderPublicId)).isTrue();
        assertThat(markerValue(items, manualOrderPublicId)).isFalse();
        assertThat(markerValue(items, directOrderPublicId)).isFalse();
    }

    // —— 辅助 ——

    private Long seedUserId() {
        return userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow().getId();
    }

    private Account newAccount(Long userId) {
        return accountRepository.save(new Account(
                UUID.randomUUID(), userId, "PAPER", "CRYPTO", "USDT",
                new BigDecimal("10000"), "exec-linkage-it-" + UUID.randomUUID(), Instant.now()));
    }

    private String loginAccessToken() throws Exception {
        return jsonField(mockMvc.perform(
                        post("/api/v1/auth/login")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + SEED_EMAIL + "\",\"password\":\"" + SEED_PASSWORD + "\"}"))
                .andExpect(status().isOk())
                .andReturn(), "accessToken");
    }

    /** 每个测试独立的 CRYPTO 标的，保证下单/风控评估可用且互不干扰。 */
    private String ensureCryptoInstrument(String prefix) {
        String instrumentId = "BINANCE:SPOT:" + prefix + UUID.randomUUID().toString().substring(0, 6).toUpperCase();
        Instant now = Instant.now();
        instrumentRepository.save(new Instrument(
                instrumentId, AssetClass.CRYPTO, "BINANCE", prefix + "USDT",
                "执行模式联动测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private ExecutionMode saveMode(Account account, Long strategyId, String instrumentId, ExecutionMode.Mode modeEnum) {
        ExecutionMode entity = ExecutionMode.of(account.getId(), strategyId, instrumentId);
        entity.setMode(modeEnum.name());
        entity.setAcknowledgedRisk(true);
        return executionModeRepository.save(entity);
    }

    private ExecutionMode reloadMode(Long id) {
        return executionModeRepository.findById(id).orElseThrow();
    }

    private List<ExecutionAudit> forceManualAudits(Long accountId) {
        return executionAuditRepository
                .findByAccountIdAndActionOrderByCreatedAtAsc(accountId, ExecutionModeGuard.ACTION_FORCE_MANUAL);
    }

    private void cooldown(String token, Account account, int minutes) throws Exception {
        mockMvc.perform(post("/api/v1/risk/kill-switch")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .param("accountPublicId", account.getPublicId().toString())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"action\":\"COOLDOWN\",\"minutes\":" + minutes
                                + ",\"reason\":\"连续被拒测试冷静期\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.cooldownUntil").isNotEmpty());
    }

    private String savePlan(String token, Account account, String instrumentId) throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/position-plans")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(PLAN_BODY_TEMPLATE.formatted(
                                        account.getPublicId().toString(), instrumentId)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("DRAFT"))
                .andReturn();
        return jsonField(result, "publicId");
    }

    /** 自动执行被风控拒绝（冷静期拦截）：422 + RISK_LIMIT_BREACH。 */
    private void autoExecuteExpectingRiskRejection(String token, String planId) throws Exception {
        mockMvc.perform(post("/api/v1/position-plans/{publicId}/auto-execute", planId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.code").value("RISK_LIMIT_BREACH"));
    }

    /** 订单列表 JSON 中指定订单的 autoExecuted 取值。 */
    private static boolean markerValue(JsonNode items, String orderPublicId) {
        for (JsonNode item : items) {
            if (orderPublicId.equals(item.get("publicId").asString())) {
                return item.get("autoExecuted").asBoolean();
            }
        }
        throw new IllegalStateException("订单不在列表中: " + orderPublicId);
    }

    private static String jsonField(MvcResult result, String field) throws Exception {
        String json = result.getResponse().getContentAsString();
        String needle = "\"" + field + "\":";
        int start = json.indexOf(needle);
        if (start < 0) {
            throw new IllegalStateException("Field not found: " + field + " in " + json);
        }
        start += needle.length();
        while (start < json.length() && (json.charAt(start) == '"' || json.charAt(start) == ' ')) {
            if (json.charAt(start) == '"') {
                int end = json.indexOf('"', start + 1);
                return json.substring(start + 1, end);
            }
            start++;
        }
        int end = start;
        while (end < json.length() && ",}]".indexOf(json.charAt(end)) < 0) {
            end++;
        }
        return json.substring(start, end);
    }
}
