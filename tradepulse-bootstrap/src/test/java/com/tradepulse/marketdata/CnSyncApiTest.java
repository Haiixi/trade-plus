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
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.marketdata.adapter.EastMoneyCnKlineAdapter;
import com.tradepulse.marketdata.adapter.FetchedCandle;
import com.tradepulse.marketdata.adapter.SinaCnKlineAdapter;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.CnSymbolCodes;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import tools.jackson.databind.json.JsonMapper;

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
    private EastMoneyCnKlineAdapter eastMoneyCnKlineAdapter;

    @MockitoBean
    private SinaCnKlineAdapter sinaCnKlineAdapter;

    @Test
    void syncCn_prefersEastMoney() throws Exception {
        String instrumentId = seedInstrument("600000.SH");
        Instant openTime = Instant.parse("2026-08-28T06:50:00Z");
        when(eastMoneyCnKlineAdapter.fetchCandles(eq("600000.SH"), eq("5m"), anyInt()))
                .thenReturn(
                        List.of(
                                new FetchedCandle(
                                        openTime,
                                        new BigDecimal("9.01"),
                                        new BigDecimal("9.02"),
                                        new BigDecimal("9.00"),
                                        new BigDecimal("9.01"),
                                        new BigDecimal("1032100"))));

        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/marketdata/sync/cn")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"instrumentId":"%s","interval":"5m","limit":48}
                                        """
                                                .formatted(instrumentId)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.upsertedBars").value(1));

        var candle =
                candleRepository.findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
                        instrumentId, "CN", "5m", openTime);
        assertThat(candle).isPresent();
        assertThat(candle.get().getSource()).isEqualTo("EASTMONEY_KLINE");
        assertThat(candle.get().getVolume()).isEqualByComparingTo("1032100");
    }

    @Test
    void syncCn_fallsBackToSinaWhenEastMoneyFails() throws Exception {
        String instrumentId = seedInstrument("000001.SZ");
        Instant openTime = Instant.parse("2026-08-28T07:00:00Z");
        when(eastMoneyCnKlineAdapter.fetchCandles(eq("000001.SZ"), eq("15m"), anyInt()))
                .thenThrow(
                        new ApiException(
                                ErrorCode.UPSTREAM_ERROR, HttpStatus.BAD_GATEWAY, "em down"));
        when(sinaCnKlineAdapter.fetchCandles(eq("sz000001"), eq("15m"), anyInt()))
                .thenReturn(
                        List.of(
                                new FetchedCandle(
                                        openTime,
                                        new BigDecimal("11.64"),
                                        new BigDecimal("11.66"),
                                        new BigDecimal("11.63"),
                                        new BigDecimal("11.65"),
                                        new BigDecimal("1000"))));

        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/marketdata/sync/cn")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"instrumentId":"%s","interval":"15m"}
                                        """
                                                .formatted(instrumentId)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.upsertedBars").value(1));

        var candle =
                candleRepository.findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
                        instrumentId, "CN", "15m", openTime);
        assertThat(candle).isPresent();
        assertThat(candle.get().getSource()).isEqualTo("SINA_KLINE");
    }

    @Test
    void eastMoneyAdapter_parsesKlinesAndScalesVolume() {
        EastMoneyCnKlineAdapter adapter = new EastMoneyCnKlineAdapter(null, jsonMapper);
        var candles =
                adapter.parseBody(
                        """
                        {"rc":0,"data":{"klines":["2026-08-28 14:50,9.01,9.01,9.01,9.00,10321,9296593.00"]}}
                        """);
        assertThat(candles).hasSize(1);
        assertThat(candles.get(0).openTime()).isEqualTo(Instant.parse("2026-08-28T06:50:00Z"));
        assertThat(candles.get(0).volume()).isEqualByComparingTo("1032100");
        assertThat(CnSymbolCodes.eastMoneySecId("600000.SH")).isEqualTo("1.600000");
        assertThat(CnSymbolCodes.sinaProviderCode("000001.SZ")).isEqualTo("sz000001");
    }

    private String seedInstrument(String symbol) {
        String instrumentId =
                "CN:SPOT:TEST" + UUID.randomUUID().toString().substring(0, 8) + symbol.substring(6);
        Instant now = Instant.parse("2026-08-28T06:50:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        symbol,
                        "Test " + symbol,
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));
        return instrumentId;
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
