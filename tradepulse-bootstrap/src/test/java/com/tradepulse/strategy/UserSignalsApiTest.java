package com.tradepulse.strategy;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.book.repo.BookRepository;
import com.tradepulse.strategy.repo.StrategyRepository;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 行情图表信号查询（GET /api/v1/signals）：只返回当前用户自己的策略 / 策略组合产生的信号，
 * 支持标的 + 周期 + 时间范围过滤、limit 夹取与 401 / 400 契约。
 *
 * <p>测试库是持久化的 Testcontainers（TC_DAEMON）：每个用例注册独立用户 / 建独立策略与组合，
 * 信号按随机标的隔离，断言只针对本次造的数据。
 */
@SpringBootTest
@AutoConfigureMockMvc
class UserSignalsApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String INTERVAL = "15m";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private BookRepository bookRepository;

    private final JsonMapper jsonMapper = JsonMapper.builder().build();

    // —— 1 & 2：自己的策略可见；其他用户的策略不可见 ——

    @Test
    void listsOnlyCurrentUsersStrategySignals() throws Exception {
        String ownerToken = loginAccessToken();
        String otherToken = registerAccessToken();
        String instrumentId = randomInstrumentId();

        String ownName = "own-strategy-" + UUID.randomUUID().toString().substring(0, 8);
        String ownStrategy = createStrategy(ownerToken, ownName);
        String otherStrategy = createStrategy(otherToken, "other-strategy");

        Instant base = Instant.now().truncatedTo(ChronoUnit.SECONDS);
        insertStrategySignal(ownStrategy, instrumentId, INTERVAL, base);
        insertStrategySignal(otherStrategy, instrumentId, INTERVAL, base.plusSeconds(60));

        MvcResult result = mockMvc.perform(get("/api/v1/signals")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken)
                        .param("instrumentId", instrumentId)
                        .param("interval", INTERVAL))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1))
                .andExpect(jsonPath("$.items[0].strategyPublicId").value(ownStrategy))
                .andExpect(jsonPath("$.items[0].bookPublicId").value(nullValue()))
                .andExpect(jsonPath("$.items[0].sourceName").value(ownName))
                // strength 沿用 SignalResponse 口径（MoneyFormats 去尾零）
                .andExpect(jsonPath("$.items[0].strength").value("0.8"))
                .andExpect(jsonPath("$.items[0].interval").value(INTERVAL))
                .andExpect(jsonPath("$.items[0].side").value("BUY"))
                .andExpect(jsonPath("$.items[0].barTime").isNotEmpty())
                .andExpect(jsonPath("$.items[0].createdAt").isNotEmpty())
                .andReturn();

        JsonNode item = jsonMapper.readTree(result.getResponse().getContentAsString()).get("items").get(0);
        assertThat(item.get("id").isNumber()).isTrue();
    }

    // —— 3：自己的组合信号可见；其他用户的组合不可见 ——

    @Test
    void listsOnlyCurrentUsersBookSignals() throws Exception {
        String ownerToken = loginAccessToken();
        String otherToken = registerAccessToken();
        String instrumentId = randomInstrumentId();

        String ownBookName = "own-book-" + UUID.randomUUID().toString().substring(0, 8);
        String ownBook = createBook(ownerToken, ownBookName);
        String otherBook = createBook(otherToken, "other-book");

        Instant base = Instant.now().truncatedTo(ChronoUnit.SECONDS);
        insertBookSignal(ownBook, instrumentId, INTERVAL, base);
        insertBookSignal(otherBook, instrumentId, INTERVAL, base.plusSeconds(60));

        mockMvc.perform(get("/api/v1/signals")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken)
                        .param("instrumentId", instrumentId)
                        .param("interval", INTERVAL))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1))
                .andExpect(jsonPath("$.items[0].bookPublicId").value(ownBook))
                .andExpect(jsonPath("$.items[0].strategyPublicId").value(nullValue()))
                .andExpect(jsonPath("$.items[0].sourceName").value(ownBookName))
                .andExpect(jsonPath("$.items[0].side").value("SELL"));
    }

    // —— 4a：按标的 + 周期过滤 ——

    @Test
    void filtersByInstrumentAndInterval() throws Exception {
        String token = loginAccessToken();
        String strategy = createStrategy(token, "filter-strategy");
        String instrumentA = randomInstrumentId();
        String instrumentB = randomInstrumentId();

        Instant base = Instant.now().truncatedTo(ChronoUnit.SECONDS);
        insertStrategySignal(strategy, instrumentA, INTERVAL, base);
        insertStrategySignal(strategy, instrumentA, "1h", base.plusSeconds(60));
        insertStrategySignal(strategy, instrumentB, INTERVAL, base.plusSeconds(120));

        mockMvc.perform(get("/api/v1/signals")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .param("instrumentId", instrumentA)
                        .param("interval", INTERVAL))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1))
                .andExpect(jsonPath("$.items[0].instrumentId").value(instrumentA))
                .andExpect(jsonPath("$.items[0].interval").value(INTERVAL));
    }

    // —— 4b：按 bar_time 闭区间过滤 + 倒序 + payload 原样返回 ——

    @Test
    void filtersByClosedTimeRangeAndReturnsPayload() throws Exception {
        String token = loginAccessToken();
        String strategy = createStrategy(token, "range-strategy");
        String instrumentId = randomInstrumentId();
        Instant base = Instant.now().truncatedTo(ChronoUnit.SECONDS).minus(3, ChronoUnit.HOURS);

        insertStrategySignal(strategy, instrumentId, INTERVAL, base);
        insertStrategySignalWithPayload(
                strategy,
                instrumentId,
                INTERVAL,
                base.plusSeconds(900),
                "{\"thesis\":{\"trigger\":{\"type\":\"CROSS\",\"anchor\":\"EMA\",\"level\":\"1.25\"},"
                        + "\"trend\":{\"exec\":\"UP\",\"htf\":\"UP\"},\"zone\":{\"type\":\"DEMAND\","
                        + "\"status\":\"ACTIVE\"}}}");
        insertStrategySignal(strategy, instrumentId, INTERVAL, base.plusSeconds(1800));

        MvcResult result = mockMvc.perform(get("/api/v1/signals")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .param("instrumentId", instrumentId)
                        .param("interval", INTERVAL)
                        .param("from", base.plusSeconds(900).toString())
                        .param("to", base.plusSeconds(1800).toString()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(2))
                .andExpect(jsonPath("$.items[1].payload.thesis.trigger.type").value("CROSS"))
                .andExpect(jsonPath("$.items[1].payload.thesis.trend.exec").value("UP"))
                .andExpect(jsonPath("$.items[1].payload.thesis.zone.status").value("ACTIVE"))
                .andReturn();

        // 闭区间：from / to 两端的信号都返回；按 bar_time 倒序
        JsonNode items = jsonMapper.readTree(result.getResponse().getContentAsString()).get("items");
        assertThat(Instant.parse(items.get(0).get("barTime").asString()))
                .isEqualTo(base.plusSeconds(1800));
        assertThat(Instant.parse(items.get(1).get("barTime").asString()))
                .isEqualTo(base.plusSeconds(900));
    }

    // —— 5：limit 超过 200 时最多返回 200 条（取最新 200 条，bar_time/id 倒序） ——

    @Test
    void capsLimitAtTwoHundred() throws Exception {
        String token = loginAccessToken();
        String strategy = createStrategy(token, "limit-strategy");
        String instrumentId = randomInstrumentId();
        Instant base = Instant.now().truncatedTo(ChronoUnit.SECONDS).minus(1, ChronoUnit.HOURS);
        Long strategyId =
                strategyRepository.findByPublicId(UUID.fromString(strategy)).orElseThrow().getId();

        List<Object[]> rows = new ArrayList<>();
        for (int i = 0; i < 205; i++) {
            rows.add(new Object[] {
                    strategyId,
                    instrumentId,
                    INTERVAL,
                    "BUY",
                    new BigDecimal("0.5"),
                    Timestamp.from(base.plusSeconds(60L * i)),
                    "signals-limit-test",
                    Timestamp.from(base.plusSeconds(60L * i))
            });
        }
        insertSignalRowsByStrategy(rows);

        MvcResult result = mockMvc.perform(get("/api/v1/signals")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .param("instrumentId", instrumentId)
                        .param("interval", INTERVAL)
                        .param("limit", "500"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(200))
                .andReturn();

        JsonNode items = jsonMapper.readTree(result.getResponse().getContentAsString()).get("items");
        // 最新一条是第 205 条（base + 204 分钟），倒序第一条 barTime 最大
        Instant newest = base.plusSeconds(60L * 204);
        assertThat(items.get(0).get("barTime").asString()).isEqualTo(newest.toString());
        Instant oldestReturned = base.plusSeconds(60L * 5);
        assertThat(items.get(items.size() - 1).get("barTime").asString())
                .isEqualTo(oldestReturned.toString());
    }

    // —— 6：未认证 401；缺少必填参数 / 时间格式非法 400 ——

    @Test
    void unauthenticatedReturns401() throws Exception {
        mockMvc.perform(get("/api/v1/signals")
                        .param("instrumentId", randomInstrumentId())
                        .param("interval", INTERVAL))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value("UNAUTHORIZED"));
    }

    @Test
    void missingRequiredParametersReturn400() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(get("/api/v1/signals")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .param("interval", INTERVAL))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));

        mockMvc.perform(get("/api/v1/signals")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .param("instrumentId", randomInstrumentId()))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    @Test
    void invalidTimeFormatReturns400() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(get("/api/v1/signals")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .param("instrumentId", randomInstrumentId())
                        .param("interval", INTERVAL)
                        .param("from", "not-a-time"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    // ------------------------------------------------------------------
    // helpers

    private static String randomInstrumentId() {
        return "BINANCE:SWAP:SIG" + UUID.randomUUID().toString().substring(0, 8).toUpperCase();
    }

    private String createStrategy(String token, String name) throws Exception {
        MvcResult created =
                mockMvc.perform(post("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"%s","assetClass":"CRYPTO","dialect":"PYTHON",
                                         "sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                                        """
                                                .formatted(name)))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(created, "publicId");
    }

    private String createBook(String token, String name) throws Exception {
        MvcResult created =
                mockMvc.perform(post("/api/v1/strategy-books")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"%s","assetClass":"CRYPTO","fusionPolicy":"PRIORITY"}
                                        """
                                                .formatted(name)))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(created, "publicId");
    }

    private void insertStrategySignal(
            String strategyPublicId, String instrumentId, String interval, Instant barTime) {
        insertStrategySignalWithPayload(strategyPublicId, instrumentId, interval, barTime, null);
    }

    private void insertStrategySignalWithPayload(
            String strategyPublicId,
            String instrumentId,
            String interval,
            Instant barTime,
            String payloadJson) {
        Long strategyId =
                strategyRepository.findByPublicId(UUID.fromString(strategyPublicId)).orElseThrow().getId();
        jdbcTemplate.update(
                "INSERT INTO signals (strategy_id, instrument_id, interval, side, strength, bar_time,"
                        + " payload, runner_id, created_at) VALUES (?, ?, ?, 'BUY', 0.8, ?,"
                        + " CAST(? AS jsonb), 'signals-api-test', NOW())",
                strategyId,
                instrumentId,
                interval,
                Timestamp.from(barTime),
                payloadJson);
    }

    private void insertBookSignal(
            String bookPublicId, String instrumentId, String interval, Instant barTime) {
        Long bookId = bookRepository.findByPublicId(UUID.fromString(bookPublicId)).orElseThrow().getId();
        jdbcTemplate.update(
                "INSERT INTO signals (book_id, instrument_id, interval, side, strength, bar_time,"
                        + " payload, runner_id, created_at) VALUES (?, ?, ?, 'SELL', 0.6, ?, NULL,"
                        + " 'signals-api-test', NOW())",
                bookId,
                instrumentId,
                interval,
                Timestamp.from(barTime));
    }

    private void insertSignalRowsByStrategy(List<Object[]> rows) {
        jdbcTemplate.batchUpdate(
                "INSERT INTO signals (strategy_id, instrument_id, interval, side, strength, bar_time,"
                        + " payload, runner_id, created_at) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?)",
                rows);
    }

    private String loginAccessToken() throws Exception {
        MvcResult result =
                mockMvc.perform(post("/api/v1/auth/login")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + SEED_EMAIL + "\",\"password\":\""
                                        + SEED_PASSWORD + "\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        return jsonField(result, "accessToken");
    }

    private String registerAccessToken() throws Exception {
        String email = "signals-it-" + UUID.randomUUID() + "@tradepulse.test";
        MvcResult result =
                mockMvc.perform(post("/api/v1/auth/register")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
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
}
