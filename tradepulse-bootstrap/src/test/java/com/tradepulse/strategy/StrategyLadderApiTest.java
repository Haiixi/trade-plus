package com.tradepulse.strategy;

import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.hasItem;
import static org.hamcrest.Matchers.hasSize;
import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Instant;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.data.domain.Pageable;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.position.api.InternalRiskController;
import com.tradepulse.strategy.ladder.StrategyLadderEvent;
import com.tradepulse.strategy.ladder.StrategyLadderEventRepository;
import com.tradepulse.strategy.repo.StrategyRepository;

/**
 * 策略额度阶梯集成（需求 §6.2）：GET / POST confirm 接口、属主校验、
 * 内部评估接口的 LADDER_* 检查（L0 闸门 / L1 限额 / 组合信号 / PAPER 不做阶梯检查）。
 */
@SpringBootTest(properties = "tradepulse.internal-token=internal-ladder-test-token")
@AutoConfigureMockMvc
class StrategyLadderApiTest {

    private static final String TOKEN = "internal-ladder-test-token";
    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String CN_INSTRUMENT = "CN:SPOT:000001.SZ";
    private static final String CRYPTO_INSTRUMENT = "BINANCE:SPOT:BTCUSDT";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private StrategyLadderEventRepository ladderEventRepository;

    @BeforeEach
    void ensureInstruments() {
        Instant now = Instant.now();
        if (instrumentRepository.findByInstrumentId(CN_INSTRUMENT).isEmpty()) {
            instrumentRepository.save(new Instrument(
                    CN_INSTRUMENT, AssetClass.CN_STOCK, "CN", "000001.SZ", "Ping An Bank",
                    null, "CNY", "SPOT", "ACTIVE", now, now));
        }
        if (instrumentRepository.findByInstrumentId(CRYPTO_INSTRUMENT).isEmpty()) {
            instrumentRepository.save(new Instrument(
                    CRYPTO_INSTRUMENT, AssetClass.CRYPTO, "CRYPTO", "BTCUSDT", "Bitcoin",
                    null, "USDT", "SPOT", "ACTIVE", now, now));
        }
    }

