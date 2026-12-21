package com.tradepulse.exchange;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import java.util.regex.Pattern;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.exchange.deepcoin.DeepcoinSigner;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;

import okhttp3.mockwebserver.Dispatcher;
import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.RecordedRequest;
import okhttp3.mockwebserver.SocketPolicy;

/**
 * 深币连接校验 API（R20，AC-5）：所有请求指向本机 MockWebServer，Dispatcher 用测试凭据
 * 重算 HMAC 校验方法、路径、四个签名头；绝不访问外网。覆盖成功、错误码分类、网络不可达、
 * TESTNET 拒绝与缺凭据。
 */
@SpringBootTest
@AutoConfigureMockMvc
class DeepcoinConnectionVerifyApiTest {

    private static final String KEY = "r20-test-key";
    private static final String SECRET = "r20-test-secret-key";
    private static final String PASSPHRASE = "r20-test-passphrase";
    private static final Pattern TIMESTAMP =
            Pattern.compile("^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}\\.\\d{3}Z$");

    private static final VerifyingDispatcher DISPATCHER = new VerifyingDispatcher();
    private static final MockWebServer SERVER = startServer();
    private static final AtomicReference<String> SCENARIO = new AtomicReference<>("OK");
    private static final AtomicInteger REQUEST_COUNT = new AtomicInteger(0);
    private static final CopyOnWriteArrayList<String> PATHS = new CopyOnWriteArrayList<>();

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private ConnectionRepository connectionRepository;

    private static MockWebServer startServer() {
        MockWebServer server = new MockWebServer();
        server.setDispatcher(DISPATCHER);
        try {
            server.start();
        } catch (Exception ex) {
            throw new ExceptionInInitializerError(ex);
        }
        return server;
    }

    @AfterAll
    static void stopServer() throws Exception {
        SERVER.shutdown();
    }

    @DynamicPropertySource
    static void deepcoinBaseUrl(DynamicPropertyRegistry registry) {
        registry.add(
                "tradepulse.deepcoin.base-url",
                () -> SERVER.url("/").url().toString().replaceAll("/$", ""));
        // 测试用短超时，避免网络不可达场景拖慢用例
        registry.add("tradepulse.deepcoin.read-timeout-ms", () -> "400");
    }

    @BeforeEach
    void resetScenario() {
        SCENARIO.set("OK");
        REQUEST_COUNT.set(0);
        PATHS.clear();
    }

