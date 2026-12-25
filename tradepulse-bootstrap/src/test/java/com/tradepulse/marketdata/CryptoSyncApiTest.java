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

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.marketdata.adapter.BinanceRestAdapter;
import com.tradepulse.marketdata.adapter.CryptoExchangeInfoClient;
import com.tradepulse.marketdata.adapter.FetchedCandle;
import com.tradepulse.marketdata.adapter.OkxRestAdapter;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;

@SpringBootTest
@AutoConfigureMockMvc
class CryptoSyncApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @MockitoBean
    private BinanceRestAdapter binanceRestAdapter;

    @MockitoBean
    private OkxRestAdapter okxRestAdapter;

    /** A08：sync 后的交易规则兜底刷新不得在测试里访问外网。 */
    @MockitoBean
    private CryptoExchangeInfoClient cryptoExchangeInfoClient;

    @Test
    void syncCrypto_binance_upsertsInstrumentAndCandles() throws Exception {
        when(binanceRestAdapter.fetchCandles(eq("BTCUSDT"), eq("1d"), anyInt(), eq("SPOT")))
                .thenReturn(
                        List.of(
                                new FetchedCandle(
                                        Instant.parse("2026-08-01T00:00:00Z"),
                                        new BigDecimal("60000"),
                                        new BigDecimal("61000"),
                                        new BigDecimal("59000"),
                                        new BigDecimal("60500"),
                                        new BigDecimal("123.45"))));

        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/marketdata/sync/crypto")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {
                                          "venue": "BINANCE",
                                          "symbol": "BTCUSDT",
                                          "interval": "1d",
                                          "limit": 10
                                        }
                                        """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.instrumentId").value("BINANCE:SPOT:BTCUSDT"))
                .andExpect(jsonPath("$.upsertedBars").value(1));

        var instrument = instrumentRepository.findByInstrumentId("BINANCE:SPOT:BTCUSDT");
        assertThat(instrument).isPresent();
        assertThat(instrument.get().getAssetClass()).isEqualTo(AssetClass.CRYPTO);
        assertThat(instrument.get().getVenue()).isEqualTo("BINANCE");

        // Shared test DBs already hold collector history for BTCUSDT, so assert on the exact
        // mocked bar instead of the full row count.
        var candle =
                candleRepository.findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
                        "BINANCE:SPOT:BTCUSDT", "BINANCE", "1d", Instant.parse("2026-08-01T00:00:00Z"));
        assertThat(candle).isPresent();
        assertThat(candle.get().getSource()).isEqualTo("BINANCE_REST");
        assertThat(candle.get().getClose()).isEqualByComparingTo("60500");
    }

    @Test
    void syncCrypto_binanceSwap_routesToFuturesSymbol() throws Exception {
        when(binanceRestAdapter.fetchCandles(eq("BTCUSDT"), eq("1h"), anyInt(), eq("SWAP")))
                .thenReturn(
                        List.of(
                                new FetchedCandle(
                                        Instant.parse("2026-08-01T00:00:00Z"),
                                        new BigDecimal("60000"),
                                        new BigDecimal("61000"),
                                        new BigDecimal("59000"),
                                        new BigDecimal("60600"),
                                        new BigDecimal("42.0"))));

        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/marketdata/sync/crypto")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {
                                          "venue": "BINANCE",
                                          "symbol": "BTC-USDT",
                                          "interval": "1h",
                                          "productType": "SWAP",
                                          "limit": 10
                                        }
                                        """))
                .andExpect(status().isOk())
                // SWAP must not land on the SPOT instrument (dashed canon kept for the collector).
                .andExpect(jsonPath("$.instrumentId").value("BINANCE:SWAP:BTC-USDT"));

        var instrument = instrumentRepository.findByInstrumentId("BINANCE:SWAP:BTC-USDT");
        assertThat(instrument).isPresent();
        assertThat(instrument.get().getProductType()).isEqualTo("SWAP");

        var candle =
                candleRepository.findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
                        "BINANCE:SWAP:BTC-USDT", "BINANCE", "1h", Instant.parse("2026-08-01T00:00:00Z"));
        assertThat(candle).isPresent();
        assertThat(candle.get().getSource()).isEqualTo("BINANCE_REST");
    }

    @Test
    void syncCrypto_okx_upsertsInstrumentAndCandles() throws Exception {
        when(okxRestAdapter.fetchCandles(eq("BTC-USDT"), eq("1w"), anyInt(), eq("SPOT")))
                .thenReturn(
                        List.of(
                                new FetchedCandle(
                                        Instant.parse("2026-07-28T00:00:00Z"),
                                        new BigDecimal("58000"),
                                        new BigDecimal("62000"),
                                        new BigDecimal("57000"),
                                        new BigDecimal("61000"),
                                        new BigDecimal("987.65"))));

        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/marketdata/sync/crypto")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {
                                          "venue": "OKX",
                                          "symbol": "BTC-USDT",
                                          "interval": "1w",
                                          "limit": 5
                                        }
                                        """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.instrumentId").value("OKX:SPOT:BTC-USDT"))
                .andExpect(jsonPath("$.upsertedBars").value(1));

        assertThat(instrumentRepository.findByInstrumentId("OKX:SPOT:BTC-USDT")).isPresent();
    }

    @Test
    void syncCrypto_interval1y_returnsValidationError() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/marketdata/sync/crypto")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {
                                          "venue": "BINANCE",
                                          "symbol": "BTCUSDT",
                                          "interval": "1y",
                                          "limit": 10
                                        }
                                        """))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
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
