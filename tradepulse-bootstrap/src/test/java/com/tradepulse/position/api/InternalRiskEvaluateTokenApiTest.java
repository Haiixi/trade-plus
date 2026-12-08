package com.tradepulse.position.api;

import static org.hamcrest.Matchers.hasItem;
import static org.hamcrest.Matchers.hasSize;
import static org.hamcrest.Matchers.nullValue;
import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalTime;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.UUID;
import java.util.stream.Stream;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.alert.domain.AlertEvent;
import com.tradepulse.alert.repo.AlertEventRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.repo.RiskSnapshotRepository;
import com.tradepulse.position.service.SignalBlockAlertService;

/** 内部风控评估（配置令牌后）：鉴权、共享检查结果、SIGNAL 不写快照与减仓放行（设计 §6）。 */
@SpringBootTest(properties = "tradepulse.internal-token=internal-evaluate-test-token")
@AutoConfigureMockMvc
class InternalRiskEvaluateTokenApiTest {

    private static final String TOKEN = "internal-evaluate-test-token";
    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String INSTRUMENT_ID = "CN:SPOT:000001.SZ";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private RiskSnapshotRepository riskSnapshotRepository;

    @Autowired
    private AlertEventRepository alertEventRepository;

    @BeforeEach
    void ensureInstrument() {
        Instant now = Instant.now();
        if (instrumentRepository.findByInstrumentId(INSTRUMENT_ID).isEmpty()) {
            instrumentRepository.save(
                    new Instrument(
                            INSTRUMENT_ID,
                            AssetClass.CN_STOCK,
                            "CN",
                            "000001.SZ",
                            "Ping An Bank",
                            null,
                            "CNY",
                            "SPOT",
                            "ACTIVE",
                            now,
                            now));
        }
    }

