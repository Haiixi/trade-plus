package com.tradepulse.marketdata;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.when;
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
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.marketdata.adapter.EastMoneyCnTrendAdapter;
import com.tradepulse.marketdata.adapter.EastMoneyCnTrendAdapter.FetchedTrend;
import com.tradepulse.marketdata.adapter.EastMoneyCnTrendAdapter.TrendPoint;
import com.tradepulse.marketdata.adapter.SinaCnTrendAdapter;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import tools.jackson.databind.json.JsonMapper;

@SpringBootTest
@AutoConfigureMockMvc
class CnTrendApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private JsonMapper jsonMapper;

    @MockitoBean
    private EastMoneyCnTrendAdapter eastMoneyCnTrendAdapter;

    @MockitoBean
    private SinaCnTrendAdapter sinaCnTrendAdapter;

    @Test
    void getTrend_returnsPointsAndPreClose() throws Exception {
        String instrumentId = "CN:SPOT:T" + UUID.randomUUID().toString().substring(0, 8) + ".SZ";
        Instant now = Instant.parse("2026-08-28T01:30:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        "000012.SZ",
                        "南玻A",
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));

        when(eastMoneyCnTrendAdapter.fetchTrend(eq("000012.SZ"), anyInt()))
                .thenReturn(
                        new FetchedTrend(
                                new BigDecimal("3.77"),
                                List.of(
                                        new TrendPoint(
                                                Instant.parse("2026-08-28T01:30:00Z"),
                                                new BigDecimal("3.75"),
                                                new BigDecimal("3.750"),
                                                new BigDecimal("55500")))));

        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/marketdata/cn-trend")
                                .param("instrumentId", instrumentId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.source").value("EASTMONEY_TREND"))
                .andExpect(jsonPath("$.preClose").value("3.77"))
                .andExpect(jsonPath("$.points.length()").value(1))
                .andExpect(jsonPath("$.points[0].price").value("3.75"));
    }

    @Test
    void getTrend_fallsBackToSinaWhenEastMoneyFails() throws Exception {
        String instrumentId = "CN:SPOT:T" + UUID.randomUUID().toString().substring(0, 8) + ".SZ";
        Instant now = Instant.parse("2026-08-28T01:30:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        "000012.SZ",
                        "南玻A",
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));

        when(eastMoneyCnTrendAdapter.fetchTrend(eq("000012.SZ"), anyInt()))
                .thenThrow(
                        new ApiException(
                                ErrorCode.UPSTREAM_ERROR,
                                HttpStatus.BAD_GATEWAY,
                                "East Money trend request failed: connection reset"));
        when(sinaCnTrendAdapter.fetchTrend(eq("000012.SZ"), anyInt()))
                .thenReturn(
                        new FetchedTrend(
                                new BigDecimal("3.76"),
                                List.of(
                                        new TrendPoint(
                                                Instant.parse("2026-08-28T01:30:00Z"),
                                                new BigDecimal("3.75"),
                                                new BigDecimal("3.752"),
                                                new BigDecimal("55500")))));

        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/marketdata/cn-trend")
                                .param("instrumentId", instrumentId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.source").value("SINA_TREND"))
                .andExpect(jsonPath("$.preClose").value("3.76"))
                .andExpect(jsonPath("$.points.length()").value(1))
                .andExpect(jsonPath("$.points[0].avgPrice").value("3.752"));
    }

    @Test
    void trendAdapter_parsesEastMoneyPayload() {
        EastMoneyCnTrendAdapter adapter = new EastMoneyCnTrendAdapter(null, jsonMapper);
        var trend =
                adapter.parseBody(
                        """
                        {"rc":0,"data":{"preClose":3.77,"trends":["2026-08-28 09:30,3.75,3.75,3.75,3.75,555,208125.00,3.750"]}}
                        """);
        assertThat(trend.preClose()).isEqualByComparingTo("3.77");
        assertThat(trend.points()).hasSize(1);
        assertThat(trend.points().get(0).price()).isEqualByComparingTo("3.75");
        assertThat(trend.points().get(0).volume()).isEqualByComparingTo("55500");
    }

    @Test
    void trendAdapter_assemblesSinaTrendWithCumulativeAvg() {
        SinaCnTrendAdapter adapter = new SinaCnTrendAdapter(null, jsonMapper);
        String minutes =
                """
                var _TREND_sz000012=([{"day":"2026-08-27 15:00:00","open":"3.70","high":"3.70","low":"3.70","close":"3.70","volume":"10000","amount":"37000"},{"day":"2026-08-28 09:30:00","open":"3.75","high":"3.76","low":"3.75","close":"3.75","volume":"20000","amount":"75000"},{"day":"2026-08-28 09:31:00","open":"3.76","high":"3.77","low":"3.76","close":"3.76","volume":"30000","amount":"112800"}]);
                """;
        String daily =
                """
                var _TREND_sz000012=([{"day":"2026-08-27","open":"3.65","high":"3.72","low":"3.64","close":"3.68","volume":"1000000","amount":"3680000"},{"day":"2026-08-28","open":"3.75","high":"3.77","low":"3.74","close":"3.76","volume":"500000","amount":"1880000"}]);
                """;
        var trend = adapter.assemble(minutes, daily, 1);
        // 只保留最近 1 个交易日，且 preClose 取趋势首日之前的日线收盘
        assertThat(trend.preClose()).isEqualByComparingTo("3.68");
        assertThat(trend.points()).hasSize(2);
        assertThat(trend.points().get(0).avgPrice()).isEqualByComparingTo("3.750");
        assertThat(trend.points().get(1).avgPrice()).isEqualByComparingTo("3.756");
        assertThat(trend.points().get(1).volume()).isEqualByComparingTo("30000");
    }

    private String loginAccessToken() throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"email":"%s","password":"%s"}
                                                """
                                                        .formatted(SEED_EMAIL, SEED_PASSWORD)))
                        .andExpect(status().isOk())
                        .andReturn();
        return jsonMapper
                .readTree(result.getResponse().getContentAsString())
                .path("accessToken")
                .asText();
    }
}