    /** 新建策略 → GET ladder 为 L0、无事件、限额与晋级目标按「进入 L1 后」填。 */
    @Test
    void getLadder_newStrategy_returnsL0() throws Exception {
        String token = loginAccessToken();
        String publicId = createStrategy(token, "ladder-l0-" + suffix());

        mockMvc.perform(get("/api/v1/strategies/" + publicId + "/ladder")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.level").value("L0"))
                .andExpect(jsonPath("$.enteredAt").exists())
                .andExpect(jsonPath("$.attempts").value(0))
                .andExpect(jsonPath("$.blocks").value(0))
                .andExpect(jsonPath("$.consecutiveDemotions").value(0))
                .andExpect(jsonPath("$.confirmedAt").value(nullValue()))
                .andExpect(jsonPath("$.limits.orderNotionalPct").value(nullValue()))
                .andExpect(jsonPath("$.progress.requiredTrades").value(60))
                .andExpect(jsonPath("$.progress.requiredDays").value(28))
                .andExpect(jsonPath("$.progress.promotable").value(false))
                .andExpect(jsonPath("$.progress.unmet", hasSize(1)))
                .andExpect(jsonPath("$.events", hasSize(0)));
    }

    /** 他人策略：GET / confirm 一律 404（不返回 403，不暴露存在性）。 */
    @Test
    void getAndConfirm_otherUsersStrategy_returns404() throws Exception {
        String ownerToken = loginAccessToken();
        String otherToken = registerAccessToken();
        String publicId = createStrategy(ownerToken, "ladder-private-" + suffix());

        mockMvc.perform(get("/api/v1/strategies/" + publicId + "/ladder")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("NOT_FOUND"));

        mockMvc.perform(post("/api/v1/strategies/" + publicId + "/ladder/confirm")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"acknowledgedRisk\":true}"))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("NOT_FOUND"));
    }

    /** 未勾选风险确认（acknowledgedRisk 非 true）→ 400 VALIDATION_ERROR。 */
    @Test
    void confirm_withoutAcknowledgedRisk_returns400() throws Exception {
        String token = loginAccessToken();
        String publicId = createStrategy(token, "ladder-ack-" + suffix());

        mockMvc.perform(post("/api/v1/strategies/" + publicId + "/ladder/confirm")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value(containsString("acknowledgedRisk=true")));
    }

    /** 确认 → L1：confirmed_at 记录、一条 L0→L1 事件、详情与列表带出 ladderLevel=L1。 */
    @Test
    void confirm_entersL1WithEventAndLadderLevelOnListAndDetail() throws Exception {
        String token = loginAccessToken();
        String publicId = createStrategy(token, "ladder-confirm-" + suffix());
        Long strategyId = strategyIdOf(publicId);

        mockMvc.perform(post("/api/v1/strategies/" + publicId + "/ladder/confirm")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"acknowledgedRisk\":true}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.level").value("L1"))
                .andExpect(jsonPath("$.confirmedAt").exists())
                .andExpect(jsonPath("$.limits.orderNotionalPct").value(1))
                .andExpect(jsonPath("$.limits.ordersPerDay").value(3))
                .andExpect(jsonPath("$.limits.exposurePct").value(1))
                .andExpect(jsonPath("$.limits.dailyLossPct").value(1))
                .andExpect(jsonPath("$.events", hasSize(1)))
                .andExpect(jsonPath("$.events[0].fromLevel").value("L0"))
                .andExpect(jsonPath("$.events[0].toLevel").value("L1"))
                .andExpect(jsonPath("$.events[0].reason").value("人工确认进入 L1"));

        mockMvc.perform(get("/api/v1/strategies/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.ladderLevel").value("L1"));

        mockMvc.perform(get("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.publicId=='" + publicId + "')].ladderLevel",
                        hasItem("L1")));

        // 事件表落库：L0 → L1、原因「人工确认进入 L1」
        var events = ladderEventRepository
                .findByStrategyIdOrderByIdDesc(strategyId, Pageable.ofSize(20));
        org.assertj.core.api.Assertions.assertThat(events).hasSize(1);
        StrategyLadderEvent event = events.get(0);
        org.assertj.core.api.Assertions.assertThat(event.getFromLevel()).isEqualTo("L0");
        org.assertj.core.api.Assertions.assertThat(event.getToLevel()).isEqualTo("L1");
    }

    /** 已在阶梯中（L1）再次 confirm → 409 CONFLICT。 */
    @Test
    void confirm_again_returns409() throws Exception {
        String token = loginAccessToken();
        String publicId = createStrategy(token, "ladder-twice-" + suffix());
        confirmL1(token, publicId);

        mockMvc.perform(post("/api/v1/strategies/" + publicId + "/ladder/confirm")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"acknowledgedRisk\":true}"))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("CONFLICT"))
                .andExpect(jsonPath("$.message").value(containsString("当前 L1")));
    }

    /**
     * L0 实盘信号（SIGNAL + LIVE + strategyId）：LADDER_LIVE_GATE 失败 → allowed=false；
     * confirm 进入 L1 后限额内（1% 权益，BINANCE:SPOT:BTCUSDT）的单全部阶梯项通过、计数 attempts=1。
     */
    @Test
    void internalEvaluate_l0GateBlocksThenConfirmAllowsWithinLimits() throws Exception {
        String token = loginAccessToken();
        String publicId = createStrategy(token, "ladder-gate-" + suffix());
        Long strategyId = strategyIdOf(publicId);
        Long accountId = createAccountId(token, "CRYPTO", "10000");

        mockMvc.perform(
                        internalEvaluateRequest(CRYPTO_INSTRUMENT, accountId, strategyId, "LIVE", "1", "100"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(false))
                .andExpect(jsonPath("$.checks[?(@.code=='LADDER_LIVE_GATE')].pass", hasItem(false)))
                .andExpect(jsonPath("$.checks[?(@.code=='LADDER_NOTIONAL')]").isEmpty());

        confirmL1(token, publicId);

        mockMvc.perform(
                        internalEvaluateRequest(CRYPTO_INSTRUMENT, accountId, strategyId, "LIVE", "1", "100"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(true))
                .andExpect(jsonPath("$.checks[?(@.code=='LADDER_LIVE_GATE')].pass", hasItem(true)))
                .andExpect(jsonPath("$.checks[?(@.code=='LADDER_NOTIONAL')].pass", hasItem(true)))
                .andExpect(jsonPath("$.checks[?(@.code=='LADDER_ORDERS_PER_DAY')].pass", hasItem(true)))
                .andExpect(jsonPath("$.checks[?(@.code=='LADDER_EXPOSURE')].pass", hasItem(true)))
                .andExpect(jsonPath("$.checks[?(@.code=='LADDER_DAILY_LOSS')].pass", hasItem(true)));

        // 计数落库：闸门失败（L0）不计数，confirm 后这一次放行计 1 次
        mockMvc.perform(get("/api/v1/strategies/" + publicId + "/ladder")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.level").value("L1"))
                .andExpect(jsonPath("$.attempts").value(1))
                .andExpect(jsonPath("$.blocks").value(0));
    }

    /** L1 超单笔名义（200 USDT = 2% > 1%）：LADDER_NOTIONAL 失败 → allowed=false、blocks 计数 +1。 */
    @Test
    void internalEvaluate_overNotional_blocked() throws Exception {
        String token = loginAccessToken();
        String publicId = createStrategy(token, "ladder-notional-" + suffix());
        Long strategyId = strategyIdOf(publicId);
        Long accountId = createAccountId(token, "CRYPTO", "10000");
        confirmL1(token, publicId);

        mockMvc.perform(
                        internalEvaluateRequest(CRYPTO_INSTRUMENT, accountId, strategyId, "LIVE", "2", "100"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(false))
                .andExpect(jsonPath("$.checks[?(@.code=='LADDER_NOTIONAL')].pass", hasItem(false)));

        mockMvc.perform(get("/api/v1/strategies/" + publicId + "/ladder")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.attempts").value(1))
                .andExpect(jsonPath("$.blocks").value(1));
    }

    /** LIVE 信号无 strategyId（组合信号）：默认开关下闸门失败、无后续限额项。 */
    @Test
    void internalEvaluate_liveWithoutStrategyId_gateFails() throws Exception {
        String token = loginAccessToken();
        Long accountId = createAccountId(token, "CN_STOCK", "10000");

        mockMvc.perform(post("/internal/v1/risk/evaluate")
                                .header(InternalRiskController.TOKEN_HEADER, TOKEN)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("""
                                        {"accountId":%d,"instrumentId":"%s",
                                         "side":"BUY","qty":"1","price":"10",
                                         "stop":null,"leverage":null,"period":null,"source":"SIGNAL",
                                         "mode":"LIVE"}
                                        """.formatted(accountId, CN_INSTRUMENT)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(false))
                .andExpect(jsonPath("$.checks[?(@.code=='LADDER_LIVE_GATE')].pass", hasItem(false)))
                .andExpect(jsonPath("$.checks[?(@.code=='LADDER_LIVE_GATE')].detail",
                        hasItem(containsString("组合信号实盘下单未启用"))));
    }

    /** PAPER 信号（带 strategyId）：响应里没有任何 LADDER_* 检查项、不写阶梯计数。 */
    @Test
    void internalEvaluate_paperMode_hasNoLadderChecks() throws Exception {
        String token = loginAccessToken();
        String publicId = createStrategy(token, "ladder-paper-" + suffix());
        Long strategyId = strategyIdOf(publicId);
        Long accountId = createAccountId(token, "CN_STOCK", "10000");

        MvcResult result = mockMvc.perform(
                        internalEvaluateRequest(CN_INSTRUMENT, accountId, strategyId, "PAPER", "1", "10"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.allowed").value(true))
                .andReturn();

        org.assertj.core.api.Assertions.assertThat(result.getResponse().getContentAsString())
                .doesNotContain("LADDER_");

        mockMvc.perform(get("/api/v1/strategies/" + publicId + "/ladder")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.attempts").value(0));
    }

    // ---- helpers ----

    private org.springframework.test.web.servlet.RequestBuilder internalEvaluateRequest(
            String instrumentId, Long accountId, Long strategyId, String mode, String qty, String price) {
        return post("/internal/v1/risk/evaluate")
                .header(InternalRiskController.TOKEN_HEADER, TOKEN)
                .contentType(MediaType.APPLICATION_JSON)
                .content("""
                        {"accountId":%d,"instrumentId":"%s",
                         "side":"BUY","qty":"%s","price":"%s",
                         "stop":null,"leverage":null,"period":null,"source":"SIGNAL",
                         "strategyId":%d,"mode":"%s"}
                        """.formatted(accountId, instrumentId, qty, price, strategyId, mode));
    }

    private void confirmL1(String token, String publicId) throws Exception {
        mockMvc.perform(post("/api/v1/strategies/" + publicId + "/ladder/confirm")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"acknowledgedRisk\":true}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.level").value("L1"));
    }

    private String createStrategy(String token, String name) throws Exception {
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(pythonBody(name)))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.ladderLevel").value("L0"))
                        .andReturn();
        return jsonField(create, "publicId");
    }

    private Long strategyIdOf(String publicId) {
        return strategyRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow().getId();
    }

    private Long createAccountId(String token, String assetClass, String cash) throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/paper/accounts")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"assetClass\":\"%s\",\"cash\":\"%s\"}"
                                                .formatted(assetClass, cash)))
                        .andExpect(status().isCreated())
                        .andReturn();
        String publicId = jsonField(result, "publicId");
        return accountRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow().getId();
    }

    private static String pythonBody(String name) {
        return """
                {"name":"%s","assetClass":"CN_STOCK","dialect":"PYTHON",
                 "sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                """
                .formatted(name);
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

    private String registerAccessToken() throws Exception {
        String email = "ladder-it-" + UUID.randomUUID() + "@tradepulse.test";
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/register")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\""
                                                        + email
                                                        + "\",\"password\":\"secret1\"}"))
                        .andExpect(status().isCreated())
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

    private static String suffix() {
        return UUID.randomUUID().toString().substring(0, 8);
    }
}
