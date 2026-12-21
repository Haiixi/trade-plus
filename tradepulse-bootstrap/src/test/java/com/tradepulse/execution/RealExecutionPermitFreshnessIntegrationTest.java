package com.tradepulse.execution;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.Map;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.execution.support.DeepcoinTestServer;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * F-31 冻结时钟测试：许可有效期不超过行情新鲜期（freshUntil = openTime + max(3×周期, 5 分钟)），
 * 以及 OPEN/CLOSE 在新鲜期边界、无新 K 线/新 K 线到达时的精确判定。每个拒绝场景断言零交易所写。
 */
@SpringBootTest
@AutoConfigureMockMvc
@Import(RealExecutionFixtureService.class)
class RealExecutionPermitFreshnessIntegrationTest {

    private static final String INTERNAL_TOKEN = "r22-freshness-token-test";
    private static final long ALLOWED_AGE_MILLIS = 3L * 60L * 60L * 1000L;
    private static final DeepcoinTestServer DEEPCOIN = new DeepcoinTestServer().start();

    @DynamicPropertySource
    static void deepcoinProperties(DynamicPropertyRegistry registry) {
        registry.add("tradepulse.deepcoin.base-url", () -> DEEPCOIN.baseUrl());
        registry.add("tradepulse.deepcoin.real-submit-armed", () -> "true");
        registry.add("tradepulse.internal-token", () -> INTERNAL_TOKEN);
    }

    @AfterAll
    static void shutdownServer() {
        DEEPCOIN.shutdown();
    }

    @Autowired
    private MockMvc mockMvc;
    @Autowired
    private JsonMapper jsonMapper;
    @Autowired
    private RealExecutionFixtureService fixtures;
    @Autowired
    private OrderSubmitIntentRepository intentRepository;
    @Autowired
    private CandleRepository candleRepository;
    @Autowired
    private JdbcTemplate jdbcTemplate;
    @Autowired
    private RealExecutionAdmissionService admissionService;
    @Autowired
    private RealExecutionPermitService permitService;

    private Instant fixedNow;

    @BeforeEach
    void freezeInitialClock() {
        DEEPCOIN.reset();
        fixedNow = Instant.now().truncatedTo(ChronoUnit.MILLIS);
        freeze(fixedNow);
    }

    @AfterEach
    void restoreClock() {
        admissionService.useClock(null);
        permitService.useClock(null);
        DEEPCOIN.reset();
    }

    private void freeze(Instant instant) {
        Clock clock = Clock.fixed(instant, ZoneOffset.UTC);
        admissionService.useClock(clock);
        permitService.useClock(clock);
    }

    /** openTime 使得 freshUntil = fixedNow + remainingMillis（允许年龄按任务周期 1h 计 = 3h）。 */
    private Instant openTimeWithRemaining(long remainingMillis) {
        return fixedNow.minusMillis(ALLOWED_AGE_MILLIS).plusMillis(remainingMillis);
    }

    private Fixture freshWithCandle(Instant openTime, BigDecimal close) {
        DEEPCOIN.reset();
        Fixture fixture = fixtures.newRealFixture(
                RealExecutionFixtureService.BTC, "100000", "60000", true, true);
        fixtures.prepareCandle(RealExecutionFixtureService.BTC, "1h", openTime, close);
        return fixture;
    }

    private Fixture closeFixture(Instant openTime, BigDecimal close) {
        Fixture fixture = freshWithCandle(openTime, close);
        fixtures.seedPosition(fixture, "LONG", "0.01", "100000", 5, "200");
        DEEPCOIN.setPositionsJson(
                "[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"10\",\"posSide\":\"long\"}]");
        return fixture;
    }

    private OrderSubmitIntent pendingOpen(Fixture f) {
        return fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
    }

