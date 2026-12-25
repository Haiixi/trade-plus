package com.tradepulse.strategy;

import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.hasItem;
import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Instant;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;

@SpringBootTest
@AutoConfigureMockMvc
class StrategyApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String INSTRUMENT_ID = "CN:SPOT:000001.SZ";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private StrategyRepository strategyRepository;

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

    @Test
    void create_pineLike_returnsErrorAndFailedTranspile() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"x","assetClass":"CN_STOCK","dialect":"PINE_LIKE","sourceText":"//@version=5"}
                                        """))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("ERROR"))
                .andExpect(jsonPath("$.instrumentId").value(nullValue()))
                .andExpect(jsonPath("$.interval").value(nullValue()))
                .andExpect(jsonPath("$.subscriptions").isEmpty())
                .andExpect(jsonPath("$.latestVersion.transpileStatus").value("FAILED"))
                .andExpect(jsonPath("$.latestVersion.transpileError").value(containsString("unsupported")))
                .andExpect(jsonPath("$.latestVersion.sourceText").value("//@version=5"));
    }

    @Test
    void create_pineScriptSubset_returnsActive() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"pine-ok","assetClass":"CN_STOCK","dialect":"PINE_SCRIPT",
                                         "sourceText":"//@version=5\\nfast=ta.sma(close,10)\\nslow=ta.sma(close,30)\\nta.crossover(fast,slow)\\nta.crossunder(fast,slow)\\n"}
                                        """))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.latestVersion.transpileStatus").value("OK"))
                .andExpect(jsonPath("$.latestVersion.executableSource").value(containsString("def on_bar")));
    }

    @Test
    void create_aiscript_returnsActive() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"ai-ok","assetClass":"CN_STOCK","dialect":"AISCRIPT",
                                         "sourceText":"{\\"kind\\":\\"sma_cross\\",\\"fast\\":10,\\"slow\\":30}"}
                                        """))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.latestVersion.transpileStatus").value("OK"))
                .andExpect(jsonPath("$.latestVersion.executableSource").value(containsString("def on_bar")));
    }

    @Test
    void create_withoutInstrument_returnsActive() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"lib-ok","assetClass":"CN_STOCK","dialect":"PYTHON",
                                         "sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                                        """))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.instrumentId").value(nullValue()))
                .andExpect(jsonPath("$.interval").value(nullValue()))
                .andExpect(jsonPath("$.subscriptions").isArray())
                .andExpect(jsonPath("$.subscriptions").isEmpty());
    }

    @Test
    void create_pythonValid_returnsActive() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"py-ok","assetClass":"CN_STOCK","dialect":"PYTHON",
                                         "sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                                        """))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.instrumentId").value(nullValue()))
                .andExpect(jsonPath("$.interval").value(nullValue()))
                .andExpect(jsonPath("$.name").value("py-ok"))
                .andExpect(jsonPath("$.latestVersion.dialect").value("PYTHON"))
                .andExpect(jsonPath("$.latestVersion.transpileStatus").value("OK"))
                .andExpect(jsonPath("$.latestVersion.sourceText").exists())
                .andExpect(jsonPath("$.errorCount").value(0))
                .andExpect(jsonPath("$.lastError").value(nullValue()));
    }

    @Test
    void create_pythonSyntaxError_returnsError() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"py-bad","assetClass":"CN_STOCK","dialect":"PYTHON","sourceText":"def on_bar(ctx:\\n"}
                                        """))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("ERROR"))
                .andExpect(jsonPath("$.latestVersion.transpileStatus").value("FAILED"))
                .andExpect(jsonPath("$.lastError").isNotEmpty());
    }

    @Test
    void listAndGetDetail_succeed() throws Exception {
        String token = loginAccessToken();
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(pythonBody("list-detail-" + UUID.randomUUID().toString().substring(0, 8))))
                        .andExpect(status().isCreated())
                        .andReturn();
        String publicId = jsonField(create, "publicId");

        mockMvc.perform(
                        get("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.publicId=='" + publicId + "')]").exists())
                .andExpect(
                        jsonPath("$.items[?(@.publicId=='" + publicId + "')].latestVersion.sourceText")
                                .doesNotExist())
                // 无阶梯状态行的策略默认 L0（需求 §6.2）
                .andExpect(jsonPath("$.items[?(@.publicId=='" + publicId + "')].ladderLevel",
                        hasItem("L0")));

        mockMvc.perform(
                        get("/api/v1/strategies/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.publicId").value(publicId))
                .andExpect(jsonPath("$.ladderLevel").value("L0"))
                .andExpect(jsonPath("$.latestVersion.sourceText").exists());
    }

    @Test
    void pauseAndResume_succeed() throws Exception {
        String token = loginAccessToken();
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(pythonBody("pause-resume")))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.status").value("ACTIVE"))
                        .andReturn();
        String publicId = jsonField(create, "publicId");

        mockMvc.perform(
                        post("/api/v1/strategies/" + publicId + "/pause")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("PAUSED"));

        mockMvc.perform(
                        post("/api/v1/strategies/" + publicId + "/pause")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("CONFLICT"));

        mockMvc.perform(
                        post("/api/v1/strategies/" + publicId + "/resume")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.errorCount").value(0));

        mockMvc.perform(
                        post("/api/v1/strategies/" + publicId + "/resume")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("CONFLICT"));
    }

    @Test
    void resume_fromError_clearsLastError() throws Exception {
        String token = loginAccessToken();
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(pythonBody("err-resume")))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.status").value("ACTIVE"))
                        .andReturn();
        String publicId = jsonField(create, "publicId");

        Strategy strategy =
                strategyRepository
                        .findByPublicId(UUID.fromString(publicId))
                        .orElseThrow();
        strategy.setStatus("ERROR");
        strategy.setErrorCount(5);
        strategy.setLastError("forced for test");
        strategy.setUpdatedAt(Instant.now());
        strategyRepository.save(strategy);

        mockMvc.perform(
                        post("/api/v1/strategies/" + publicId + "/resume")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.errorCount").value(0))
                .andExpect(jsonPath("$.lastError").value(nullValue()));
    }

    @Test
    void resume_pineLikeError_returns409() throws Exception {
        String token = loginAccessToken();
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"pine-resume","assetClass":"CN_STOCK","dialect":"PINE_LIKE","sourceText":"//@version=5"}
                                                """))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.status").value("ERROR"))
                        .andReturn();
        String publicId = jsonField(create, "publicId");

        mockMvc.perform(
                        post("/api/v1/strategies/" + publicId + "/resume")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("CONFLICT"));
    }

    @Test
    void getDetail_otherUsersStrategy_returns403() throws Exception {
        String ownerToken = loginAccessToken();
        String otherToken = registerAccessToken();
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(pythonBody("private-strat")))
                        .andExpect(status().isCreated())
                        .andReturn();
        String publicId = jsonField(create, "publicId");

        mockMvc.perform(
                        get("/api/v1/strategies/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.code").value("FORBIDDEN"));

        mockMvc.perform(
                        get("/api/v1/strategies/" + publicId + "/signals")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.code").value("FORBIDDEN"));
    }

    @Test
    void addVersion_otherUsersStrategy_returns403() throws Exception {
        String ownerToken = loginAccessToken();
        String otherToken = registerAccessToken();
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(pythonBody("private-ver")))
                        .andExpect(status().isCreated())
                        .andReturn();
        String publicId = jsonField(create, "publicId");

        mockMvc.perform(
                        post("/api/v1/strategies/" + publicId + "/versions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"sourceText":"def on_bar(ctx):\\n    return {'side': 'BUY'}\\n"}
                                        """))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.code").value("FORBIDDEN"));
    }

    @Test
    void addVersion_pythonOk_incrementsVersionAndStaysActive() throws Exception {
        String token = loginAccessToken();
        String id = createPythonActive(token, "ver-ok");
        mockMvc.perform(
                        post("/api/v1/strategies/" + id + "/versions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"sourceText":"def on_bar(ctx):\\n    return {'side': 'BUY'}\\n"}
                                        """))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.latestVersion.versionNo").value(2))
                .andExpect(jsonPath("$.latestVersion.transpileStatus").value("OK"));
    }

    @Test
    void addVersion_syntaxError_setsError() throws Exception {
        String token = loginAccessToken();
        String id = createPythonActive(token, "ver-bad");
        mockMvc.perform(
                        post("/api/v1/strategies/" + id + "/versions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"sourceText\":\"def on_bar(ctx:\\n\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("ERROR"))
                .andExpect(jsonPath("$.latestVersion.versionNo").value(2))
                .andExpect(jsonPath("$.latestVersion.transpileStatus").value("FAILED"));
    }

    @Test
    void addVersion_afterError_recoversToActive() throws Exception {
        String token = loginAccessToken();
        String id = createPythonActive(token, "ver-recover");
        mockMvc.perform(
                        post("/api/v1/strategies/" + id + "/versions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"sourceText\":\"def on_bar(ctx:\\n\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("ERROR"))
                .andExpect(jsonPath("$.latestVersion.versionNo").value(2))
                .andExpect(jsonPath("$.latestVersion.transpileStatus").value("FAILED"));

        mockMvc.perform(
                        post("/api/v1/strategies/" + id + "/versions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                                        """))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.latestVersion.versionNo").value(3))
                .andExpect(jsonPath("$.latestVersion.transpileStatus").value("OK"))
                .andExpect(jsonPath("$.errorCount").value(0))
                .andExpect(jsonPath("$.lastError").value(nullValue()));
    }

    @Test
    void addVersion_whilePaused_staysPaused() throws Exception {
        String token = loginAccessToken();
        String id = createPythonActive(token, "ver-pause");
        mockMvc.perform(
                        post("/api/v1/strategies/" + id + "/pause")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk());
        mockMvc.perform(
                        post("/api/v1/strategies/" + id + "/versions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                                        """))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("PAUSED"))
                .andExpect(jsonPath("$.latestVersion.versionNo").value(2))
                .andExpect(jsonPath("$.latestVersion.transpileStatus").value("OK"));
    }

    @Test
    void updateExecution_strategyLevel_returns400() throws Exception {
        String token = loginAccessToken();
        String publicId = createPythonActive(token, "exec-moved");

        mockMvc.perform(
                        put("/api/v1/strategies/" + publicId + "/execution")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"mode\":\"OFF\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"))
                .andExpect(jsonPath("$.message").value(containsString("strategy-subscriptions")));
    }

    @Test
    void listSignals_empty_returns200() throws Exception {
        String token = loginAccessToken();
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(pythonBody("signals-empty")))
                        .andExpect(status().isCreated())
                        .andReturn();
        String publicId = jsonField(create, "publicId");

        mockMvc.perform(
                        get("/api/v1/strategies/" + publicId + "/signals")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items").isArray())
                .andExpect(jsonPath("$.items").isEmpty());
    }

    private String createPythonActive(String token, String name) throws Exception {
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(pythonBody(name)))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.status").value("ACTIVE"))
                        .andReturn();
        return jsonField(create, "publicId");
    }

    private String pythonBody(String name) {
        return """
                {"name":"%s","assetClass":"CN_STOCK","dialect":"PYTHON",
                 "sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                """
                .formatted(name);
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

    private String registerAccessToken() throws Exception {
        String email = "strat-it-" + UUID.randomUUID() + "@tradepulse.test";
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/register")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\""
                                                        + email
                                                        + "\",\"password\":\"secret1\"}"))
                        .andExpect(status().isCreated())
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