    @Test
    void verify_success_becomesActiveAndVerified() throws Exception {
        String token = registerAndLogin();
        String publicId = createConnection(token, "MAINNET", KEY, SECRET, PASSPHRASE);

        mockMvc.perform(post("/api/v1/exchange/connections/" + publicId + "/verify")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.statusReason").value(nullValue()))
                .andExpect(jsonPath("$.verified").value(true))
                .andExpect(jsonPath("$.lastVerifiedAt").isNotEmpty())
                .andExpect(jsonPath("$.lastError").value(nullValue()));

        Connection reloaded =
                connectionRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow();
        assertThat(reloaded.getStatus()).isEqualTo("ACTIVE");
        assertThat(reloaded.getStatusReason()).isNull();
        assertThat(reloaded.getLastVerifiedAt()).isNotNull();
        assertThat(reloaded.getLastError()).isNull();
        assertThat(PATHS).containsExactly(
                "/deepcoin/account/uid",
                "/deepcoin/account/balances?ccy=USDT&instType=SWAP");

        mockMvc.perform(delete("/api/v1/exchange/connections/" + publicId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
    }

    @Test
    void verify_wrongKey_invalidApiKey() throws Exception {
        String token = registerAndLogin();
        String publicId = createConnection(token, "MAINNET", "r20-wrong-key", SECRET, PASSPHRASE);

        verifyAndAssert(token, publicId, "INVALID_API_KEY");
        // 首调 50113 即失败，不继续读余额
        assertThat(PATHS).containsExactly("/deepcoin/account/uid");
    }

    @Test
    void verify_wrongSecret_invalidSecret() throws Exception {
        String token = registerAndLogin();
        String publicId = createConnection(token, "MAINNET", KEY, "r20-wrong-secret", PASSPHRASE);

        verifyAndAssert(token, publicId, "INVALID_SECRET");
    }

    @Test
    void verify_wrongPassphrase_invalidPassphrase() throws Exception {
        String token = registerAndLogin();
        String publicId = createConnection(token, "MAINNET", KEY, SECRET, "r20-wrong-passphrase");

        verifyAndAssert(token, publicId, "INVALID_PASSPHRASE");
    }

    @Test
    void verify_permissionDenied_permissionDenied() throws Exception {
        SCENARIO.set("PERMISSION_DENIED");
        String token = registerAndLogin();
        String publicId = createConnection(token, "MAINNET", KEY, SECRET, PASSPHRASE);

        verifyAndAssert(token, publicId, "PERMISSION_DENIED");
    }

    @Test
    void verify_networkUnreachable_statusStaysPending() throws Exception {
        SCENARIO.set("NO_RESPONSE");
        String token = registerAndLogin();
        String publicId = createConnection(token, "MAINNET", KEY, SECRET, PASSPHRASE);

        mockMvc.perform(post("/api/v1/exchange/connections/" + publicId + "/verify")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("PENDING"))
                .andExpect(jsonPath("$.statusReason").value("NETWORK_UNREACHABLE"))
                .andExpect(jsonPath("$.verified").value(false))
                .andExpect(jsonPath("$.lastVerifiedAt").value(nullValue()));

        Connection reloaded =
                connectionRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow();
        assertThat(reloaded.getStatus()).as("网络不可达不得改连接状态").isEqualTo("PENDING");
        assertThat(reloaded.getStatusReason()).isEqualTo("NETWORK_UNREACHABLE");
        assertThat(reloaded.getLastError()).isNotBlank();
        assertThat(reloaded.getLastVerifiedAt()).isNull();
        assertThat(reloaded.getLastError()).doesNotContain(KEY, SECRET, PASSPHRASE, "DC-ACCESS");
    }

    /** F-28：GET 读回 verified 与校验口径一致；网络不可达为 false，恢复后为 true。 */
    @Test
    void verify_networkUnreachable_readBackVerifiedFalse_thenRecoveryReadBackTrue() throws Exception {
        String token = registerAndLogin();
        String publicId = createConnection(token, "MAINNET", KEY, SECRET, PASSPHRASE);

        SCENARIO.set("NO_RESPONSE");
        mockMvc.perform(post("/api/v1/exchange/connections/" + publicId + "/verify")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("PENDING"))
                .andExpect(jsonPath("$.statusReason").value("NETWORK_UNREACHABLE"))
                .andExpect(jsonPath("$.verified").value(false));

        mockMvc.perform(get("/api/v1/exchange/connections/" + publicId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("PENDING"))
                .andExpect(jsonPath("$.statusReason").value("NETWORK_UNREACHABLE"))
                .andExpect(jsonPath("$.verified").value(false))
                .andExpect(jsonPath("$.lastVerifiedAt").value(nullValue()));

        SCENARIO.set("OK");
        mockMvc.perform(post("/api/v1/exchange/connections/" + publicId + "/verify")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.statusReason").value(nullValue()))
                .andExpect(jsonPath("$.verified").value(true))
                .andExpect(jsonPath("$.lastVerifiedAt").isNotEmpty());

        mockMvc.perform(get("/api/v1/exchange/connections/" + publicId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.statusReason").value(nullValue()))
                .andExpect(jsonPath("$.verified").value(true))
                .andExpect(jsonPath("$.lastVerifiedAt").isNotEmpty())
                .andExpect(jsonPath("$.lastError").value(nullValue()));

        mockMvc.perform(delete("/api/v1/exchange/connections/" + publicId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
    }

    @Test
    void verify_testnet_invalidVenueNetworkUnsupported() throws Exception {
        String token = registerAndLogin();
        String publicId = createConnection(token, "TESTNET", KEY, SECRET, PASSPHRASE);

        verifyAndAssert(token, publicId, "VENUE_NETWORK_UNSUPPORTED");
        assertThat(REQUEST_COUNT.get()).as("没有已核实测试网：不得发送任何网络请求").isZero();
    }

    @Test
    void verify_missingPassphrase_credentialsIncomplete() throws Exception {
        String token = registerAndLogin();
        MvcResult created = mockMvc.perform(post("/api/v1/exchange/connections")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"venue":"DEEPCOIN","network":"MAINNET","label":"dc-no-pass",
                                 "permissions":"SPOT_READ,SPOT_TRADE",
                                 "apiKey":"%s","apiSecret":"%s"}
                                """.formatted(KEY, SECRET)))
                .andExpect(status().isCreated())
                .andReturn();
        String publicId = jsonField(created, "publicId");

        verifyAndAssert(token, publicId, "CREDENTIALS_INCOMPLETE");
        assertThat(REQUEST_COUNT.get()).as("缺凭据不得发送任何网络请求").isZero();
    }

    private void verifyAndAssert(String token, String publicId, String expectedReason)
            throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/exchange/connections/" + publicId + "/verify")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("INVALID"))
                .andExpect(jsonPath("$.statusReason").value(expectedReason))
                .andExpect(jsonPath("$.verified").value(false))
                .andReturn();
        assertThat(result.getResponse().getContentAsString())
                .doesNotContain(KEY, SECRET, PASSPHRASE);

        Connection reloaded =
                connectionRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow();
        assertThat(reloaded.getStatus()).isEqualTo("INVALID");
        assertThat(reloaded.getStatusReason()).isEqualTo(expectedReason);
        assertThat(reloaded.getLastVerifiedAt()).isNull();
        assertThat(reloaded.getLastError()).isNotBlank();
    }

    private String createConnection(
            String token, String network, String apiKey, String apiSecret, String passphrase)
            throws Exception {
        MvcResult created = mockMvc.perform(post("/api/v1/exchange/connections")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {"venue":"DEEPCOIN","network":"%s","label":"dc-verify",
                                 "permissions":"SPOT_READ,SPOT_TRADE",
                                 "apiKey":"%s","apiSecret":"%s","passphrase":"%s"}
                                """.formatted(network, apiKey, apiSecret, passphrase)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("PENDING"))
                .andExpect(jsonPath("$.verified").value(false))
                .andReturn();
        return jsonField(created, "publicId");
    }

    private String registerAndLogin() throws Exception {
        String email = "dc-verify-" + UUID.randomUUID() + "@tradepulse.test";
        mockMvc.perform(post("/api/v1/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
                .andExpect(status().isCreated());
        MvcResult result = mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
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

    private static MockResponse ok(String dataJson) {
        return new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "application/json")
                .setBody("{\"code\":\"0\",\"msg\":\"\",\"data\":" + dataJson + "}");
    }

    private static MockResponse error(int status, String code, String msg) {
        return new MockResponse()
                .setResponseCode(status)
                .setHeader("Content-Type", "application/json")
                .setBody("{\"code\":\"" + code + "\",\"msg\":\"" + msg + "\",\"data\":null}");
    }

    private static final class VerifyingDispatcher extends Dispatcher {
        @Override
        public MockResponse dispatch(RecordedRequest request) {
            REQUEST_COUNT.incrementAndGet();
            String path = request.getPath();
            String method = request.getMethod();
            if (!"GET".equals(method)) {
                return error(405, "50115", "Invalid request type");
            }
            String basePath = path.contains("?") ? path.substring(0, path.indexOf('?')) : path;
            PATHS.add(path);
            if (!"/deepcoin/market/instruments".equals(basePath)) {
                String key = request.getHeader("DC-ACCESS-KEY");
                String sign = request.getHeader("DC-ACCESS-SIGN");
                String timestamp = request.getHeader("DC-ACCESS-TIMESTAMP");
                String passphrase = request.getHeader("DC-ACCESS-PASSPHRASE");
                if (key == null) {
                    return error(401, "50103", "Missing key header");
                }
                if (passphrase == null) {
                    return error(401, "50104", "Missing passphrase header");
                }
                if (sign == null) {
                    return error(401, "50106", "Missing sign header");
                }
                if (timestamp == null) {
                    return error(401, "50107", "Missing timestamp header");
                }
                if (!KEY.equals(key)) {
                    return error(401, "50113", "Invalid key");
                }
                if (!PASSPHRASE.equals(passphrase)) {
                    return error(401, "50105", "Invalid passphrase");
                }
                if (!TIMESTAMP.matcher(timestamp).matches()) {
                    return error(401, "50112", "Invalid timestamp");
                }
                String body = request.getBody().readUtf8();
                String expected = DeepcoinSigner.sign(SECRET, timestamp, method, path, body);
                if (!MessageDigest.isEqual(
                        expected.getBytes(StandardCharsets.UTF_8),
                        sign.getBytes(StandardCharsets.UTF_8))) {
                    return error(401, "50111", "Invalid signature");
                }
            }
            String scenario = SCENARIO.get();
            if ("NO_RESPONSE".equals(scenario)) {
                return new MockResponse().setSocketPolicy(SocketPolicy.NO_RESPONSE);
            }
            if ("PERMISSION_DENIED".equals(scenario)) {
                return error(401, "50114", "Invalid authorization");
            }
            if (basePath.endsWith("/account/uid")) {
                return ok("{\"uid\":\"10001\"}");
            }
            if (basePath.endsWith("/account/balances")) {
                return ok("[{\"ccy\":\"USDT\",\"bal\":\"1000\",\"frozenBal\":\"0\","
                        + "\"availBal\":\"1000\",\"unrealizedProfit\":\"0\",\"equity\":\"1000\"}]");
            }
            return error(404, "404", "Not found");
        }
    }
}
