package com.tradepulse.marketdata;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;

@SpringBootTest
@AutoConfigureMockMvc
class InstrumentCandleApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Test
    void instruments_withoutToken_returns401() throws Exception {
        mockMvc.perform(get("/api/v1/marketdata/instruments").param("assetClass", "CN_STOCK"))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value("UNAUTHORIZED"));
    }

    @Test
    void instruments_emptyList_returns200() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        get("/api/v1/marketdata/instruments")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("assetClass", "CN_STOCK")
                                .param("q", "zzznomatch-" + UUID.randomUUID()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items").isArray())
                .andExpect(jsonPath("$.total").value(0));
    }

    @Test
    void instruments_list_includesLatestDailyCloseForEachItem() throws Exception {
        String suffix = UUID.randomUUID().toString().substring(0, 8);
        String idA = "CN:SPOT:LA" + suffix;
        String idB = "CN:SPOT:LB" + suffix;
        Instant now = Instant.parse("2026-08-01T07:00:00Z");
        instrumentRepository.save(
                new Instrument(
                        idA, AssetClass.CN_STOCK, "CN", "LA" + suffix, "Latest A", null, "CNY", "SPOT",
                        "ACTIVE", now, now));
        instrumentRepository.save(
                new Instrument(
                        idB, AssetClass.CN_STOCK, "CN", "LB" + suffix, "Latest B", null, "CNY", "SPOT",
                        "ACTIVE", now, now));
        candleRepository.save(
                new Candle(
                        idA, "CN", "1d", Instant.parse("2026-07-01T00:00:00Z"),
                        new BigDecimal("1"), new BigDecimal("1"), new BigDecimal("1"),
                        new BigDecimal("1"), new BigDecimal("1"), "CSV_IMPORT", now, now));
        candleRepository.save(
                new Candle(
                        idA, "CN", "1d", Instant.parse("2026-08-01T00:00:00Z"),
                        new BigDecimal("10"), new BigDecimal("11"), new BigDecimal("9"),
                        new BigDecimal("12.5"), new BigDecimal("100"), "CSV_IMPORT", now, now));
        candleRepository.save(
                new Candle(
                        idB, "CN", "1d", Instant.parse("2026-08-01T00:00:00Z"),
                        new BigDecimal("20"), new BigDecimal("21"), new BigDecimal("19"),
                        new BigDecimal("22"), new BigDecimal("200"), "CSV_IMPORT", now, now));

        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/marketdata/instruments")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("assetClass", "CN_STOCK")
                                .param("q", suffix))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(2))
                .andExpect(jsonPath("$.items[?(@.instrumentId=='" + idA + "')].lastPrice").value("12.5"))
                .andExpect(jsonPath("$.items[?(@.instrumentId=='" + idB + "')].lastPrice").value("22"));
    }

    @Test
    void candles_forSeededInstrument_returnsBarsAsStrings() throws Exception {
        String instrumentId = "CN:SPOT:TEST" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.parse("2026-08-01T07:00:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        "TEST",
                        "Test Stock",
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));
        candleRepository.save(
                new Candle(
                        instrumentId,
                        "CN",
                        "1d",
                        Instant.parse("2026-08-01T00:00:00Z"),
                        new BigDecimal("10.00"),
                        new BigDecimal("11.00"),
                        new BigDecimal("9.50"),
                        new BigDecimal("10.50"),
                        new BigDecimal("1000"),
                        "CSV_IMPORT",
                        now,
                        now));

        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/marketdata/candles")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[0].close").value("10.5"))
                .andExpect(jsonPath("$.items[0].volume").value("1000"))
                .andExpect(jsonPath("$.source").value("CSV_IMPORT"));
    }

    @Test
    void candles_weekly_aggregatesFromDailyWhenNoNativeWeeklyBars() throws Exception {
        String instrumentId = "CN:SPOT:TEST" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.parse("2026-08-07T07:00:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        "TESTW",
                        "Test Weekly",
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));
        // Mon–Wed same ISO week (2026-08-03 is Monday)
        candleRepository.save(
                new Candle(
                        instrumentId,
                        "CN",
                        "1d",
                        Instant.parse("2026-08-03T00:00:00Z"),
                        new BigDecimal("10.00"),
                        new BigDecimal("11.00"),
                        new BigDecimal("9.50"),
                        new BigDecimal("10.50"),
                        new BigDecimal("100"),
                        "CSV_IMPORT",
                        now,
                        now));
        candleRepository.save(
                new Candle(
                        instrumentId,
                        "CN",
                        "1d",
                        Instant.parse("2026-08-04T00:00:00Z"),
                        new BigDecimal("10.50"),
                        new BigDecimal("12.00"),
                        new BigDecimal("10.00"),
                        new BigDecimal("11.50"),
                        new BigDecimal("200"),
                        "CSV_IMPORT",
                        now,
                        now));
        candleRepository.save(
                new Candle(
                        instrumentId,
                        "CN",
                        "1d",
                        Instant.parse("2026-08-05T00:00:00Z"),
                        new BigDecimal("11.50"),
                        new BigDecimal("11.80"),
                        new BigDecimal("11.00"),
                        new BigDecimal("11.20"),
                        new BigDecimal("150"),
                        "CSV_IMPORT",
                        now,
                        now));

        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/marketdata/candles")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1w"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(1))
                .andExpect(jsonPath("$.items[0].openTime").value("2026-08-03T00:00:00Z"))
                .andExpect(jsonPath("$.items[0].open").value("10"))
                .andExpect(jsonPath("$.items[0].high").value("12"))
                .andExpect(jsonPath("$.items[0].low").value("9.5"))
                .andExpect(jsonPath("$.items[0].close").value("11.2"))
                .andExpect(jsonPath("$.items[0].volume").value("450"))
                .andExpect(jsonPath("$.items[0].interval").value("1w"));
    }

    @Test
    void candles_withToAndLimit_returnsBarsStrictlyBeforeTo() throws Exception {
        String instrumentId = "CN:SPOT:TEST" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.parse("2026-08-01T07:00:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        "TESTB",
                        "Before To",
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));
        for (int i = 1; i <= 10; i++) {
            String day = String.format("2026-01-%02d", i);
            candleRepository.save(
                    new Candle(
                            instrumentId,
                            "CN",
                            "1d",
                            Instant.parse(day + "T00:00:00Z"),
                            new BigDecimal("10"),
                            new BigDecimal("11"),
                            new BigDecimal("9"),
                            new BigDecimal(String.valueOf(i)),
                            new BigDecimal("1"),
                            "CSV_IMPORT",
                            now,
                            now));
        }

        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/marketdata/candles")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d")
                                .param("to", "2026-01-08T00:00:00Z")
                                .param("limit", "3"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(3))
                .andExpect(jsonPath("$.items[0].openTime").value("2026-01-05T00:00:00Z"))
                .andExpect(jsonPath("$.items[2].openTime").value("2026-01-07T00:00:00Z"))
                .andExpect(jsonPath("$.items[2].close").value("7"));
    }

    @Test
    void candles_daily_respectsLimitWithoutRequiringFromTo() throws Exception {
        String instrumentId = "CN:SPOT:TEST" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.parse("2026-08-01T07:00:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        "TESTL",
                        "Test Limit",
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));
        for (int i = 1; i <= 20; i++) {
            String day = String.format("2026-01-%02d", i);
            candleRepository.save(
                    new Candle(
                            instrumentId,
                            "CN",
                            "1d",
                            Instant.parse(day + "T00:00:00Z"),
                            new BigDecimal("10"),
                            new BigDecimal("11"),
                            new BigDecimal("9"),
                            new BigDecimal(String.valueOf(i)),
                            new BigDecimal("1"),
                            "CSV_IMPORT",
                            now,
                            now));
        }

        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/marketdata/candles")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d")
                                .param("limit", "5"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(5))
                .andExpect(jsonPath("$.items[0].close").value("16"))
                .andExpect(jsonPath("$.items[4].close").value("20"));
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
