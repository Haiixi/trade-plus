package com.tradepulse.book;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.hasSize;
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
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.book.repo.BookRepository;
import com.tradepulse.exchange.okx.OkxVerifyClient;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;

@SpringBootTest
@AutoConfigureMockMvc
class StrategyBookApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String CN_INSTRUMENT_ID = "CN:SPOT:000001.SZ";
    private static final String CRYPTO_INSTRUMENT_ID = "BINANCE:SPOT:BTCUSDT";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private BookRepository bookRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @MockitoBean
    private OkxVerifyClient okxVerifyClient;

    @BeforeEach
    void ensureInstruments() {
        Instant now = Instant.now();
        if (instrumentRepository.findByInstrumentId(CN_INSTRUMENT_ID).isEmpty()) {
            instrumentRepository.save(
                    new Instrument(
                            CN_INSTRUMENT_ID,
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
        if (instrumentRepository.findByInstrumentId(CRYPTO_INSTRUMENT_ID).isEmpty()) {
            instrumentRepository.save(
                    new Instrument(
                            CRYPTO_INSTRUMENT_ID,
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
    void create_list_get_putMembers_delete() throws Exception {
        String token = loginAccessToken();
        String first = createStrategy(token, "book-a-" + suffix(), "CN_STOCK", CN_INSTRUMENT_ID);
        String second = createStrategy(token, "book-b-" + suffix(), "CN_STOCK", CN_INSTRUMENT_ID);

        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/strategy-books")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"A股组合","assetClass":"CN_STOCK","fusionPolicy":"PRIORITY",
                                                 "members":[{"strategyPublicId":"%s","sortOrder":0,"weight":"1"}]}
                                                """
                                                        .formatted(first)))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.name").value("A股组合"))
                        .andExpect(jsonPath("$.assetClass").value("CN_STOCK"))
                        .andExpect(jsonPath("$.fusionPolicy").value("PRIORITY"))
                        .andExpect(jsonPath("$.members", hasSize(1)))
                        .andExpect(jsonPath("$.members[0].strategyPublicId").value(first))
                        .andExpect(jsonPath("$.members[0].sortOrder").value(0))
                        .andExpect(jsonPath("$.members[0].weight").value("1"))
                        .andReturn();
        String publicId = jsonField(created, "publicId");

        mockMvc.perform(
                        get("/api/v1/strategy-books")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.publicId=='" + publicId + "')]").exists())
                .andExpect(jsonPath("$.items[?(@.publicId=='" + publicId + "')].name").value("A股组合"));

        mockMvc.perform(
                        get("/api/v1/strategy-books/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.publicId").value(publicId))
                .andExpect(jsonPath("$.members", hasSize(1)));

        mockMvc.perform(
                        patch("/api/v1/strategy-books/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"name\":\"A股优先\",\"fusionPolicy\":\"WEIGHT\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.name").value("A股优先"))
                .andExpect(jsonPath("$.fusionPolicy").value("WEIGHT"))
                .andExpect(jsonPath("$.members", hasSize(1)));

        mockMvc.perform(
                        put("/api/v1/strategy-books/" + publicId + "/members")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"members":[
                                          {"strategyPublicId":"%s","sortOrder":1,"weight":"2"},
                                          {"strategyPublicId":"%s","sortOrder":0,"weight":"3"}
                                        ]}
                                        """
                                                .formatted(first, second)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.members", hasSize(2)))
                .andExpect(jsonPath("$.members[0].strategyPublicId").value(second))
                .andExpect(jsonPath("$.members[0].sortOrder").value(0))
                .andExpect(jsonPath("$.members[1].strategyPublicId").value(first))
                .andExpect(jsonPath("$.members[1].weight").value("2"));

        mockMvc.perform(
                        delete("/api/v1/strategy-books/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        mockMvc.perform(
                        get("/api/v1/strategy-books/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
    }

    @Test
    void create_rejectsInvalidFusionPolicy() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/strategy-books")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"bad","assetClass":"CN_STOCK","fusionPolicy":"AVERAGE"}
                                        """))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    @Test
    void create_rejectsMismatchedAssetClass() throws Exception {
        String token = loginAccessToken();
        String crypto = createStrategy(token, "book-crypto-" + suffix(), "CRYPTO", CRYPTO_INSTRUMENT_ID);

        mockMvc.perform(
                        post("/api/v1/strategy-books")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"错配","assetClass":"CN_STOCK","fusionPolicy":"VOTE",
                                         "members":[{"strategyPublicId":"%s","sortOrder":0,"weight":"1"}]}
                                        """
                                                .formatted(crypto)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    @Test
    void create_rejectsForeignStrategy() throws Exception {
        String ownerToken = loginAccessToken();
        String otherToken = registerAccessToken();
        String foreign = createStrategy(otherToken, "foreign-" + suffix(), "CN_STOCK", CN_INSTRUMENT_ID);

        mockMvc.perform(
                        post("/api/v1/strategy-books")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"偷策略","assetClass":"CN_STOCK","fusionPolicy":"CONFLICT_DROP",
                                         "members":[{"strategyPublicId":"%s","sortOrder":0,"weight":"1"}]}
                                        """
                                                .formatted(foreign)))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.code").value("FORBIDDEN"));
    }

    @Test
    void create_defaultsExecutionOff() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        post("/api/v1/strategy-books")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"name":"默认执行关","assetClass":"CN_STOCK","fusionPolicy":"PRIORITY"}
                                        """))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.executionEnabled").value(false))
                .andExpect(jsonPath("$.accountPublicId").value(nullValue()))
                .andExpect(jsonPath("$.executionMode").value("PAPER"))
                .andExpect(jsonPath("$.connectionPublicId").value(nullValue()));
    }

    @Test
    void patch_enablesPaperExecution_withOwnedAccount() throws Exception {
        String token = loginAccessToken();
        String publicId = createBook(token, "CN_STOCK", "PRIORITY");
        String accountId = createAccount(token, "CN_STOCK");

        mockMvc.perform(
                        patch("/api/v1/strategy-books/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"executionEnabled":true,"accountPublicId":"%s","executionMode":"PAPER"}
                                        """
                                                .formatted(accountId)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.executionEnabled").value(true))
                .andExpect(jsonPath("$.accountPublicId").value(accountId))
                .andExpect(jsonPath("$.executionMode").value("PAPER"))
                .andExpect(jsonPath("$.connectionPublicId").value(nullValue()));
    }

    @Test
    void patch_enableWithoutAccount_returns400() throws Exception {
        String token = loginAccessToken();
        String publicId = createBook(token, "CN_STOCK", "PRIORITY");

        mockMvc.perform(
                        patch("/api/v1/strategy-books/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"executionEnabled\":true}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    @Test
    void patch_enableWithForeignAccount_returns400() throws Exception {
        String token = loginAccessToken();
        String otherToken = registerAccessToken();
        String publicId = createBook(token, "CN_STOCK", "PRIORITY");
        String foreignAccount = createAccount(otherToken, "CN_STOCK");

        mockMvc.perform(
                        patch("/api/v1/strategy-books/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"executionEnabled":true,"accountPublicId":"%s"}
                                        """
                                                .formatted(foreignAccount)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    @Test
    void patch_liveWithoutConnection_returns400() throws Exception {
        String token = loginAccessToken();
        String publicId = createBook(token, "CRYPTO", "PRIORITY");
        String accountId = createAccount(token, "CRYPTO");

        mockMvc.perform(
                        patch("/api/v1/strategy-books/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"executionEnabled":true,"accountPublicId":"%s","executionMode":"LIVE"}
                                        """
                                                .formatted(accountId)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    @Test
    void patch_liveWithActiveConnection_succeeds() throws Exception {
        String token = loginAccessToken();
        String publicId = createBook(token, "CRYPTO", "PRIORITY");
        String accountId = createAccount(token, "CRYPTO");
        String connectionId = createActiveBinanceConnection(token);

        mockMvc.perform(
                        patch("/api/v1/strategy-books/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"executionEnabled":true,"accountPublicId":"%s",
                                         "executionMode":"LIVE","connectionPublicId":"%s"}
                                        """
                                                .formatted(accountId, connectionId)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.executionEnabled").value(true))
                .andExpect(jsonPath("$.executionMode").value("LIVE"))
                .andExpect(jsonPath("$.accountPublicId").value(accountId))
                .andExpect(jsonPath("$.connectionPublicId").value(connectionId));
    }

    @Test
    void patch_liveWithActiveOkxConnection_succeeds() throws Exception {
        String token = loginAccessToken();
        String publicId = createBook(token, "CRYPTO", "PRIORITY");
        String accountId = createAccount(token, "CRYPTO");
        String connectionId = createActiveOkxConnection(token);

        mockMvc.perform(
                        patch("/api/v1/strategy-books/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"executionEnabled":true,"accountPublicId":"%s",
                                         "executionMode":"LIVE","connectionPublicId":"%s"}
                                        """
                                                .formatted(accountId, connectionId)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.executionEnabled").value(true))
                .andExpect(jsonPath("$.executionMode").value("LIVE"))
                .andExpect(jsonPath("$.accountPublicId").value(accountId))
                .andExpect(jsonPath("$.connectionPublicId").value(connectionId));
    }

    @Test
    void patch_disablesExecution() throws Exception {
        String token = loginAccessToken();
        String publicId = createBook(token, "CN_STOCK", "PRIORITY");
        String accountId = createAccount(token, "CN_STOCK");

        mockMvc.perform(
                        patch("/api/v1/strategy-books/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"executionEnabled":true,"accountPublicId":"%s"}
                                        """
                                                .formatted(accountId)))
                .andExpect(status().isOk());

        mockMvc.perform(
                        patch("/api/v1/strategy-books/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"executionEnabled\":false}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.executionEnabled").value(false))
                .andExpect(jsonPath("$.accountPublicId").value(accountId));
    }

    // ------------------------------------------------------------------
    // 单独移除组合成员（需求 Q2 / R6 / D2）与删除组合的订单解绑（D11）

    @Test
    void removeMember_fromTwoMemberBook_leavesOne() throws Exception {
        String token = loginAccessToken();
        String first = createStrategy(token, "mem-a-" + suffix(), "CN_STOCK", CN_INSTRUMENT_ID);
        String second = createStrategy(token, "mem-b-" + suffix(), "CN_STOCK", CN_INSTRUMENT_ID);
        String bookPid = createBookWithMembers(token, first, second);

        mockMvc.perform(
                        delete("/api/v1/strategy-books/" + bookPid + "/members/" + first)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        mockMvc.perform(
                        get("/api/v1/strategy-books/" + bookPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.members", hasSize(1)))
                .andExpect(jsonPath("$.members[0].strategyPublicId").value(second));
    }

    /** replaceMembers 允许空成员列表（resolveMembers 对 null/empty 返回空集）→ 允许移除最后一个成员。 */
    @Test
    void removeMember_lastMember_allowed() throws Exception {
        String token = loginAccessToken();
        String only = createStrategy(token, "mem-only-" + suffix(), "CN_STOCK", CN_INSTRUMENT_ID);
        String bookPid = createBookWithMembers(token, only);

        mockMvc.perform(
                        delete("/api/v1/strategy-books/" + bookPid + "/members/" + only)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        mockMvc.perform(
                        get("/api/v1/strategy-books/" + bookPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.members", hasSize(0)));
    }

    @Test
    void removeMember_unknownMember_returns404_andRepeatReturns404() throws Exception {
        String token = loginAccessToken();
        String member = createStrategy(token, "mem-c-" + suffix(), "CN_STOCK", CN_INSTRUMENT_ID);
        String outsider = createStrategy(token, "mem-d-" + suffix(), "CN_STOCK", CN_INSTRUMENT_ID);
        String bookPid = createBookWithMembers(token, member);

        // 不在组合里的成员 → 404 而非 500
        mockMvc.perform(
                        delete("/api/v1/strategy-books/" + bookPid + "/members/" + outsider)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
        // 移除成功后重复移除 → 404
        mockMvc.perform(
                        delete("/api/v1/strategy-books/" + bookPid + "/members/" + member)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
        mockMvc.perform(
                        delete("/api/v1/strategy-books/" + bookPid + "/members/" + member)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
    }

    @Test
    void removeMember_otherUsersBook_returns403_invalidUuid_returns400() throws Exception {
        String ownerToken = loginAccessToken();
        String otherToken = registerAccessToken();
        String member = createStrategy(ownerToken, "mem-e-" + suffix(), "CN_STOCK", CN_INSTRUMENT_ID);
        String bookPid = createBookWithMembers(ownerToken, member);

        mockMvc.perform(
                        delete("/api/v1/strategy-books/" + bookPid + "/members/" + member)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.code").value("FORBIDDEN"));

        mockMvc.perform(
                        delete("/api/v1/strategy-books/" + bookPid + "/members/not-a-uuid")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken))
                .andExpect(status().isBadRequest());
    }

    /** 删除组合：订单行保留且 book_id 解绑（无外键软引用），融合信号随外键级联消失。 */
    @Test
    void deleteBook_unbindsOrdersAndCascadeSignals() throws Exception {
        String token = loginAccessToken();
        String bookPid = createBook(token, "CN_STOCK", "PRIORITY");
        var book = bookRepository.findByPublicId(UUID.fromString(bookPid)).orElseThrow();

        jdbcTemplate.update(
                "INSERT INTO signals (book_id, instrument_id, \"interval\", side, strength, bar_time, "
                        + "runner_id, created_at) VALUES (?, 'CN:SPOT:000001.SZ', '1d', 'BUY', 0.5, ?, "
                        + "'book-delete-test', NOW())",
                book.getId(),
                java.sql.Timestamp.from(Instant.now().minusSeconds(30)));

        String accountPid = createAccount(token, "CN_STOCK");
        Account account = accountRepository.findByPublicId(UUID.fromString(accountPid)).orElseThrow();
        Order order =
                new Order(
                        UUID.randomUUID(),
                        account.getId(),
                        CN_INSTRUMENT_ID,
                        "BUY",
                        new BigDecimal("100"),
                        new BigDecimal("9.99"),
                        "FILLED",
                        "PAPER",
                        "book-ord-" + System.nanoTime(),
                        Instant.now(),
                        Instant.now());
        order.setBookId(book.getId());
        orderRepository.save(order);

        mockMvc.perform(
                        delete("/api/v1/strategy-books/" + bookPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        Order reloaded = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(reloaded.getBookId()).as("订单行保留且 book_id 必须解绑为 NULL").isNull();
        Integer signals = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM signals WHERE book_id = ?", Integer.class, book.getId());
        assertThat(signals).as("融合信号应随外键级联消失").isZero();
    }

    @Test
    void get_otherUsersBook_returns403() throws Exception {
        String ownerToken = loginAccessToken();
        String otherToken = registerAccessToken();

        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/strategy-books")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"私有","assetClass":"CN_STOCK","fusionPolicy":"SAME_DIRECTION_SUM"}
                                                """))
                        .andExpect(status().isCreated())
                        .andReturn();
        String publicId = jsonField(created, "publicId");

        mockMvc.perform(
                        get("/api/v1/strategy-books/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.code").value("FORBIDDEN"));
    }

    private String createBook(String token, String assetClass, String fusionPolicy) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/strategy-books")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"book-%s","assetClass":"%s","fusionPolicy":"%s"}
                                                """
                                                        .formatted(suffix(), assetClass, fusionPolicy)))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(created, "publicId");
    }

    /** 建带成员的组合（成员须为当前用户同名资产线的策略）。 */
    private String createBookWithMembers(String token, String... strategyPublicIds) throws Exception {
        StringBuilder members = new StringBuilder();
        for (int i = 0; i < strategyPublicIds.length; i++) {
            if (i > 0) {
                members.append(',');
            }
            members.append("{\"strategyPublicId\":\"").append(strategyPublicIds[i]).append('"');
            if (i > 0) {
                members.append(",\"sortOrder\":").append(i);
            }
            members.append('}');
        }
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/strategy-books")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"book-mem-%s","assetClass":"CN_STOCK",
                                                 "fusionPolicy":"PRIORITY","members":[%s]}
                                                """
                                                        .formatted(suffix(), members)))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.members", hasSize(strategyPublicIds.length)))
                        .andReturn();
        return jsonField(created, "publicId");
    }

    private String createAccount(String token, String assetClass) throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/paper/accounts")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"assetClass":"%s","cash":"10000"}
                                                """
                                                        .formatted(assetClass)))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(result, "publicId");
    }

    private String createActiveBinanceConnection(String token) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/exchange/connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"venue":"BINANCE","network":"TESTNET","label":"book-live",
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

    private String createActiveOkxConnection(String token) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/exchange/connections")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"venue":"OKX_DEMO","network":"TESTNET","label":"book-okx",
                                                 "permissions":"SPOT_TRADE",
                                                 "apiKey":"tp-test-key-%s","apiSecret":"tp-test-secret",
                                                 "passphrase":"tp-test-pass"}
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

    private String createStrategy(String token, String name, String assetClass, String instrumentId)
            throws Exception {
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"%s","assetClass":"%s","instrumentId":"%s",
                                                 "interval":"1d","dialect":"PYTHON",
                                                 "sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                                                """
                                                        .formatted(name, assetClass, instrumentId)))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(create, "publicId");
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
        String email = "book-it-" + UUID.randomUUID() + "@tradepulse.test";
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

    private static String suffix() {
        return UUID.randomUUID().toString().substring(0, 8);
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
