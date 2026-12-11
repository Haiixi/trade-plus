package com.tradepulse.strategy;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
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
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;

/** B37：图表按标的 + 周期跨策略读取后端信号，且只返回当前用户可见策略。 */
@SpringBootTest
@AutoConfigureMockMvc
@Transactional
class ChartSignalApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private SignalRepository signalRepository;

    @Test
    void list_requiresAuthentication() throws Exception {
        mockMvc.perform(
                        get("/api/v1/signals")
                                .param("instrumentId", "IT:CHART:BTCUSDT")
                                .param("interval", "15m"))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value("UNAUTHORIZED"));
    }

    @Test
    void list_returnsOwnAndPlatformSignalsForInstrumentAndInterval() throws Exception {
        String instrumentId = "IT:CHART:" + UUID.randomUUID();
        String token = loginAccessToken();
        String strategyPublicId = createStrategy(token, "chart-signal");
        Strategy strategy =
                strategyRepository.findByPublicId(UUID.fromString(strategyPublicId)).orElseThrow();
        Signal signal = signalRepository.save(new Signal(
                strategy.getId(),
                null,
                null,
                instrumentId,
                "15m",
                "BUY",
                new BigDecimal("0.8"),
                Instant.parse("2026-01-02T03:15:00Z"),
                Map.of("thesis", "HTF demand + LTF CHoCH", "zone_id", UUID.randomUUID().toString()),
                "chart-signal-test",
                Instant.parse("2026-01-02T03:15:10Z")));
        // 同策略但不同标的/周期的信号不得混入图表。
        signalRepository.save(new Signal(
                strategy.getId(),
                null,
                null,
                instrumentId,
                "1h",
                "SELL",
                BigDecimal.ONE,
                Instant.parse("2026-01-02T04:00:00Z"),
                Map.of("thesis", "other interval"),
                "chart-signal-test",
                Instant.parse("2026-01-02T04:00:10Z")));

        mockMvc.perform(
                        get("/api/v1/signals")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "15m")
                                .param("limit", "50"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1))
                .andExpect(jsonPath("$.items[0].id").value(signal.getId()))
                .andExpect(jsonPath("$.items[0].strategyPublicId").value(strategyPublicId))
                .andExpect(jsonPath("$.items[0].instrumentId").value(instrumentId))
                .andExpect(jsonPath("$.items[0].interval").value("15m"))
                .andExpect(jsonPath("$.items[0].side").value("BUY"))
                .andExpect(jsonPath("$.items[0].payload.thesis")
                        .value("HTF demand + LTF CHoCH"));
    }

    @Test
    void list_doesNotLeakOtherUsersStrategySignals() throws Exception {
        String instrumentId = "IT:CHART:" + UUID.randomUUID();
        String ownerToken = loginAccessToken();
        String strategyPublicId = createStrategy(ownerToken, "private-chart-signal");
        Strategy strategy =
                strategyRepository.findByPublicId(UUID.fromString(strategyPublicId)).orElseThrow();
        signalRepository.save(new Signal(
                strategy.getId(),
                null,
                null,
                instrumentId,
                "15m",
                "SELL",
                BigDecimal.ONE,
                Instant.parse("2026-01-02T03:15:00Z"),
                Map.of("thesis", "private"),
                "chart-signal-test",
                Instant.now()));

        String otherToken = registerAccessToken();
        mockMvc.perform(
                        get("/api/v1/signals")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken)
                                .param("instrumentId", instrumentId)
                                .param("interval", "15m"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items").isEmpty());
    }

    @Test
    void list_rejectsBlankInstrumentOrInterval() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/signals")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", " ")
                                .param("interval", "15m"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    private String createStrategy(String token, String name) throws Exception {
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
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
        return jsonField(create, "publicId");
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
        String email = "chart-signal-it-" + UUID.randomUUID() + "@tradepulse.test";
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
}
