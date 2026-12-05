package com.tradepulse.position.api;

import static org.hamcrest.Matchers.hasItem;
import static org.hamcrest.Matchers.hasSize;
import static org.hamcrest.Matchers.nullValue;
import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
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
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.repo.RiskSnapshotRepository;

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
