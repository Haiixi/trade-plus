package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import tools.jackson.databind.JsonNode;

/**
 * AC-11 回退演练：部署级开关 {@code tradepulse.chart-studies.mode=off} 时，
 * 整个图表研究入口返回 503 FEATURE_DISABLED（不可重试），
 * 而蜡烛与 v1 指标链路（正对照）完全不受影响。
 */
@SpringBootTest(properties = {
        "tradepulse.chart-studies.mode=off",
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class ChartStudiesFeatureFlagApiTest extends ChartWsTestSupport {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Test
    void chartEntryIsDisabledWhileCandlesAndV1IndicatorsStillWork() throws Exception {
        String token = loginAccessToken();

        // 图表研究入口：所有端点统一 503（含读操作），带 FEATURE_DISABLED 且不可重试
        for (String[] call : new String[][] {
            {"GET", "/api/v1/chart-studies/artifacts"},
            {"POST", "/api/v1/chart-studies/compile"},
            {"POST", "/api/v1/chart-studies/sessions"},
            {"GET", "/api/v1/chart-studies/sessions/x/snapshot"},
            {"DELETE", "/api/v1/chart-studies/sessions/x"},
        }) {
            var request = call[0].equals("GET")
                    ? get(call[1])
                    : (call[0].equals("POST") ? post(call[1]) : org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete(call[1]));
            MvcResult result = mockMvc.perform(request
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                            .contentType(MediaType.APPLICATION_JSON)
                            .content("{\"schemaVersion\":2,\"studyKind\":\"strategy\",\"language\":\"python\",\"sourceText\":\"plot(1)\"}"))
                    .andExpect(status().isServiceUnavailable())
                    .andReturn();
            JsonNode body = JSON.readTree(result.getResponse().getContentAsString());
            assertThat(body.path("code").asString()).isEqualTo("FEATURE_DISABLED");
            assertThat(body.path("retryable").asBoolean()).isFalse();
        }

        // 正对照：v1 自定义指标列表正常（图表研究开关不影响既有链路）
        mockMvc.perform(get("/api/v1/custom-indicators")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk());
        // 正对照：蜡烛历史接口正常（先落一只有 K 线的标的）
        String instrumentId = "BINANCE:SPOT:FF" + java.util.UUID.randomUUID().toString().substring(0, 8);
        var seeded = seedCryptoInstrumentAndCandles(instrumentId, 5);
        try {
            mockMvc.perform(get("/api/v1/marketdata/candles")
                            .param("instrumentId", instrumentId)
                            .param("interval", "5m")
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isOk());
        } finally {
            cleanupInstrument(instrumentId, seeded);
        }
    }

    private String loginAccessToken() throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + SEED_EMAIL + "\",\"password\":\"" + SEED_PASSWORD + "\"}"))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("accessToken").asString();
    }
}
