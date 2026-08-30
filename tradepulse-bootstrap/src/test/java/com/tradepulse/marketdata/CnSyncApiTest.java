package com.tradepulse.marketdata;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.when;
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
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import tools.jackson.databind.json.JsonMapper;
import com.tradepulse.marketdata.adapter.FetchedCandle;
import com.tradepulse.marketdata.adapter.SinaCnKlineAdapter;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;

@SpringBootTest
@AutoConfigureMockMvc
class CnSyncApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private JsonMapper jsonMapper;

    @MockitoBean
    private SinaCnKlineAdapter sinaCnKlineAdapter;

    @Test
    void syncCn_5m_upsertsCandles() throws Exception {
        String instrumentId = "CN:SPOT:TEST" + UUID.randomUUID().toString().substring(0, 8) + ".SH";
        Instant now = Instant.parse("2026-08-28T06:50:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        "600000.SH",
                        "Test SH",
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));

        Instant openTime = Instant.parse("2026-08-28T06:50:00Z"); // 14:50 Shanghai
        when(sinaCnKlineAdapter.fetchCandles(eq("sh600000"), eq("5m"), anyInt()))
                .thenReturn(
                        List.of(
                                new FetchedCandle(
                                        openTime,
                                        new BigDecimal("9.01"),
                                        new BigDecimal("9.02"),
                                        new BigDecimal("9.00"),
                                        new BigDecimal("9.01"),
                                        new BigDecimal("1000"))));

        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/marketdata/sync/cn")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {
                                          "instrumentId": "%s",
                                          "interval": "5m",
                                          "limit": 48
                                        }
                                        """
                                                .formatted(instrumentId)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.instrumentId").value(instrumentId))
                .andExpect(jsonPath("$.upsertedBars").value(1));

        var candle =
                candleRepository.findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
                        instrumentId, "CN", "5m", openTime);
        assertThat(candle).isPresent();
        assertThat(candle.get().getSource()).isEqualTo("SINA_KLINE");
        assertThat(candle.get().getClose()).isEqualByComparingTo("9.01");
    }

    @Test
    void sinaAdapter_parsesJsonpShanghaiTimes() {
        SinaCnKlineAdapter adapter = new SinaCnKlineAdapter(null, jsonMapper);
        var candles =
                adapter.parseJsonp(
                        """
                        /*x*/
                        var _KLC_sh600000=([{"day":"2026-08-28 14:50:00","open":"9.010","high":"9.010","low":"9.000","close":"9.010","volume":"1034000"}]);
                        """);
        assertThat(candles).hasSize(1);
        assertThat(candles.get(0).openTime()).isEqualTo(Instant.parse("2026-08-28T06:50:00Z"));
        assertThat(SinaCnKlineAdapter.providerCode("000001.SZ")).isEqualTo("sz000001");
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
