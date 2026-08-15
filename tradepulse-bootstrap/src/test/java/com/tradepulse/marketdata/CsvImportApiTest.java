package com.tradepulse.marketdata;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.multipart;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.time.Instant;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.core.io.ClassPathResource;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.CategoryRepository;
import com.tradepulse.marketdata.repo.InstrumentCategoryRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;

@SpringBootTest
@AutoConfigureMockMvc
class CsvImportApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private CategoryRepository categoryRepository;

    @Autowired
    private InstrumentCategoryRepository instrumentCategoryRepository;

    @Test
    void importCsv_validFiles_upsertsAllCounts() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        multipart("/api/v1/marketdata/import/csv")
                                .file(classpathCsv("instruments", "csv/instruments.csv"))
                                .file(classpathCsv("candles", "csv/candles.csv"))
                                .file(classpathCsv("categories", "csv/categories.csv"))
                                .file(classpathCsv("memberships", "csv/memberships.csv"))
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.instrumentsUpserted").value(2))
                .andExpect(jsonPath("$.candlesUpserted").value(2))
                .andExpect(jsonPath("$.categoriesUpserted").value(1))
                .andExpect(jsonPath("$.membershipsUpserted").value(1));

        assertThat(instrumentRepository.findByInstrumentId("CN:SPOT:600519.SH")).isPresent();
        assertThat(instrumentRepository.findByInstrumentId("CN:SPOT:000001.SZ")).isPresent();
        assertThat(candleRepository.findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
                        "CN:SPOT:600519.SH",
                        "CN",
                        "1d",
                        Instant.parse("2026-08-01T00:00:00Z")))
                .isPresent();
        assertThat(categoryRepository.findByCategoryId("SYS:CN_STOCK:baijiu")).isPresent();
        assertThat(
                        instrumentCategoryRepository.existsByCategoryIdAndInstrumentId(
                                "SYS:CN_STOCK:baijiu", "CN:SPOT:600519.SH"))
                .isTrue();
    }

    @Test
    void importCsv_badRow_rollsBackAndReturnsValidationErrorWithLine() throws Exception {
        String token = loginAccessToken();
        String badInstrumentId = "CN:SPOT:999999.SH";

        mockMvc.perform(
                        multipart("/api/v1/marketdata/import/csv")
                                .file(classpathCsv("instruments", "csv/instruments_bad_row.csv"))
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value(org.hamcrest.Matchers.containsString("line 3")));

        assertThat(instrumentRepository.findByInstrumentId(badInstrumentId)).isEmpty();
    }

    @Test
    void importCsv_noParts_returnsValidationError() throws Exception {
        String token = loginAccessToken();
        MockMultipartFile empty =
                new MockMultipartFile(
                        "instruments",
                        "empty.csv",
                        "text/csv",
                        new byte[0]);

        mockMvc.perform(
                        multipart("/api/v1/marketdata/import/csv")
                                .file(empty)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    @Test
    void importCsv_userCategory_rejected() throws Exception {
        String token = loginAccessToken();
        String csv =
                """
                category_id,scope,asset_class,name,slug,description,sort_order
                USR:1:theme,USER,CN_STOCK,Theme,theme,desc,1
                """;
        MockMultipartFile categories =
                new MockMultipartFile(
                        "categories",
                        "categories.csv",
                        "text/csv",
                        csv.getBytes(StandardCharsets.UTF_8));

        mockMvc.perform(
                        multipart("/api/v1/marketdata/import/csv")
                                .file(categories)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value(org.hamcrest.Matchers.containsString("SYSTEM")));
    }

    private static MockMultipartFile classpathCsv(String partName, String classpath) throws Exception {
        ClassPathResource resource = new ClassPathResource(classpath);
        try (InputStream in = resource.getInputStream()) {
            return new MockMultipartFile(partName, resource.getFilename(), "text/csv", in);
        }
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
