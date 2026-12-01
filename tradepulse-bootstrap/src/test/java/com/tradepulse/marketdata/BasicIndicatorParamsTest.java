package com.tradepulse.marketdata;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;

import tools.jackson.databind.json.JsonMapper;

/**
 * 需求 #8（HTTP 契约，需要 Postgres Testcontainers）：GET /api/v1/marketdata/indicators?params=…
 * 的动态参数计算、paramsHash 反映实际参数值与非法参数 400 校验。
 * 计算器参数化重载的纯 Java 单测见 {@link com.tradepulse.marketdata.indicator.IndicatorCalculatorParamsTest}。
 */
@SpringBootTest
@AutoConfigureMockMvc
class BasicIndicatorParamsTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    private static final JsonMapper JSON = JsonMapper.builder().build();

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    // ------------------------------------------------------------------
    // GET /api/v1/marketdata/indicators?params=… 集成

    @Test
    void indicators_withCustomParams_computesWithHashReflectingValues() throws Exception {
        String instrumentId = "CN:SPOT:PAR" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.parse("2026-08-01T07:00:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId, AssetClass.CN_STOCK, "CN", "PAR", "Basic Params Test",
                        null, "CNY", "SPOT", "ACTIVE", now, now));
        Instant base = Instant.parse("2026-07-01T00:00:00Z");
        List<Candle> candles = new ArrayList<>(30);
        for (int i = 0; i < 30; i++) {
            BigDecimal close = BigDecimal.valueOf(10 + i);
            candles.add(new Candle(
                    instrumentId, "CN", "1d", base.plusSeconds(i * 86400L),
                    close, close, close, close, new BigDecimal("1000"),
                    "CSV_IMPORT", now, now));
        }
        candleRepository.saveAll(candles);
        String token = loginAccessToken();

        try {
            // MA 自定义参数：hash 反映实际参数值；fast=7 → 首点 SMA7=13；mid=25 → 第 19 个点出现 ma10
            MvcResult result = mockMvc.perform(
                            get("/api/v1/marketdata/indicators")
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                    .param("instrumentId", instrumentId)
                                    .param("interval", "1d")
                                    .param("indicators", "MA")
                                    .param("params", "{\"MA\":{\"fast\":7,\"mid\":25,\"slow\":99}}"))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.series.MA.paramsHash").value("MA_7_25_99"))
                    .andExpect(jsonPath("$.series.MA.points.length()").value(24))
                    .andExpect(jsonPath("$.series.MA.points[0].values.ma5").value("13"))
                    .andExpect(jsonPath("$.series.MA.points[18].values.ma10").value("22"))
                    .andReturn();
            assertThat(result.getResponse().getStatus()).isEqualTo(200);

            // BOLL 自定义倍数：hash 带 mult
            mockMvc.perform(
                            get("/api/v1/marketdata/indicators")
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                    .param("instrumentId", instrumentId)
                                    .param("interval", "1d")
                                    .param("indicators", "BOLL")
                                    .param("params", "{\"BOLL\":{\"period\":20,\"mult\":2.5}}"))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.series.BOLL.paramsHash").value("BOLL_20_2.5"))
                    .andExpect(jsonPath("$.series.BOLL.points.length()").value(11));

            // 多指标混合：未传参数的 RSI 走默认（hash = 常量）
            mockMvc.perform(
                            get("/api/v1/marketdata/indicators")
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                    .param("instrumentId", instrumentId)
                                    .param("interval", "1d")
                                    .param("indicators", "RSI,MACD")
                                    .param("params", "{\"MACD\":{\"fast\":5,\"slow\":10,\"signal\":3}}"))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.series.RSI.paramsHash").value("RSI_14"))
                    .andExpect(jsonPath("$.series.MACD.paramsHash").value("MACD_5_10_3"));
        } finally {
            candleRepository.deleteAllInBatch(candles);
            instrumentRepository.findByInstrumentId(instrumentId).ifPresent(instrumentRepository::delete);
        }
    }

    @Test
    void indicators_withInvalidParams_return400Validation() throws Exception {
        String instrumentId = "CN:SPOT:PAR" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.parse("2026-08-01T07:00:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId, AssetClass.CN_STOCK, "CN", "PAR", "Basic Params Bad Test",
                        null, "CNY", "SPOT", "ACTIVE", now, now));
        Instant base = Instant.parse("2026-07-01T00:00:00Z");
        List<Candle> candles = new ArrayList<>(30);
        for (int i = 0; i < 30; i++) {
            BigDecimal close = BigDecimal.valueOf(10 + i);
            candles.add(new Candle(
                    instrumentId, "CN", "1d", base.plusSeconds(i * 86400L),
                    close, close, close, close, new BigDecimal("1000"),
                    "CSV_IMPORT", now, now));
        }
        candleRepository.saveAll(candles);
        String token = loginAccessToken();

        Map<String, String> badCases = Map.of(
                "outOfRange", "{\"MA\":{\"fast\":501,\"mid\":25,\"slow\":99}}",
                "belowRange", "{\"RSI\":{\"period\":1}}",
                "bollMultHigh", "{\"BOLL\":{\"period\":20,\"mult\":10.5}}",
                "macdFastNotBelowSlow", "{\"MACD\":{\"fast\":30,\"slow\":20,\"signal\":3}}",
                "kdjSmoothHigh", "{\"KDJ\":{\"period\":9,\"kSmooth\":101,\"dSmooth\":3}}",
                "unknownKey", "{\"MA\":{\"foo\":1}}",
                "unknownIndicator", "{\"XYZ\":{\"period\":9}}",
                "brokenJson", "not-json");

        try {
            for (Map.Entry<String, String> bad : badCases.entrySet()) {
                mockMvc.perform(
                                get("/api/v1/marketdata/indicators")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .param("instrumentId", instrumentId)
                                        .param("interval", "1d")
                                        .param("indicators", "MA,RSI,BOLL,MACD,KDJ")
                                        .param("params", bad.getValue()))
                        .andExpect(status().isBadRequest())
                        .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
            }
            // 空白 params：走默认逻辑
            mockMvc.perform(
                            get("/api/v1/marketdata/indicators")
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                    .param("instrumentId", instrumentId)
                                    .param("interval", "1d")
                                    .param("indicators", "MA")
                                    .param("params", "  "))
                    .andExpect(status().isOk())
                    .andExpect(jsonPath("$.series.MA.paramsHash").value("MA_5_10_20"));
        } finally {
            candleRepository.deleteAllInBatch(candles);
            instrumentRepository.findByInstrumentId(instrumentId).ifPresent(instrumentRepository::delete);
        }
    }

    // ------------------------------------------------------------------
    // helpers

    private String loginAccessToken() throws Exception {
        MvcResult result =
                mockMvc.perform(
                                org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                                        .post("/api/v1/auth/login")
                                        .contentType(org.springframework.http.MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\"" + SEED_EMAIL
                                                        + "\",\"password\":\"" + SEED_PASSWORD + "\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("accessToken").asString();
    }
}
