package com.tradepulse.exchange;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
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

import com.tradepulse.book.domain.Book;
import com.tradepulse.book.repo.BookRepository;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;

@SpringBootTest
@AutoConfigureMockMvc
class ExchangeConnectionApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String INSTRUMENT_ID = "BINANCE:SPOT:BTCUSDT";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private ConnectionRepository connectionRepository;

    @Autowired
    private BookRepository bookRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private StrategySubscriptionRepository subscriptionRepository;

    @BeforeEach
    void ensureInstrument() {
        if (instrumentRepository.findByInstrumentId(INSTRUMENT_ID).isEmpty()) {
            Instant now = Instant.now();
            instrumentRepository.save(
                    new Instrument(
                            INSTRUMENT_ID,
                            AssetClass.CRYPTO,
                            "BINANCE",
                            "BTCUSDT",
                            "Bitcoin",
                            null,
                            "USDT",
                            "SPOT",
                            "ACTIVE",
                            now,
                            now));
        }
    }

    @Test
    void create_list_verify_delete() throws Exception {
        String token = loginAccessToken();
        String apiKey = "tp-test-key-" + System.nanoTime();
        String apiSecret = "tp-test-secret-" + System.nanoTime();
        String passphrase = "tp-test-pass";

        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/exchange/connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"venue":"BINANCE","network":"TESTNET","label":"主测试网",
                                                 "permissions":"SPOT_READ,SPOT_TRADE",
                                                 "apiKey":"%s","apiSecret":"%s","passphrase":"%s"}
                                                """
                                                        .formatted(apiKey, apiSecret, passphrase)))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.venue").value("BINANCE"))
                        .andExpect(jsonPath("$.network").value("TESTNET"))
                        .andExpect(jsonPath("$.label").value("主测试网"))
                        .andExpect(jsonPath("$.permissions").value("SPOT_READ,SPOT_TRADE"))
                        .andExpect(jsonPath("$.status").value("PENDING"))
                        .andReturn();

        String createBody = created.getResponse().getContentAsString();
        assertNoSecretFields(createBody);
        assertThat(createBody).doesNotContain(apiKey, apiSecret, passphrase);
        String publicId = jsonField(created, "publicId");

        MvcResult listed =
                mockMvc.perform(
                                get("/api/v1/exchange/connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                        .andExpect(status().isOk())
                        .andExpect(jsonPath("$.items").isArray())
                        .andReturn();
        String listBody = listed.getResponse().getContentAsString();
        assertNoSecretFields(listBody);
        assertThat(listBody).doesNotContain(apiKey, apiSecret, passphrase);
        assertThat(listBody).contains(publicId);

        mockMvc.perform(
                        post("/api/v1/exchange/connections/" + publicId + "/verify")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.lastVerifiedAt").isNotEmpty())
                .andExpect(jsonPath("$.lastError").value(nullValue()));

        mockMvc.perform(
                        delete("/api/v1/exchange/connections/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
    }

    @Test
    void create_okxDemo_requiresPassphrase() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        post("/api/v1/exchange/connections")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"venue":"OKX_DEMO","network":"TESTNET","label":"okx-demo",
                                         "permissions":"SPOT_READ",
                                         "apiKey":"k","apiSecret":"s"}
                                        """))
                .andExpect(status().isBadRequest());

        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/exchange/connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"venue":"OKX_DEMO","network":"TESTNET","label":"okx-demo",
                                                 "permissions":"SPOT_READ",
                                                 "apiKey":"k","apiSecret":"s","passphrase":"p"}
                                                """))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.venue").value("OKX_DEMO"))
                        .andExpect(jsonPath("$.network").value("TESTNET"))
                        .andExpect(jsonPath("$.status").value("PENDING"))
                        .andReturn();
        assertNoSecretFields(created.getResponse().getContentAsString());

        mockMvc.perform(
                        delete("/api/v1/exchange/connections/" + jsonField(created, "publicId"))
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
    }

    @Test
    void create_rejectsWithdrawPermissions() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        post("/api/v1/exchange/connections")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"venue":"OKX","network":"TESTNET","label":"bad",
                                         "permissions":"spot_read,Withdraw",
                                         "apiKey":"k","apiSecret":"s"}
                                        """))
                .andExpect(status().isBadRequest());
    }

    // ------------------------------------------------------------------
    // 删除连接的级联与守卫（需求 §15.7 / C.6）

    /**
     * LIVE + 启用执行 + 绑定该连接的组合：删除连接必须 204（修复前库级 SET NULL 触发
     * CHECK chk_strategy_books_execution_live 违例 500），且组合执行被停用、连接解绑。
     */
    @Test
    void delete_liveBoundConnection_disablesBookExecution() throws Exception {
        String token = loginAccessToken();
        String bookPid = createBook(token);
        String accountPid = createPaperAccount(token);
        String connectionPid = createActiveBinanceConnection(token);
        patchBookLive(token, bookPid, accountPid, connectionPid);

        mockMvc.perform(
                        delete("/api/v1/exchange/connections/" + connectionPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        Book book = bookRepository.findByPublicId(UUID.fromString(bookPid)).orElseThrow();
        assertThat(book.isExecutionEnabled()).as("组合执行应被停用").isFalse();
        assertThat(book.getConnectionId()).as("组合应与连接解绑").isNull();
        assertThat(connectionRepository.findByPublicId(UUID.fromString(connectionPid)))
                .as("连接行应被删除")
                .isEmpty();
    }

    /** LIVE 订阅引用该连接：删除连接后订阅执行配置重置为 OFF，不静默失效。 */
    @Test
    void delete_connection_resetsLiveSubscriptionToOff() throws Exception {
        String token = loginAccessToken();
        String strategyPid = createPythonStrategy(token);
        String subPid = createSubscription(token, strategyPid);
        String accountPid = createPaperAccount(token);
        String connectionPid = createActiveBinanceConnection(token);

        mockMvc.perform(
                        put("/api/v1/strategy-subscriptions/" + subPid + "/execution")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"mode":"LIVE","accountPublicId":"%s","qty":"100",
                                         "connectionPublicId":"%s"}
                                        """
                                                .formatted(accountPid, connectionPid)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.execution.mode").value("LIVE"));

        mockMvc.perform(
                        delete("/api/v1/exchange/connections/" + connectionPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        var subscription =
                subscriptionRepository.findByPublicId(UUID.fromString(subPid)).orElseThrow();
        assertThat(subscription.getExecutionJson().get("mode")).as("订阅执行模式应重置为 OFF").isEqualTo("OFF");
        assertThat(subscription.getExecutionJson())
                .as("订阅不应再引用已删除的连接")
                .doesNotContainKey("connectionPublicId");
    }

    /** 引用该连接的订单：行保留、connection_id 置空（交易记录不删，不留悬空 id）。 */
    @Test
    void delete_connection_unbindsOrdersButKeepsRows() throws Exception {
        String token = loginAccessToken();
        String accountPid = createPaperAccount(token);
        String connectionPid = createActiveBinanceConnection(token);
        Account account = accountRepository.findByPublicId(UUID.fromString(accountPid)).orElseThrow();
        var connection =
                connectionRepository.findByPublicId(UUID.fromString(connectionPid)).orElseThrow();
        Order order =
                new Order(
                        UUID.randomUUID(),
                        account.getId(),
                        INSTRUMENT_ID,
                        "BUY",
                        new BigDecimal("100"),
                        new BigDecimal("9.99"),
                        "FILLED",
                        "LIVE",
                        "conn-ord-" + System.nanoTime(),
                        Instant.now(),
                        Instant.now());
        order.setConnectionId(connection.getId());
        orderRepository.save(order);

        mockMvc.perform(
                        delete("/api/v1/exchange/connections/" + connectionPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        Order reloaded = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(reloaded.getConnectionId()).as("订单应与连接解绑").isNull();
        assertThat(reloaded.getMode()).as("LIVE 订单行必须保留").isEqualTo("LIVE");
    }

    /** 守卫：他人连接 403；未知 404；非法 UUID 400；本人删除 204 后重复删除 404（不得 500）。 */
    @Test
    void delete_connection_guardCases_forbidden_unknown_invalid_repeat() throws Exception {
        String token = loginAccessToken();
        String otherToken = registerAccessToken();
        String connectionPid = createActiveBinanceConnection(token);

        mockMvc.perform(
                        delete("/api/v1/exchange/connections/" + connectionPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isForbidden());

        mockMvc.perform(
                        delete("/api/v1/exchange/connections/" + UUID.randomUUID())
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());

        mockMvc.perform(
                        delete("/api/v1/exchange/connections/not-a-uuid")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isBadRequest());

        mockMvc.perform(
                        delete("/api/v1/exchange/connections/" + connectionPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
        mockMvc.perform(
                        delete("/api/v1/exchange/connections/" + connectionPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
    }

    // ------------------------------------------------------------------
    // DEEPCOIN：创建允许（PENDING）；verify 走签名只读校验，缺凭据直接 INVALID（不发网络请求）

    /** 深币缺 passphrase：verify 不得发网络请求，返回 INVALID + CREDENTIALS_INCOMPLETE 且 verified=false。 */
    @Test
    void deepcoin_verifyWithoutPassphrase_invalidCredentialsIncomplete() throws Exception {
        String token = loginAccessToken();
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/exchange/connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"venue":"DEEPCOIN","network":"MAINNET","label":"deepcoin",
                                                 "permissions":"SPOT_READ,SPOT_TRADE",
                                                 "apiKey":"tp-dc-key","apiSecret":"tp-dc-secret"}
                                                """))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.venue").value("DEEPCOIN"))
                        .andExpect(jsonPath("$.status").value("PENDING"))
                        .andExpect(jsonPath("$.verified").value(false))
                        .andReturn();
        String publicId = jsonField(created, "publicId");

        mockMvc.perform(
                        post("/api/v1/exchange/connections/" + publicId + "/verify")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("INVALID"))
                .andExpect(jsonPath("$.statusReason").value("CREDENTIALS_INCOMPLETE"))
                .andExpect(jsonPath("$.verified").value(false));

        Connection reloaded =
                connectionRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow();
        assertThat(reloaded.getStatus()).as("缺凭据校验失败应置 INVALID").isEqualTo("INVALID");
        assertThat(reloaded.getStatusReason()).isEqualTo("CREDENTIALS_INCOMPLETE");
        assertThat(reloaded.getLastError()).isNotBlank();
        assertThat(reloaded.getLastVerifiedAt()).as("失败不应记录校验时间").isNull();

        mockMvc.perform(
                        delete("/api/v1/exchange/connections/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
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

    private static void assertNoSecretFields(String body) {
        assertThat(body).doesNotContain("apiKey", "apiSecret", "passphrase");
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

    // ------------------------------------------------------------------
    // 级联删除用例的夹具（与 StrategyBookApiTest 的夹具同源，不改动该文件）

    private String createBook(String token) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/strategy-books")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"conn-del-book-%s","assetClass":"CRYPTO","fusionPolicy":"PRIORITY"}
                                                """
                                                        .formatted(System.nanoTime())))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(created, "publicId");
    }

    private String patchBookLive(String token, String bookPid, String accountPid, String connectionPid)
            throws Exception {
        MvcResult patched =
                mockMvc.perform(
                                patch("/api/v1/strategy-books/" + bookPid)
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"executionEnabled":true,"accountPublicId":"%s",
                                                 "executionMode":"LIVE","connectionPublicId":"%s"}
                                                """
                                                        .formatted(accountPid, connectionPid)))
                        .andExpect(status().isOk())
                        .andReturn();
        return jsonField(patched, "publicId");
    }

    private String createPaperAccount(String token) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/paper/accounts")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"assetClass":"CRYPTO","cash":"10000"}
                                                """))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(created, "publicId");
    }

    private String createActiveBinanceConnection(String token) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/exchange/connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"venue":"BINANCE","network":"TESTNET","label":"conn-del",
                                                 "permissions":"SPOT_TRADE",
                                                 "apiKey":"tp-test-key-%s","apiSecret":"tp-test-secret"}
                                                """
                                                        .formatted(System.nanoTime())))
                        .andExpect(status().isCreated())
                        .andReturn();
        String publicId = jsonField(created, "publicId");
        mockMvc.perform(
                        post("/api/v1/exchange/connections/" + publicId + "/verify")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk());
        return publicId;
    }

    private String createPythonStrategy(String token) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"conn-del-strategy-%s","assetClass":"CRYPTO",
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

    private String registerAccessToken() throws Exception {
        String email = "conn-it-" + UUID.randomUUID() + "@tradepulse.test";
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
}
