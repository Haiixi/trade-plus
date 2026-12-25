package com.tradepulse.platform;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Instant;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.indicator.domain.CustomIndicator;
import com.tradepulse.indicator.repo.CustomIndicatorRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;

/**
 * 删除类接口守卫（需求 C.6）：对 strategy-subscriptions / custom-indicators / paper accounts
 * 三个删除端点各覆盖越权（按现有实现语义断言 403/404）、未知 id 404、非法 UUID 400、
 * 重复删除 404 而非 500。平台自定义指标删除 403 已由 PlatformBuiltinsApiTest 覆盖，不重复。
 */
@SpringBootTest
@AutoConfigureMockMvc
class DeleteEndpointsGuardApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String INSTRUMENT_ID = "CN:SPOT:000001.SZ";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private CustomIndicatorRepository indicatorRepository;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @BeforeEach
    void ensureInstrument() {
        if (instrumentRepository.findByInstrumentId(INSTRUMENT_ID).isEmpty()) {
            Instant now = Instant.now();
            instrumentRepository.save(
                    new Instrument(
                            INSTRUMENT_ID,
                            AssetClass.CN_STOCK,
                            "CN",
                            "000001.SZ",
                            "Ping An Bank",
                            null,
                            "CNY",
                            "SPOT",
                            "ACTIVE",
                            now,
                            now));
        }
    }

    // ------------------------------------------------------------------
    // DELETE /api/v1/strategy-subscriptions/{id}

    @Test
    void deleteSubscription_foreign403_unknown404_invalid404_repeat404() throws Exception {
        String token = loginAccessToken();
        String otherToken = registerAccessToken("sub-guard");
        String strategyPid = createStrategy(token);
        String subPid = createSubscription(token, strategyPid);

        // 他人订阅：实现语义为 403 FORBIDDEN
        mockMvc.perform(
                        delete("/api/v1/strategy-subscriptions/" + subPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isForbidden());
        // 未知 id → 404
        mockMvc.perform(
                        delete("/api/v1/strategy-subscriptions/" + UUID.randomUUID())
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
        // 非法 UUID：parsePublicId 按 NOT_FOUND 处理（既有语义）
        mockMvc.perform(
                        delete("/api/v1/strategy-subscriptions/not-a-uuid")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
        // 属主删除 → 204；重复删除 → 404 而非 500
        mockMvc.perform(
                        delete("/api/v1/strategy-subscriptions/" + subPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
        mockMvc.perform(
                        delete("/api/v1/strategy-subscriptions/" + subPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
    }

    // ------------------------------------------------------------------
    // DELETE /api/v1/custom-indicators/{id}

    @Test
    void deleteCustomIndicator_foreign404_unknown404_invalid400_repeat404() throws Exception {
        String token = loginAccessToken();
        String otherToken = registerAccessToken("ind-guard");
        String ownerEmail = "ind-guard-owner-" + ownerMarker() + "@tradepulse.test";
        String ownerToken = registerAndLoginByEmail(ownerEmail);

        // 直接落库一个他人指标（避免依赖 Python worker 校验通道）
        Long ownerId = jdbcTemplate.queryForObject(
                "SELECT id FROM users WHERE email = ?", Long.class, ownerEmail);
        CustomIndicator foreign = new CustomIndicator(
                UUID.randomUUID(),
                ownerId,
                "guard-foreign-indicator",
                "guard fixture",
                false,
                1,
                List.of(),
                List.of(),
                "def compute(ctx):\n    return []\n",
                "ACTIVE",
                null,
                "PRIVATE",
                Instant.now(),
                Instant.now());
        foreign = indicatorRepository.save(foreign);

        // 他人指标：实现语义为 404（查不到属主行且非平台行）
        mockMvc.perform(
                        delete("/api/v1/custom-indicators/" + foreign.getPublicId())
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isNotFound());
        // 未知 id → 404
        mockMvc.perform(
                        delete("/api/v1/custom-indicators/" + UUID.randomUUID())
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
        // 非法 UUID：路径变量 UUID 转换失败 → 400
        mockMvc.perform(
                        delete("/api/v1/custom-indicators/not-a-uuid")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isBadRequest());
        // 属主删除 → 204；重复删除 → 404 而非 500
        mockMvc.perform(
                        delete("/api/v1/custom-indicators/" + foreign.getPublicId())
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken))
                .andExpect(status().isNoContent());
        mockMvc.perform(
                        delete("/api/v1/custom-indicators/" + foreign.getPublicId())
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken))
                .andExpect(status().isNotFound());
    }

    // ------------------------------------------------------------------
    // DELETE /api/v1/paper/accounts/{id}

    @Test
    void deletePaperAccount_foreign404_unknown404_invalid400_repeat404() throws Exception {
        String token = loginAccessToken();
        String otherToken = registerAccessToken("acct-guard");
        String accountPid = createPaperAccount(token);

        // 他人账户：findByPublicIdAndUserId 查不到 → 404
        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isNotFound());
        // 未知 id → 404
        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + UUID.randomUUID())
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
        // 非法 UUID：parseUuid 校验错误 → 400
        mockMvc.perform(
                        delete("/api/v1/paper/accounts/not-a-uuid")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isBadRequest());
        // 属主删除 → 204；重复删除 → 404 而非 500
        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
    }

    // ------------------------------------------------------------------
    // helpers

    private static String ownerMarker() {
        // 每次运行造独立属主，避免复用历史数据
        return UUID.randomUUID().toString().substring(0, 8);
    }

    /** 注册并登录指定邮箱（供落库夹具同时拿到 token 与 users.id）。 */
    private String registerAndLoginByEmail(String email) throws Exception {
        mockMvc.perform(
                        post("/api/v1/auth/register")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
                .andExpect(status().isCreated());
        MvcResult login =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        return jsonField(login, "accessToken");
    }

    private String createStrategy(String token) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"guard-strategy-%s","assetClass":"CN_STOCK",
                                                 "dialect":"PYTHON",
                                                 "sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                                                """
                                                        .formatted(System.nanoTime())))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(created, "publicId");
    }

    private String createSubscription(String token, String strategyPid) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/strategy-subscriptions")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"strategyPublicId":"%s","instrumentId":"%s","interval":"1d"}
                                                """
                                                        .formatted(strategyPid, INSTRUMENT_ID)))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(created, "publicId");
    }

    private String createPaperAccount(String token) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/paper/accounts")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"assetClass":"CN_STOCK","cash":"10000"}
                                                """))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(created, "publicId");
    }

    private String loginAccessToken() throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\"" + SEED_EMAIL
                                                        + "\",\"password\":\"" + SEED_PASSWORD + "\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        return jsonField(result, "accessToken");
    }

    /** 注册独立用户并登录；前缀用于给注册邮箱打标签（用户本身不复用）。 */
    private String registerAccessToken(String tag) throws Exception {
        String email = tag + "-" + UUID.randomUUID() + "@tradepulse.test";
        mockMvc.perform(
                        post("/api/v1/auth/register")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
                .andExpect(status().isCreated());
        MvcResult login =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        return jsonField(login, "accessToken");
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