    /** 请求头缺失 → 401。 */
    @Test
    void evaluate_withoutTokenHeader_returns401() throws Exception {
        mockMvc.perform(
                        post("/internal/v1/risk/evaluate")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(validBody(1L, "BUY", "1", "10", "DIRECT")))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value("UNAUTHORIZED"));
    }

    /** 令牌错误 → 401。 */
    @Test
    void evaluate_withWrongToken_returns401() throws Exception {
        mockMvc.perform(
                        post("/internal/v1/risk/evaluate")
                                .header(InternalRiskController.TOKEN_HEADER, "not-the-token")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(validBody(1L, "BUY", "1", "10", "DIRECT")))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value("UNAUTHORIZED"));
    }

    /** 令牌正确 + 开仓超限 → 200、allowed=false、checks 含对应检查码。 */
    @Test
    void evaluate_overLimitOpeningOrder_returnsAllowedFalseWithChecks() throws Exception {
        String jwt = loginAccessToken();
        Long accountId = createAccountInternalId(jwt);

        mockMvc.perform(
                        post("/internal/v1/risk/evaluate")
                                .header(InternalRiskController.TOKEN_HEADER, TOKEN)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(validBody(accountId, "BUY", "600", "10", "DIRECT")))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(false))
                .andExpect(jsonPath("$.reducing").value(false))
                .andExpect(jsonPath("$.riskTier").value("MEDIUM"))
                .andExpect(jsonPath("$.riskPct").value(nullValue()))
                .andExpect(jsonPath("$.checks[*].code", hasItem("POSITION_CAP")));
    }

    /** source=SIGNAL 时不新增 risk_snapshots 行。 */
    @Test
    void evaluate_signalSource_doesNotWriteSnapshot() throws Exception {
        String jwt = loginAccessToken();
        Long accountId = createAccountInternalId(jwt);
        long before = riskSnapshotRepository.countByAccountId(accountId);

        mockMvc.perform(
                        post("/internal/v1/risk/evaluate")
                                .header(InternalRiskController.TOKEN_HEADER, TOKEN)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(validBody(accountId, "BUY", "1", "10", "SIGNAL")))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(true))
                .andExpect(jsonPath("$.reducing").value(false));

        assertThat(riskSnapshotRepository.countByAccountId(accountId)).isEqualTo(before);
    }

    /** 减仓单 → allowed=true、reducing=true、checks 为空数组；只有 notional 有值，其余指标为 null。 */
    @Test
    void evaluate_reducingOrder_returnsAllowedTrue() throws Exception {
        String jwt = loginAccessToken();
        Long accountId = createAccountInternalId(jwt);
        positionRepository.save(
                new Position(accountId, INSTRUMENT_ID, new BigDecimal("100"), new BigDecimal("10.5"), null));

        mockMvc.perform(
                        post("/internal/v1/risk/evaluate")
                                .header(InternalRiskController.TOKEN_HEADER, TOKEN)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(validBody(accountId, "SELL", "60", "10.5", "DIRECT")))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(true))
                .andExpect(jsonPath("$.reducing").value(true))
                .andExpect(jsonPath("$.notional").value("630.0"))
                .andExpect(jsonPath("$.equity").value(nullValue()))
                .andExpect(jsonPath("$.riskTier").value(nullValue()))
                .andExpect(jsonPath("$.checks", hasSize(0)));
    }

    /** 参数非法（side 非 BUY/SELL、qty 非正数、leverage 超出 1–10）→ 400 VALIDATION_ERROR。 */
    @ParameterizedTest(name = "{index}：{4}")
    @MethodSource("invalidRequests")
    void evaluate_invalidParams_returns400(
            String side, String qty, String price, Integer leverage, String scenario) throws Exception {
        String jwt = loginAccessToken();
        Long accountId = createAccountInternalId(jwt);

        mockMvc.perform(
                        post("/internal/v1/risk/evaluate")
                                .header(InternalRiskController.TOKEN_HEADER, TOKEN)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(bodyWithLeverage(accountId, side, qty, price, leverage, "DIRECT")))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    static Stream<Arguments> invalidRequests() {
        return Stream.of(
                Arguments.of("LONG", "1", "10", null, "side 非 BUY/SELL"),
                Arguments.of("BUY", "0", "10", null, "qty 非正数"),
                Arguments.of("BUY", "1", "10", 11, "leverage 超出 1–10"));
    }

    /** SIGNAL 被拦：发一条 RISK_LIMIT_BREACH / WARN 告警（eventKey risk-block:账户:clientOrderId:指纹，payload 带 instrumentId）；同一 clientOrderId 重复请求被 60 分钟节流，不再新增。 */
    @Test
    void evaluate_signalBlockedByLimits_publishesRiskLimitAlertOnce() throws Exception {
        String jwt = loginAccessToken();
        Long accountId = createAccountInternalId(jwt);
        Long userId = accountRepository.findById(accountId).orElseThrow().getUserId();
        // 账户级覆盖：单笔名义上限 MEDIUM 0.1 → BUY 600×10 = 0.6x 被拒（确定性失败项 EXPOSURE_LIMIT）
        String accountPublicId =
                accountRepository.findById(accountId).orElseThrow().getPublicId().toString();
        updateAccountLimit(jwt, accountPublicId, "maxOrderNotionalMultiple", "0.05", "0.1", "0.2");
        String body = """
                {"accountId":%d,"instrumentId":"%s",
                 "side":"BUY","qty":"600","price":"10",
                 "stop":null,"leverage":null,"period":null,"source":"SIGNAL",
                 "clientOrderId":"sig-block-1","strategyId":5,"mode":"PAPER","interval":"1h"}
                """
                .formatted(accountId, INSTRUMENT_ID);

        mockMvc.perform(
                        post("/internal/v1/risk/evaluate")
                                .header(InternalRiskController.TOKEN_HEADER, TOKEN)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(false));

        List<AlertEvent> blocked = riskBlockEvents(userId, accountId);
        assertThat(blocked).hasSize(1);
        AlertEvent event = blocked.get(0);
        assertThat(event.getEventType()).isEqualTo(SignalBlockAlertService.TYPE_RISK_LIMIT_BREACH);
        assertThat(event.getLevel()).isEqualTo("WARN");
        assertThat(event.getEventKey()).startsWith("risk-block:" + accountId + ":sig-block-1:");
        assertThat(event.getPayload()).contains("\"instrumentId\":\"" + INSTRUMENT_ID + "\"");
        assertThat(event.getPayload()).contains("\"interval\":\"1h\"");
        assertThat(event.getPayload()).contains("\"side\":\"BUY\"");
        assertThat(event.getBody()).contains("不会生成订单");
        // 正文用检查中文名（需求 §16.0：不输出英文检查码；码值只在 payload 里供内部追溯）
        assertThat(event.getBody()).contains("单笔敞口").doesNotContain("EXPOSURE_LIMIT");

        // 同一 clientOrderId 重复请求：同一 eventKey 在 60 分钟内只发一次
        mockMvc.perform(
                        post("/internal/v1/risk/evaluate")
                                .header(InternalRiskController.TOKEN_HEADER, TOKEN)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(false));
        assertThat(riskBlockEvents(userId, accountId)).hasSize(1);
    }

    /** SIGNAL 被 LIQUIDITY_GATE 拦截：告警类型为 LIQUIDITY_GATE_TRIGGERED / WARN。 */
    @Test
    void evaluate_signalBlockedByLiquidityGate_publishesLiquidityGateAlert() throws Exception {
        String jwt = loginAccessToken();
        Long accountId = createAccountInternalId(jwt);
        Long userId = accountRepository.findById(accountId).orElseThrow().getUserId();
        String window = tradingWindowOutsideNow();
        try {
            mockMvc.perform(
                            put("/api/v1/risk/gates/" + INSTRUMENT_ID)
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + jwt)
                                    .contentType(MediaType.APPLICATION_JSON)
                                    .content("{\"tradingWindows\":\"%s\",\"liquidityEnforced\":false}"
                                            .formatted(window)))
                    .andExpect(status().isOk());

            mockMvc.perform(
                            post("/internal/v1/risk/evaluate")
                                    .header(InternalRiskController.TOKEN_HEADER, TOKEN)
                                    .contentType(MediaType.APPLICATION_JSON)
                                    .content("""
                                            {"accountId":%d,"instrumentId":"%s",
                                             "side":"BUY","qty":"1","price":"10",
                                             "stop":null,"leverage":null,"period":null,"source":"SIGNAL",
                                             "clientOrderId":"sig-gate-1"}
                                            """
                                                    .formatted(accountId, INSTRUMENT_ID)))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.allowed").value(false));

            List<AlertEvent> blocked = riskBlockEvents(userId, accountId);
            assertThat(blocked).hasSize(1);
            assertThat(blocked.get(0).getEventType())
                    .isEqualTo(SignalBlockAlertService.TYPE_LIQUIDITY_GATE);
            assertThat(blocked.get(0).getLevel()).isEqualTo("WARN");
        } finally {
            // 恢复配置，避免影响同库其他用例（清空时段窗口即全天放行）
            mockMvc.perform(
                            put("/api/v1/risk/gates/" + INSTRUMENT_ID)
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + jwt)
                                    .contentType(MediaType.APPLICATION_JSON)
                                    .content("{\"tradingWindows\":null,\"liquidityEnforced\":false}"))
                    .andExpect(status().isOk());
        }
    }

    /** allowed=true 不发告警；带 strategyId / mode 的新字段正常接受、参与评估不受影响。 */
    @Test
    void evaluate_allowedWithNewFields_doesNotPublishAlert() throws Exception {
        String jwt = loginAccessToken();
        Long accountId = createAccountInternalId(jwt);
        Long userId = accountRepository.findById(accountId).orElseThrow().getUserId();

        mockMvc.perform(
                        post("/internal/v1/risk/evaluate")
                                .header(InternalRiskController.TOKEN_HEADER, TOKEN)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("""
                                        {"accountId":%d,"instrumentId":"%s",
                                         "side":"BUY","qty":"1","price":"10",
                                         "stop":null,"leverage":null,"period":null,"source":"SIGNAL",
                                         "clientOrderId":"sig-ok-1","strategyId":7,"mode":"PAPER"}
                                        """
                                                .formatted(accountId, INSTRUMENT_ID)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(true));

        assertThat(riskBlockEvents(userId, accountId)).isEmpty();
    }

    /** 按账户过滤 risk-block 前缀事件：同类各用例共用种子用户，用账户 id 隔离断言范围。 */
    private List<AlertEvent> riskBlockEvents(Long userId, Long accountId) {
        return alertEventRepository
                .findByUserIdOrderByCreatedAtDesc(userId, PageRequest.of(0, 200)).stream()
                .filter(event -> event.getEventKey().startsWith("risk-block:" + accountId + ":"))
                .toList();
    }

    /** 通过 PUT /api/v1/risk/limits 给账户（ACCOUNT scope）写一个限额覆盖。 */
    private void updateAccountLimit(
            String jwt, String accountId, String key, String low, String medium, String high)
            throws Exception {
        mockMvc.perform(
                        put("/api/v1/risk/limits")
                                .param("accountPublicId", accountId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + jwt)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"scope":"ACCOUNT","limits":{"%s":{"low":"%s","medium":"%s","high":"%s","action":"REJECT"}}}
                                        """
                                                .formatted(key, low, medium, high)))
                .andExpect(status().isOk());
    }

    /** 当前 UTC 时刻 +2h 至 +3h 的窗口（保证不含现在）。 */
    private static String tradingWindowOutsideNow() {
        DateTimeFormatter format = DateTimeFormatter.ofPattern("HH:mm");
        LocalTime start = LocalTime.now(ZoneOffset.UTC).plusHours(2).truncatedTo(ChronoUnit.MINUTES);
        return start.format(format) + "-" + start.plusHours(1).format(format);
    }

    private static String validBody(Long accountId, String side, String qty, String price, String source) {
        return bodyWithLeverage(accountId, side, qty, price, null, source);
    }

    private static String bodyWithLeverage(
            Long accountId, String side, String qty, String price, Integer leverage, String source) {
        return """
                {"accountId":%d,"instrumentId":"%s",
                 "side":"%s","qty":"%s","price":"%s",
                 "stop":null,"leverage":%s,"period":null,"source":"%s"}
                """
                .formatted(accountId, INSTRUMENT_ID, side, qty, price, leverage, source);
    }

    private Long createAccountInternalId(String jwt) throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/paper/accounts")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + jwt)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"assetClass":"CN_STOCK","cash":"10000"}
                                                """))
                        .andExpect(status().isCreated())
                        .andReturn();
        String publicId = jsonField(result, "publicId");
        return accountRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow().getId();
    }

    private String loginAccessToken() throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\""
                                                        + SEED_EMAIL
                                                        + "\",\"password\":\""
                                                        + SEED_PASSWORD
                                                        + "\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        return jsonField(result, "accessToken");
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
