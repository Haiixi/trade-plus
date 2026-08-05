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
