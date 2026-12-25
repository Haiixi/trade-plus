package com.tradepulse.zone.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.util.UUID;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.zone.repo.ZoneRepository;

/** B10：内部区域落库（令牌/幂等/单调状态）+ 查询 API。 */
@SpringBootTest(properties = "tradepulse.internal-token=internal-evaluate-test-token")
@AutoConfigureMockMvc
class ZoneApiTest {

    private static final String TOKEN = "internal-evaluate-test-token";
    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String INSTRUMENT_ID = "BINANCE:SPOT:BTCUSDT";
    private static final String INTERVAL = "5m";
    private static final String ANCHOR = "2026-01-01T00:05:00Z";
    /** Python uuid.uuid5(NAMESPACE_URL, 'tradepulse:zone:...') 的已知输出（跨语言对齐）。 */
    private static final String EXPECTED_PUBLIC_ID = "04dc1324-9008-52c1-a763-3b6c477293a3";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private ZoneRepository zoneRepository;

    @AfterEach
    void cleanUp() {
        zoneRepository.deleteAll(zoneRepository
                .search(INSTRUMENT_ID, INTERVAL, null, null, null, PageRequest.of(0, 200))
                .getContent());
    }

    @Test
    void ingest_withoutToken_returns401() throws Exception {
        mockMvc.perform(
                        post("/internal/v1/zones/ingest")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body("ACTIVE")))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.code").value("UNAUTHORIZED"));
    }

    @Test
    void ingest_isIdempotentDeterministicAndMonotonic() throws Exception {
        mockMvc.perform(
                        post("/internal/v1/zones/ingest")
                                .header(InternalZoneController.TOKEN_HEADER, TOKEN)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body("ACTIVE")))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.created").value(1))
                .andExpect(jsonPath("$.updated").value(0));

        var stored = zoneRepository
                .findByPublicId(UUID.fromString(EXPECTED_PUBLIC_ID))
                .orElseThrow();
        assertThat(stored.getPublicId()).isEqualTo(UUID.fromString(EXPECTED_PUBLIC_ID));

        // 同一自然键再次落库：不新建，public_id 稳定。
        mockMvc.perform(
                        post("/internal/v1/zones/ingest")
                                .header(InternalZoneController.TOKEN_HEADER, TOKEN)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body("MITIGATED")))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.created").value(0))
                .andExpect(jsonPath("$.updated").value(1));
        assertThat(zoneRepository.findByPublicId(UUID.fromString(EXPECTED_PUBLIC_ID))
                .orElseThrow().getStatus()).isEqualTo("MITIGATED");

        // 状态只能前进：重放旧快照 ACTIVE 不得把 MITIGATED 打回。
        mockMvc.perform(
                        post("/internal/v1/zones/ingest")
                                .header(InternalZoneController.TOKEN_HEADER, TOKEN)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body("ACTIVE")))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.updated").value(1));
        assertThat(zoneRepository.findByPublicId(UUID.fromString(EXPECTED_PUBLIC_ID))
                .orElseThrow().getStatus()).isEqualTo("MITIGATED");

        String token = loginAccessToken();
        mockMvc.perform(
                        get("/api/v1/zones")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("instrumentId", INSTRUMENT_ID)
                                .param("interval", INTERVAL)
                                .param("status", "MITIGATED")
                                .param("direction", "BULL"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(1))
                .andExpect(jsonPath("$.items[0].publicId").value(EXPECTED_PUBLIC_ID))
                .andExpect(jsonPath("$.items[0].zoneType").value("ORDER_BLOCK"))
                .andExpect(jsonPath("$.items[0].top").value("105.5"))
                .andExpect(jsonPath("$.items[0].bottom").value("100.25"));

        mockMvc.perform(
                        get("/api/v1/zones/{publicId}", EXPECTED_PUBLIC_ID)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.publicId").value(EXPECTED_PUBLIC_ID))
                .andExpect(jsonPath("$.status").value("MITIGATED"))
                .andExpect(jsonPath("$.anchorTime").value(ANCHOR));
    }

    @Test
    void ingest_invalidGeometry_returns400() throws Exception {
        mockMvc.perform(
                        post("/internal/v1/zones/ingest")
                                .header(InternalZoneController.TOKEN_HEADER, TOKEN)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(body("ACTIVE").replace("\"top\": \"105.5\"", "\"top\": \"99\"")))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
        assertThat(zoneRepository.findByPublicId(UUID.fromString(EXPECTED_PUBLIC_ID))).isEmpty();
    }

    private String loginAccessToken() throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/auth/login")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + SEED_EMAIL + "\",\"password\":\"" + SEED_PASSWORD + "\"}"))
                .andExpect(status().isOk())
                .andReturn();
        String json = result.getResponse().getContentAsString();
        String needle = "\"accessToken\":\"";
        int start = json.indexOf(needle) + needle.length();
        return json.substring(start, json.indexOf('"', start));
    }

    private static String body(String status) {
        return """
                {
                  "instrumentId": "BINANCE:SPOT:BTCUSDT",
                  "interval": "5m",
                  "source": "SMC",
                  "zones": [{
                    "zoneType": "ORDER_BLOCK",
                    "direction": "BULL",
                    "top": "105.5",
                    "bottom": "100.25",
                    "anchorTime": "2026-01-01T00:05:00Z",
                    "confirmedAt": "2026-01-01T00:15:00Z",
                    "status": "%s",
                    "strength": "0.8",
                    "meta": {"eventKind": "bos"},
                    "anchorIndex": 3,
                    "confirmIndex": 5,
                    "expiresAt": "2026-01-01T12:15:00Z"
                  }]
                }
                """.formatted(status);
    }
}
