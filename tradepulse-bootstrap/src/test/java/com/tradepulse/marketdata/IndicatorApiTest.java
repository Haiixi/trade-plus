package com.tradepulse.marketdata;

import static org.assertj.core.api.Assertions.assertThat;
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
import com.tradepulse.marketdata.indicator.IndicatorParams;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.IndicatorSeriesRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;

@SpringBootTest
@AutoConfigureMockMvc
class IndicatorApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private IndicatorSeriesRepository indicatorSeriesRepository;

    @Test
    void indicators_seededCandles_returnsMaPoints_withoutFullHistoryPersist() throws Exception {
        String instrumentId = "CN:SPOT:IND" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.parse("2026-08-01T07:00:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        "IND",
                        "Indicator Test",
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));

        Instant base = Instant.parse("2026-07-01T00:00:00Z");
        for (int i = 0; i < 10; i++) {
            BigDecimal close = BigDecimal.valueOf(10 + i);
            candleRepository.save(
                    new Candle(
                            instrumentId,
                            "CN",
                            "1d",
                            base.plusSeconds(i * 86400L),
                            close,
                            close,
                            close,
                            close,
                            new BigDecimal("1000"),
                            "CSV_IMPORT",
                            now,
                            now));
        }

        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/marketdata/indicators")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d")
                                .param("indicators", "MA"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.instrumentId").value(instrumentId))
                .andExpect(jsonPath("$.interval").value("1d"))
                .andExpect(jsonPath("$.series.MA.paramsHash").value(IndicatorParams.MA_5_10_20))
                .andExpect(jsonPath("$.series.MA.points").isArray())
                .andExpect(jsonPath("$.series.MA.points.length()").value(6))
                .andExpect(jsonPath("$.series.MA.points[0].values.ma5").value("12"))
                .andExpect(jsonPath("$.series.MA.points[5].values.ma10").value("14.5"));

        // GET path must not materialize full indicator_series (that made analysis page slow).
        long cached =
                indicatorSeriesRepository
                        .findByInstrumentIdAndBarIntervalAndIndicatorAndParamsHashOrderByOpenTimeAsc(
                                instrumentId, "1d", "MA", IndicatorParams.MA_5_10_20)
                        .size();
        assertThat(cached).isZero();

        mockMvc.perform(
                        get("/api/v1/marketdata/indicators")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d")
                                .param("indicators", "MA"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.series.MA.points.length()").value(6));
    }

    @Test
    void indicators_withManyCandles_respectsLimitAndDoesNotPersistThousands() throws Exception {
        String instrumentId = "CN:SPOT:IND" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.parse("2026-08-01T07:00:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        "BIG",
                        "Big History",
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));

        Instant base = Instant.parse("2020-01-01T00:00:00Z");
        for (int i = 0; i < 400; i++) {
            BigDecimal close = BigDecimal.valueOf(10 + (i % 50));
            candleRepository.save(
                    new Candle(
                            instrumentId,
                            "CN",
                            "1d",
                            base.plusSeconds(i * 86400L),
                            close,
                            close,
                            close,
                            close,
                            new BigDecimal("1000"),
                            "CSV_IMPORT",
                            now,
                            now));
        }

        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/marketdata/indicators")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", instrumentId)
                                .param("interval", "1d")
                                .param("indicators", "MA,MACD")
                                .param("limit", "50"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.series.MA.points.length()").value(50))
                .andExpect(jsonPath("$.series.MACD.points.length()").value(50));

        long cachedMa =
                indicatorSeriesRepository
                        .findByInstrumentIdAndBarIntervalAndIndicatorAndParamsHashOrderByOpenTimeAsc(
                                instrumentId, "1d", "MA", IndicatorParams.MA_5_10_20)
                        .size();
        long cachedMacd =
                indicatorSeriesRepository
                        .findByInstrumentIdAndBarIntervalAndIndicatorAndParamsHashOrderByOpenTimeAsc(
                                instrumentId, "1d", "MACD", IndicatorParams.MACD_12_26_9)
                        .size();
        assertThat(cachedMa).isZero();
        assertThat(cachedMacd).isZero();
    }

    @Test
    void indicators_unknownInstrument_returns404() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/marketdata/indicators")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", "CN:SPOT:DOESNOTEXIST")
                                .param("interval", "1d")
                                .param("indicators", "MA"))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("NOT_FOUND"));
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