    private OrderSubmitIntent pendingClose(Fixture f) {
        return fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "CLOSE", "MARKET", new BigDecimal("0.01"),
                new BigDecimal("100000"), new BigDecimal("200"));
    }

    private JsonNode admission(long orderId) throws Exception {
        MvcResult result = mockMvc.perform(post("/internal/v1/execution/admission")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"orderId\":" + orderId + "}"))
                .andExpect(status().isOk())
                .andReturn();
        return jsonMapper.readTree(result.getResponse().getContentAsString());
    }

    private JsonNode consume(long orderId, String token) throws Exception {
        MvcResult result = mockMvc.perform(post("/internal/v1/execution/admission/consume")
                        .header("X-Internal-Token", INTERNAL_TOKEN)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(jsonMapper.writeValueAsString(
                                Map.of("orderId", orderId, "token", token))))
                .andExpect(status().isOk())
                .andReturn();
        return jsonMapper.readTree(result.getResponse().getContentAsString());
    }

    private String issueAllowed(JsonNode response) {
        assertThat(response.get("allowed").asBoolean()).as(response.toString()).isTrue();
        return response.get("authorization").get("token").asString();
    }

    private void assertConsumeDeniedNoWrite(
            OrderSubmitIntent intent, String token, String expectedCode) throws Exception {
        int requestsBefore = DEEPCOIN.seenPaths().size();
        JsonNode result = consume(intent.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isFalse();
        assertThat(result.get("code").asString()).isEqualTo(expectedCode);
        assertThat(result.get("messageZh").asString()).isNotBlank();
        OrderSubmitIntent after = intentRepository.findById(intent.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(after.getAdmissionConsumedAt()).isNull();
        assertThat(after.getSendAttempts()).isZero();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.seenPaths().size()).isEqualTo(requestsBefore);
    }

    private void assertIssueDeniedNoToken(JsonNode response, OrderSubmitIntent intent, String code) {
        assertThat(response.get("allowed").asBoolean()).as(response.toString()).isFalse();
        assertThat(response.get("checks").toString()).contains(code);
        assertThat(response.get("authorization") == null || response.get("authorization").isNull())
                .isTrue();
        OrderSubmitIntent after = intentRepository.findById(intent.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(after.getAdmissionToken()).isNull();
        assertThat(after.getAdmissionIssuedAt()).isNull();
        assertThat(after.getAdmissionExpiresAt()).isNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.nonGetRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // 1. 签发有效期不超过行情新鲜期

    @Test
    void remaining40s_gt30s_expiresAtIsIssuedPlus30s() throws Exception {
        Fixture f = freshWithCandle(openTimeWithRemaining(40_000), new BigDecimal("100000"));
        OrderSubmitIntent pending = pendingOpen(f);
        JsonNode response = admission(pending.getOrderId());
        String token = issueAllowed(response);
        assertThat(token).matches("^[0-9A-F]{32}$");

        Instant freshUntil = fixedNow.plusMillis(40_000);
        Instant expiresAt = Instant.parse(
                response.get("authorization").get("expiresAt").asString());
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getAdmissionIssuedAt()).isEqualTo(fixedNow);
        assertThat(after.getAdmissionExpiresAt()).isEqualTo(fixedNow.plusSeconds(30));
        assertThat(after.getAdmissionExpiresAt()).isBefore(freshUntil);
        assertThat(expiresAt).isEqualTo(fixedNow.plusSeconds(30));

        JsonNode gate = response.get("authorization").get("gate");
        assertThat(gate.get("version").asInt()).isEqualTo(3);
        assertThat(gate.get("price").get("allowedAgeMillis").asLong())
                .isEqualTo(ALLOWED_AGE_MILLIS);
        assertThat(gate.get("price").get("freshUntilMicros").asLong())
                .isEqualTo(micros(freshUntil));
    }

    @Test
    void remaining10s_lt30s_expiresAtClampedToFreshUntil() throws Exception {
        Fixture f = freshWithCandle(openTimeWithRemaining(10_000), new BigDecimal("100000"));
        OrderSubmitIntent pending = pendingOpen(f);
        JsonNode response = admission(pending.getOrderId());
        issueAllowed(response);

        Instant freshUntil = fixedNow.plusMillis(10_000);
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getAdmissionExpiresAt()).isEqualTo(freshUntil);
        assertThat(after.getAdmissionExpiresAt())
                .isBeforeOrEqualTo(Instant.parse(
                        response.get("authorization").get("expiresAt").asString()));
    }

    @Test
    void remaining0_issueReturnsPriceStale_noToken() throws Exception {
        Fixture f = freshWithCandle(openTimeWithRemaining(0), new BigDecimal("100000"));
        OrderSubmitIntent pending = pendingOpen(f);
        JsonNode response = admission(pending.getOrderId());
        assertIssueDeniedNoToken(response, pending, "PRICE_STALE");
    }

    @Test
    void remainingNegative_admissionReturnsPriceStale_noToken() throws Exception {
        Fixture f = freshWithCandle(openTimeWithRemaining(-1), new BigDecimal("100000"));
        OrderSubmitIntent pending = pendingOpen(f);
        JsonNode response = admission(pending.getOrderId());
        assertIssueDeniedNoToken(response, pending, "PRICE_STALE");
    }

    // ------------------------------------------------------------------
    // 2. consume 新鲜期边界

    @Test
    void consume_1msBeforeFreshUntil_allowed() throws Exception {
        Fixture f = freshWithCandle(openTimeWithRemaining(10_000), new BigDecimal("100000"));
        OrderSubmitIntent pending = pendingOpen(f);
        String token = issueAllowed(admission(pending.getOrderId()));

        freeze(fixedNow.plusMillis(10_000 - 1));
        JsonNode result = consume(pending.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isTrue();
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void consume_atFreshUntil_rejected() throws Exception {
        Fixture f = freshWithCandle(openTimeWithRemaining(10_000), new BigDecimal("100000"));
        OrderSubmitIntent pending = pendingOpen(f);
        String token = issueAllowed(admission(pending.getOrderId()));

        freeze(fixedNow.plusMillis(10_000));
        int requestsBefore = DEEPCOIN.seenPaths().size();
        JsonNode result = consume(pending.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isFalse();
        assertThat(result.get("code").asString())
                .isIn("ADMISSION_PERMIT_EXPIRED", "PRICE_STALE");
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(after.getAdmissionConsumedAt()).isNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.seenPaths().size()).isEqualTo(requestsBefore);
    }

    @Test
    void consume_noNewCandle_pastFreshUntil_rejected() throws Exception {
        Fixture f = freshWithCandle(openTimeWithRemaining(10_000), new BigDecimal("100000"));
        OrderSubmitIntent pending = pendingOpen(f);
        String token = issueAllowed(admission(pending.getOrderId()));

        freeze(fixedNow.plusMillis(11_000));
        assertConsumeDeniedNoWrite(pending, token, "ADMISSION_PERMIT_EXPIRED");
    }

    @Test
    void consume_liveCandleStaleEvenIfTokenExtended_returnsPriceStale() throws Exception {
        Fixture f = freshWithCandle(openTimeWithRemaining(10_000), new BigDecimal("100000"));
        OrderSubmitIntent pending = pendingOpen(f);
        String token = issueAllowed(admission(pending.getOrderId()));
        jdbcTemplate.update(
                "update order_submit_intents set admission_expires_at = ? where id = ?",
                java.sql.Timestamp.from(fixedNow.plusSeconds(3600)), pending.getId());

        freeze(fixedNow.plusMillis(10_001));
        assertConsumeDeniedNoWrite(pending, token, "PRICE_STALE");
    }

    // ------------------------------------------------------------------
    // 3. 新 K 线到达：OPEN 拒绝后重准入通过；CLOSE 仍可消费

    @Test
    void open_newFreshCandle_rejectedPriceChanged_thenReAdmissionSucceeds() throws Exception {
        Fixture f = freshWithCandle(fixedNow.minusSeconds(120), new BigDecimal("100000"));
        OrderSubmitIntent pending = pendingOpen(f);
        String token = issueAllowed(admission(pending.getOrderId()));

        // 新 K 线到达（openTime 更晚、仍在新鲜期内）：OPEN 的 gate.price 不同 -> PRICE_CHANGED
        candleRepository.saveAndFlush(new Candle(
                RealExecutionFixtureService.BTC, "BINANCE", "1h",
                fixedNow.minusSeconds(10),
                new BigDecimal("100000"), new BigDecimal("100001"), new BigDecimal("99999"),
                new BigDecimal("100000"), new BigDecimal("100"), "TEST",
                fixedNow, fixedNow));
        Instant consumeAt = fixedNow.plusSeconds(1);
        freeze(consumeAt);
        assertConsumeDeniedNoWrite(pending, token, "PRICE_CHANGED");

        // 重新准入按新 K 线签发，随后 consume 通过
        JsonNode reAdmission = admission(pending.getOrderId());
        String newToken = issueAllowed(reAdmission);
        assertThat(newToken).isNotEqualTo(token);
        freeze(consumeAt.plusSeconds(1));
        JsonNode result = consume(pending.getOrderId(), newToken);
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isTrue();
        OrderSubmitIntent after = intentRepository.findById(pending.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void close_newFreshCandle_stillConsumable_andTokenNotLaterThanFreshUntil() throws Exception {
        // 剩余 40s：签发令牌 30s <= 新鲜截止 40s
        Fixture f = closeFixture(openTimeWithRemaining(40_000), new BigDecimal("100000"));
        OrderSubmitIntent close = pendingClose(f);
        JsonNode response = admission(close.getOrderId());
        String token = issueAllowed(response);
        Instant freshUntilAtIssue = fixedNow.plusMillis(40_000);
        OrderSubmitIntent issued = intentRepository.findById(close.getId()).orElseThrow();
        assertThat(issued.getAdmissionExpiresAt()).isEqualTo(fixedNow.plusSeconds(30));
        assertThat(issued.getAdmissionExpiresAt()).isBefore(freshUntilAtIssue);

        // 新 K 线到达：CLOSE 不再要求 K 线与签发时相同，只要求实时行情仍新鲜且令牌未过期
        candleRepository.saveAndFlush(new Candle(
                RealExecutionFixtureService.BTC, "BINANCE", "1h",
                fixedNow.minusSeconds(10),
                new BigDecimal("100001"), new BigDecimal("100002"), new BigDecimal("100000"),
                new BigDecimal("100001"), new BigDecimal("100"), "TEST",
                fixedNow, fixedNow));
        freeze(fixedNow.plusSeconds(1));
        JsonNode result = consume(close.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).as(result.toString()).isTrue();
        OrderSubmitIntent after = intentRepository.findById(close.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_SENDING);
        assertThat(after.getAdmissionConsumedAt()).isNotNull();
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
    }

    @Test
    void close_remaining10s_tokenClampedAndPastFreshUntilRejected() throws Exception {
        Fixture f = closeFixture(openTimeWithRemaining(10_000), new BigDecimal("100000"));
        OrderSubmitIntent close = pendingClose(f);
        String token = issueAllowed(admission(close.getOrderId()));
        Instant freshUntil = fixedNow.plusMillis(10_000);
        OrderSubmitIntent issued = intentRepository.findById(close.getId()).orElseThrow();
        assertThat(issued.getAdmissionExpiresAt()).isEqualTo(freshUntil);

        // 延长令牌列以单独验证 CLOSE 的实时行情新鲜期校验
        jdbcTemplate.update(
                "update order_submit_intents set admission_expires_at = ? where id = ?",
                java.sql.Timestamp.from(fixedNow.plusSeconds(3600)), close.getId());
        freeze(fixedNow.plusMillis(10_001));
        assertConsumeDeniedNoWrite(close, token, "PRICE_STALE");
    }

    @Test
    void close_pastFreshUntilWithoutExtension_rejected() throws Exception {
        Fixture f = closeFixture(openTimeWithRemaining(10_000), new BigDecimal("100000"));
        OrderSubmitIntent close = pendingClose(f);
        String token = issueAllowed(admission(close.getOrderId()));
        freeze(fixedNow.plusMillis(10_001));
        int requestsBefore = DEEPCOIN.seenPaths().size();
        JsonNode result = consume(close.getOrderId(), token);
        assertThat(result.get("allowed").asBoolean()).isFalse();
        assertThat(result.get("code").asString())
                .isIn("ADMISSION_PERMIT_EXPIRED", "PRICE_STALE");
        OrderSubmitIntent after = intentRepository.findById(close.getId()).orElseThrow();
        assertThat(after.getState()).isEqualTo(OrderSubmitIntent.STATE_PENDING);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.seenPaths().size()).isEqualTo(requestsBefore);
    }

    private static long micros(Instant instant) {
        return instant.getEpochSecond() * 1_000_000L + instant.getNano() / 1000L;
    }
}
