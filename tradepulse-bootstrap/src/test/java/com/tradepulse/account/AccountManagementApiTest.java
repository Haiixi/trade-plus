package com.tradepulse.account;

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
import java.util.Map;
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

import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 账户管理接口（需求 §4，API 契约见任务说明 §3.3）：三类账户创建校验、冻结解冻、
 * 金额调整与流水、交易所授权、options、旧接口新字段、密钥不外泄、连接绑定守卫。
 *
 * <p>测试库是持久化的 Testcontainers（TC_DAEMON）：账户 / 连接每次用例新建，
 * 断言按本次用例的 publicId 过滤，跨运行不受污染。
 */
@SpringBootTest
@AutoConfigureMockMvc
class AccountManagementApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String INSTRUMENT_CRYPTO = "BINANCE:SPOT:BTCUSDT";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private JsonMapper jsonMapper;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private ConnectionRepository connectionRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private StrategyAllocationRepository allocationRepository;

    @BeforeEach
    void ensureInstrument() {
        if (instrumentRepository.findByInstrumentId(INSTRUMENT_CRYPTO).isEmpty()) {
            Instant now = Instant.now();
            instrumentRepository.save(
                    new Instrument(
                            INSTRUMENT_CRYPTO,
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

    // ------------------------------------------------------------------
    // 1. options

    @Test
    void options_returnsFourVenuesAndDefaults() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(get("/api/v1/accounts/options").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.venues.length()").value(4))
                .andExpect(jsonPath("$.venues[0].venue").value("DEEPCOIN"))
                .andExpect(jsonPath("$.venues[0].nameZh").value("深币"))
                .andExpect(jsonPath("$.venues[0].requiresPassphrase").value(true))
                .andExpect(jsonPath("$.venues[0].verifySupported").value(false))
                .andExpect(jsonPath("$.venues[0].docUrl").value("https://www.deepcoin.com/docs/zh/authentication"))
                .andExpect(jsonPath("$.venues[0].helpUrl").value("https://eee.ip66h5.com/ps/zh/helpcenter/article/65"))
                .andExpect(jsonPath("$.venues[1].venue").value("BINANCE"))
                .andExpect(jsonPath("$.venues[1].requiresPassphrase").value(false))
                .andExpect(jsonPath("$.venues[1].verifySupported").value(true))
                .andExpect(jsonPath("$.venues[2].venue").value("OKX"))
                .andExpect(jsonPath("$.venues[3].venue").value("OKX_DEMO"))
                .andExpect(jsonPath("$.egressIps").isArray())
                .andExpect(jsonPath("$.defaultPaperCash").value("10000"))
                .andExpect(jsonPath("$.aShareOpen").value(false))
                .andExpect(jsonPath("$.liveTradingReady").value(false));
    }

    // ------------------------------------------------------------------
    // 2. 创建：自有 / 币圈模拟 / 币圈实盘

    @Test
    void createOwnAccount_cnStockThenCryptoMarket() throws Exception {
        String token = loginAccessToken();

        MvcResult cn = mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"category\":\"OWN\",\"assetClass\":\"CN_STOCK\","
                                                + "\"name\":\"自有A股账户\",\"cash\":\"5000.5\","
                                                + "\"notes\":\"第一笔\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.category").value("OWN"))
                .andExpect(jsonPath("$.mode").value("PAPER"))
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.assetClass").value("CN_STOCK"))
                .andExpect(jsonPath("$.currency").value("CNY"))
                .andExpect(jsonPath("$.cash").value("5000.5"))
                .andExpect(jsonPath("$.balanceSource").value("SYSTEM"))
                .andExpect(jsonPath("$.venue").value(nullValue()))
                .andExpect(jsonPath("$.authStatus").value(nullValue()))
                .andExpect(jsonPath("$.allocatedAmount").value("0"))
                .andExpect(jsonPath("$.updatedAt").isNotEmpty())
                .andReturn();

        mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"category\":\"OWN\",\"assetClass\":\"CRYPTO\","
                                                + "\"name\":\"自有币圈账户\",\"cash\":\"888\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.currency").value("USDT"))
                .andExpect(jsonPath("$.assetClass").value("CRYPTO"));

        String publicId = jsonField(cn, "publicId");
        mockMvc.perform(get("/api/v1/accounts/" + publicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.name").value("自有A股账户"))
                .andExpect(jsonPath("$.notes").value("第一笔"));

        // 创建写一条 INITIAL 流水
        mockMvc.perform(get("/api/v1/accounts/" + publicId + "/cash-ledger").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(1))
                .andExpect(jsonPath("$.items[0].type").value("INITIAL"))
                .andExpect(jsonPath("$.items[0].amount").value("5000.5"))
                .andExpect(jsonPath("$.items[0].balanceAfter").value("5000.5"))
                .andExpect(jsonPath("$.items[0].note").value("初始资金"));
    }

    @Test
    void createCryptoPaperAccount() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"category\":\"CRYPTO\",\"venue\":\"BINANCE\","
                                                + "\"name\":\"币圈模拟\",\"cash\":\"10000\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.category").value("CRYPTO"))
                .andExpect(jsonPath("$.mode").value("PAPER"))
                .andExpect(jsonPath("$.venue").value("BINANCE"))
                .andExpect(jsonPath("$.assetClass").value("CRYPTO"))
                .andExpect(jsonPath("$.currency").value("USDT"))
                .andExpect(jsonPath("$.balanceSource").value("SYSTEM"))
                .andExpect(jsonPath("$.authStatus").value(nullValue()));
    }

    @Test
    void createLiveAccount_deepcoinThreeKeys() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        liveBody("DEEPCOIN", "深币实盘",
                                                " key-" + System.nanoTime(),
                                                "secret-" + System.nanoTime(),
                                                "pass-" + System.nanoTime())))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.mode").value("LIVE"))
                .andExpect(jsonPath("$.category").value("CRYPTO"))
                .andExpect(jsonPath("$.venue").value("DEEPCOIN"))
                .andExpect(jsonPath("$.balanceSource").value("MANUAL"))
                .andExpect(jsonPath("$.authStatus").value("PENDING"))
                .andExpect(jsonPath("$.authVerifiedAt").value(nullValue()))
                // 密钥字段与明文不得出现在任何响应里
                .andExpect(jsonPath("$..apiKey").doesNotExist())
                .andExpect(jsonPath("$..apiSecret").doesNotExist())
                .andExpect(jsonPath("$..passphrase").doesNotExist());
    }

    @Test
    void createLiveAccount_binanceTwoKeys() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"category\":\"CRYPTO\",\"mode\":\"LIVE\",\"venue\":\"BINANCE\","
                                                + "\"name\":\"币安实盘\",\"cash\":\"200\","
                                                + "\"authorization\":{\"apiKey\":\"k-" + System.nanoTime()
                                                + "\",\"apiSecret\":\"s-" + System.nanoTime() + "\"}}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.venue").value("BINANCE"))
                .andExpect(jsonPath("$.authStatus").value("PENDING"));
    }

    @Test
    void createLiveAccount_deepcoinWithoutPassphrase_rejected() throws Exception {
        String token = loginAccessToken();

        mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"category\":\"CRYPTO\",\"mode\":\"LIVE\",\"venue\":\"DEEPCOIN\","
                                                + "\"name\":\"深币缺passphrase\",\"cash\":\"100\","
                                                + "\"authorization\":{\"apiKey\":\"k\",\"apiSecret\":\"s\"}}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(containsPassphrase()));
    }

    @Test
    void createLiveAccount_reuseConnection_thenAccountDeleteClearsIt() throws Exception {
        String token = loginAccessToken();
        String apiKey = "tp-key-" + System.nanoTime();
        String apiSecret = "tp-secret-" + System.nanoTime();

        // 先在设置页建连接（用户级、未绑定）
        MvcResult connectionResult = mockMvc.perform(
                        post("/api/v1/exchange/connections").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"venue\":\"BINANCE\",\"network\":\"TESTNET\",\"label\":\"复用连接\","
                                                + "\"permissions\":\"SPOT_READ,SPOT_TRADE\","
                                                + "\"apiKey\":\"" + apiKey + "\",\"apiSecret\":\"" + apiSecret + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        String connectionPublicId = jsonField(connectionResult, "publicId");

        MvcResult accountResult = mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"category\":\"CRYPTO\",\"mode\":\"LIVE\",\"venue\":\"BINANCE\","
                                                + "\"name\":\"复用连接实盘\",\"cash\":\"300\","
                                                + "\"connectionPublicId\":\"" + connectionPublicId + "\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.authStatus").value("PENDING"))
                .andReturn();
        String accountPublicId = jsonField(accountResult, "publicId");

        Connection connection = connectionRepository.findByPublicId(UUID.fromString(connectionPublicId)).orElseThrow();
        Account account = accountRepository.findByPublicId(UUID.fromString(accountPublicId)).orElseThrow();
        assertThat(connection.getAccountId()).isEqualTo(account.getId());

        // 已绑定账户的连接不能从设置页删除
        mockMvc.perform(delete("/api/v1/exchange/connections/" + connectionPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.messageZh").value("该交易所连接已绑定账户，请在账户中重新授权，或删除账户"));

        // 删除实盘账户 → 绑定的连接（与密文）一并清除
        mockMvc.perform(delete("/api/v1/paper/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
        assertThat(connectionRepository.findByPublicId(UUID.fromString(connectionPublicId))).isEmpty();
        assertThat(connectionRepository.findByAccountId(account.getId())).isEmpty();
    }

    @Test
    void createLiveAccount_reuseConnectionTwice_rejected() throws Exception {
        String token = loginAccessToken();
        String connectionPublicId = createConnection(token, "OKX", "TESTNET", "pass-" + System.nanoTime());

        mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"category\":\"CRYPTO\",\"mode\":\"LIVE\",\"venue\":\"OKX\","
                                                + "\"name\":\"复用一\",\"cash\":\"100\","
                                                + "\"connectionPublicId\":\"" + connectionPublicId + "\"}"))
                .andExpect(status().isCreated());

        mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"category\":\"CRYPTO\",\"mode\":\"LIVE\",\"venue\":\"OKX\","
                                                + "\"name\":\"复用二\",\"cash\":\"100\","
                                                + "\"connectionPublicId\":\"" + connectionPublicId + "\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value("所选交易所连接已绑定其他账户"));
    }

    // ------------------------------------------------------------------
    // 2b. 账户手续费率（A02）

    @Test
    void createAccount_withFeeRateEchoesIt() throws Exception {
        String token = loginAccessToken();

        MvcResult created = mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"category\":\"CRYPTO\",\"venue\":\"BINANCE\","
                                        + "\"name\":\"费率账户\",\"cash\":\"10000\","
                                        + "\"feeRate\":\"0.001\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.feeRate").value("0.001"))
                .andReturn();
        String publicId = jsonField(created, "publicId");

        mockMvc.perform(get("/api/v1/accounts/" + publicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.feeRate").value("0.001"));

        // 未设置时响应为 null
        mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"category\":\"CRYPTO\",\"venue\":\"BINANCE\","
                                        + "\"name\":\"无费率账户\",\"cash\":\"10000\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.feeRate").value(nullValue()));
    }

    @Test
    void createAccount_invalidFeeRate_rejectedWithChineseMessage() throws Exception {
        String token = loginAccessToken();

        for (String invalid : new String[] {"abc", "-0.1", "1", "1.5", "0.123456789"}) {
            mockMvc.perform(post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                            .contentType(MediaType.APPLICATION_JSON)
                            .content("{\"category\":\"CRYPTO\",\"venue\":\"BINANCE\","
                                    + "\"name\":\"非法费率\",\"cash\":\"10000\","
                                    + "\"feeRate\":\"" + invalid + "\"}"))
                    .andExpect(status().isBadRequest())
                    .andExpect(jsonPath("$.messageZh").isNotEmpty())
                    .andExpect(jsonPath("$.messageZh").value(containsString("feeRate")));
        }
    }

    @Test
    void patch_feeRate_setClearAndOmitSemantics() throws Exception {
        String token = loginAccessToken();
        String accountPublicId = createCryptoPaperAccount(token, "费率修改账户");

        // 设置
        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"feeRate\":\"0.0012\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.feeRate").value("0.0012"));

        // 只改 notes：feeRate 不出现 → 保持
        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"notes\":\"不动费率\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.feeRate").value("0.0012"));

        // 显式 null 清除
        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"feeRate\":null}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.feeRate").value(nullValue()));

        // 再次设置后用空串清除
        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"feeRate\":\"0.0007\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.feeRate").value("0.0007"));
        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"feeRate\":\"\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.feeRate").value(nullValue()));

        // 非法值 → 400 且中文
        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"feeRate\":\"abc\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(containsString("feeRate")));
        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"feeRate\":\"1\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(containsString("小于 1")));
        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"feeRate\":\"0.123456789\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(containsString("8 位小数")));

        // 8 位小数允许
        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"feeRate\":\"0.12345678\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.feeRate").value("0.12345678"));
    }

    @Test
    void patch_feeRate_byOtherUser_forbidden() throws Exception {
        String token = loginAccessToken();
        String otherToken = registerAndLogin();
        String accountPublicId = createCryptoPaperAccount(token, "费率跨用户账户");

        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"feeRate\":\"0.001\"}"))
                .andExpect(status().isForbidden());
    }

    // ------------------------------------------------------------------
    // 3. 创建校验

    @Test
    void createValidation_rejections() throws Exception {
        String token = loginAccessToken();

        // A 股暂未开放
        mockMvc.perform(post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"category\":\"A_SHARE\",\"name\":\"A股\",\"cash\":\"100\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(containsAShareClosed()));

        // 自有账户只能模拟
        mockMvc.perform(post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"category\":\"OWN\",\"mode\":\"LIVE\",\"assetClass\":\"CN_STOCK\","
                                + "\"name\":\"自有实盘\",\"cash\":\"100\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value("自有账户只能选择模拟"));

        // name 必填
        mockMvc.perform(post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"category\":\"OWN\",\"assetClass\":\"CN_STOCK\",\"cash\":\"100\"}"))
                .andExpect(status().isBadRequest());

        // 币圈必须选交易所
        mockMvc.perform(post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"category\":\"CRYPTO\",\"name\":\"缺交易所\",\"cash\":\"100\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value("币圈账户必须选择交易所"));

        // OWN 缺 assetClass
        mockMvc.perform(post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"category\":\"OWN\",\"name\":\"缺市场\",\"cash\":\"100\"}"))
                .andExpect(status().isBadRequest());

        // 实盘缺授权
        mockMvc.perform(post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"category\":\"CRYPTO\",\"mode\":\"LIVE\",\"venue\":\"BINANCE\","
                                + "\"name\":\"缺授权\",\"cash\":\"100\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value("实盘账户必须填写交易所授权信息"));

        // 非币圈传了交易所
        mockMvc.perform(post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"category\":\"OWN\",\"assetClass\":\"CN_STOCK\",\"venue\":\"BINANCE\","
                                + "\"name\":\"多余交易所\",\"cash\":\"100\"}"))
                .andExpect(status().isBadRequest());
    }

    // ------------------------------------------------------------------
    // 4. 旧接口带出新字段，存量语义不变

    @Test
    void oldPaperEndpoints_carryNewFields_withLegacySemantics() throws Exception {
        String token = loginAccessToken();

        MvcResult created = mockMvc.perform(
                        post("/api/v1/paper/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"assetClass\":\"CN_STOCK\",\"cash\":\"10000\"}"))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.category").value("OWN"))
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.balanceSource").value("SYSTEM"))
                .andExpect(jsonPath("$.frozenAt").value(nullValue()))
                .andExpect(jsonPath("$.frozenReason").value(nullValue()))
                .andExpect(jsonPath("$.authStatus").value(nullValue()))
                .andExpect(jsonPath("$.updatedAt").isNotEmpty())
                // 旧字段不变
                .andExpect(jsonPath("$.mode").value("PAPER"))
                .andExpect(jsonPath("$.currency").value("CNY"))
                .andReturn();
        String publicId = jsonField(created, "publicId");

        mockMvc.perform(get("/api/v1/paper/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.publicId=='" + publicId + "')].category").value("OWN"))
                .andExpect(jsonPath("$.items[?(@.publicId=='" + publicId + "')].status").value("ACTIVE"));

        mockMvc.perform(get("/api/v1/paper/accounts/" + publicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.category").value("OWN"))
                .andExpect(jsonPath("$.balanceSource").value("SYSTEM"))
                .andExpect(jsonPath("$.feeRate").value(nullValue()));
    }

    /** 旧接口的列表与详情带出 feeRate（前端列表走旧接口）。 */
    @Test
    void oldPaperEndpoints_carryFeeRate() throws Exception {
        String token = loginAccessToken();
        String accountPublicId = createCryptoPaperAccountWithFeeRate(token, "旧接口费率账户", "0.0009");

        mockMvc.perform(get("/api/v1/paper/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[?(@.publicId=='" + accountPublicId + "')].feeRate",
                        org.hamcrest.Matchers.hasItem("0.0009")));

        mockMvc.perform(get("/api/v1/paper/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.feeRate").value("0.0009"));
    }

    // ------------------------------------------------------------------
    // 5. 冻结与解冻

    @Test
    void freeze_cancelsPaperNewOrders_blocksOpening_allowsReducing() throws Exception {
        String token = loginAccessToken();
        String accountPublicId = createCryptoPaperAccount(token, "冻结模拟账户");
        Long accountId = accountRepository.findByPublicId(UUID.fromString(accountPublicId)).orElseThrow().getId();

        String orderPublicId = placePaperOrder(token, accountPublicId, "BUY", "1", "100");
        seedPosition(accountId, "2");

        MvcResult frozen = mockMvc.perform(
                        post("/api/v1/accounts/" + accountPublicId + "/freeze").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"reason\":\"暂停观察\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("FROZEN"))
                .andExpect(jsonPath("$.frozenReason").value("暂停观察"))
                .andExpect(jsonPath("$.frozenAt").isNotEmpty())
                .andExpect(jsonPath("$.cancelledOrders").value(1))
                .andExpect(jsonPath("$.liveOpenOrders").value(0))
                .andExpect(jsonPath("$..apiKey").doesNotExist())
                .andReturn();
        assertThat(jsonField(frozen, "status")).isEqualTo("FROZEN");

        // NEW 模拟单被撤销
        Order order = orderRepository.findByPublicId(UUID.fromString(orderPublicId)).orElseThrow();
        assertThat(order.getStatus()).isEqualTo("CANCELLED");

        // 冻结后开仓被闸门拦截（422）
        mockMvc.perform(post("/api/v1/paper/orders").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountPublicId, "BUY", "1", "100")))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.messageZh").value(org.hamcrest.Matchers.containsString("账户已冻结")));

        // 减仓放行
        mockMvc.perform(post("/api/v1/paper/orders").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountPublicId, "SELL", "1", "100")))
                .andExpect(status().isCreated());

        // 冻结中不能调金额、重复冻结 409、删除 409
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"DEPOSIT\",\"amount\":\"100\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(org.hamcrest.Matchers.containsString("已冻结")));
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/freeze").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{}"))
                .andExpect(status().isConflict());
        mockMvc.perform(delete("/api/v1/paper/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.messageZh").value("账户已冻结，请先解冻后再删除"));

        // 冻结中允许改名 / 备注
        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"name\":\"冻结中改名\",\"notes\":\"冻结中备注\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.name").value("冻结中改名"))
                .andExpect(jsonPath("$.notes").value("冻结中备注"));
    }

    @Test
    void freeze_countsLiveOrdersWithoutTouchingThem() throws Exception {
        String token = loginAccessToken();
        String accountPublicId = createCryptoPaperAccount(token, "实盘挂单账户");
        Account account = accountRepository.findByPublicId(UUID.fromString(accountPublicId)).orElseThrow();

        Instant now = Instant.now();
        orderRepository.save(new Order(
                UUID.randomUUID(), account.getId(), INSTRUMENT_CRYPTO, "BUY",
                new BigDecimal("1"), new BigDecimal("100"), "NEW", "LIVE",
                "live-cl-" + System.nanoTime(), now, now));

        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/freeze").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.cancelledOrders").value(0))
                .andExpect(jsonPath("$.liveOpenOrders").value(1));
    }

    @Test
    void unfreeze_restoresAccount_andAllowsOpeningAgain() throws Exception {
        String token = loginAccessToken();
        String accountPublicId = createCryptoPaperAccount(token, "解冻账户");

        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/freeze").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"reason\":\"暂停观察\"}"))
                .andExpect(status().isOk());

        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/unfreeze").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"))
                .andExpect(jsonPath("$.frozenAt").value(nullValue()))
                .andExpect(jsonPath("$.frozenReason").value(nullValue()));

        mockMvc.perform(post("/api/v1/paper/orders").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountPublicId, "BUY", "1", "100")))
                .andExpect(status().isCreated());

        // 未冻结的账户再解冻 → 409
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/unfreeze").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isConflict());
    }

    @Test
    void unfreeze_liveAccount_requiresVerifiedAuthorization() throws Exception {
        String token = loginAccessToken();
        String accountPublicId = createLiveAccount(token, "BINANCE", "实盘解冻账户");

        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/freeze").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{}"))
                .andExpect(status().isOk());

        // 授权还是 PENDING → 解冻拒绝
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/unfreeze").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(org.hamcrest.Matchers.containsString("交易所授权")));

        // 校验通过（ACTIVE）后可解冻
        Account account = accountRepository.findByPublicId(UUID.fromString(accountPublicId)).orElseThrow();
        Connection connection = connectionRepository.findByAccountId(account.getId()).orElseThrow();
        connection.setStatus("ACTIVE");
        connectionRepository.save(connection);

        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/unfreeze").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("ACTIVE"));
    }

    // ------------------------------------------------------------------
    // 6. 金额与流水

    @Test
    void cash_depositWithdrawReset_withConstraints() throws Exception {
        String token = loginAccessToken();
        String accountPublicId = createOwnAccount(token, "金额账户", "1000");
        Account account = accountRepository.findByPublicId(UUID.fromString(accountPublicId)).orElseThrow();

        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"DEPOSIT\",\"amount\":\"500\",\"note\":\"补仓\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.cash").value("1500"))
                .andExpect(jsonPath("$..apiKey").doesNotExist());

        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"WITHDRAW\",\"amount\":\"200\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.cash").value("1300"));

        // 余额不足
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"WITHDRAW\",\"amount\":\"9999\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(org.hamcrest.Matchers.containsString("余额不足")));

        // RESET
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"RESET\",\"amount\":\"800\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.cash").value("800"));

        // 非法输入
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"RESET\",\"amount\":\"-1\"}"))
                .andExpect(status().isBadRequest());
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"DEPOSIT\",\"amount\":\"0\"}"))
                .andExpect(status().isBadRequest());
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"BOGUS\",\"amount\":\"1\"}"))
                .andExpect(status().isBadRequest());

        // 流水：INITIAL + DEPOSIT + WITHDRAW + RESET，时间倒序
        mockMvc.perform(get("/api/v1/accounts/" + accountPublicId + "/cash-ledger").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.total").value(4))
                .andExpect(jsonPath("$.items[0].type").value("RESET"))
                .andExpect(jsonPath("$.items[0].amount").value("-500"))
                .andExpect(jsonPath("$.items[0].balanceAfter").value("800"))
                .andExpect(jsonPath("$.items[1].type").value("WITHDRAW"))
                .andExpect(jsonPath("$.items[1].amount").value("-200"))
                .andExpect(jsonPath("$.items[2].type").value("DEPOSIT"))
                .andExpect(jsonPath("$.items[2].amount").value("500"))
                .andExpect(jsonPath("$.items[2].balanceAfter").value("1500"))
                .andExpect(jsonPath("$.items[2].note").value("补仓"))
                .andExpect(jsonPath("$.items[3].type").value("INITIAL"));
    }

    @Test
    void cash_withdrawOrReset_belowAllocated_rejected() throws Exception {
        String token = loginAccessToken();
        String accountPublicId = createOwnAccount(token, "已分配账户", "2000");
        Account account = accountRepository.findByPublicId(UUID.fromString(accountPublicId)).orElseThrow();

        Strategy strategy = new Strategy(
                UUID.randomUUID(), account.getUserId(), "分配策略-" + System.nanoTime(), "CN_STOCK",
                "CN:SPOT:000001.SZ", "1d", "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(Map.of("mode", "OFF"));
        strategy = strategyRepository.save(strategy);
        allocationRepository.save(StrategyAllocation.of(
                account.getUserId(), account.getId(), strategy.getId(), new BigDecimal("1000"), null));

        // 出金后余额（2000-1500=500）低于已分配 1000 → 拒绝
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"WITHDRAW\",\"amount\":\"1500\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(
                        org.hamcrest.Matchers.containsString("已分配给策略的资金（已分配 1000）")));

        // 重置到 500 < 已分配 1000 → 拒绝
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"RESET\",\"amount\":\"500\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(
                        org.hamcrest.Matchers.containsString("已分配给策略的资金")));

        // 出金到不低于已分配 → 放行（2000-1000=1000）
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"WITHDRAW\",\"amount\":\"1000\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.cash").value("1000"))
                .andExpect(jsonPath("$.allocatedAmount").value("1000"));
    }

    @Test
    void cash_liveAccount_onlyResetAllowed() throws Exception {
        String token = loginAccessToken();
        String accountPublicId = createLiveAccount(token, "BINANCE", "实盘金额账户");

        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"DEPOSIT\",\"amount\":\"100\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value("实盘账户余额以交易所为准，只能手动重设"));

        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"WITHDRAW\",\"amount\":\"50\"}"))
                .andExpect(status().isBadRequest());

        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"type\":\"RESET\",\"amount\":\"123.45\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.cash").value("123.45"));
    }

    @Test
    void cashLedger_pagination_descOrder() throws Exception {
        String token = loginAccessToken();
        String accountPublicId = createOwnAccount(token, "流水分页账户", "100");

        for (int i = 1; i <= 3; i++) {
            mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/cash").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                            .contentType(MediaType.APPLICATION_JSON)
                            .content("{\"type\":\"DEPOSIT\",\"amount\":\"" + i + "\"}"))
                    .andExpect(status().isOk());
        }

        mockMvc.perform(get("/api/v1/accounts/" + accountPublicId + "/cash-ledger")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .param("page", "0")
                                .param("size", "2"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.page").value(0))
                .andExpect(jsonPath("$.size").value(2))
                .andExpect(jsonPath("$.total").value(4))
                .andExpect(jsonPath("$.items.length()").value(2))
                .andExpect(jsonPath("$.items[0].type").value("DEPOSIT"))
                .andExpect(jsonPath("$.items[0].amount").value("3"));
    }

    // ------------------------------------------------------------------
    // 7. 名称与备注

    @Test
    void patch_nameAndNotes_semantics() throws Exception {
        String token = loginAccessToken();
        String accountPublicId = createOwnAccount(token, "改名账户", "100");

        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"name\":\"新名字\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.name").value("新名字"))
                .andExpect(jsonPath("$.notes").value(nullValue()));

        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"notes\":\"重要账户\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.notes").value("重要账户"))
                .andExpect(jsonPath("$.name").value("新名字"));

        // 传 null 清空备注
        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"notes\":null}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.notes").value(nullValue()))
                .andExpect(jsonPath("$.name").value("新名字"));

        // 两项都没有 → 400；name 空串 → 400
        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{}"))
                .andExpect(status().isBadRequest());
        mockMvc.perform(patch("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"name\":\"\"}"))
                .andExpect(status().isBadRequest());
    }

    // ------------------------------------------------------------------
    // 8. 授权

    @Test
    void authorization_updateAndVerify_deepcoinTestnetRejectedWithoutNetwork() throws Exception {
        String token = loginAccessToken();
        String accountPublicId = createLiveAccount(token, "DEEPCOIN", "授权账户");

        // PAPER 账户不能配授权
        String paperAccount = createCryptoPaperAccount(token, "模拟无授权");
        mockMvc.perform(put("/api/v1/accounts/" + paperAccount + "/authorization").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(authBody("k-" + System.nanoTime(), "s-" + System.nanoTime(), null)))
                .andExpect(status().isBadRequest());

        // 深币缺 passphrase → 400
        mockMvc.perform(put("/api/v1/accounts/" + accountPublicId + "/authorization").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"apiKey\":\"dc-0\",\"apiSecret\":\"ds-0\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value(containsPassphrase()));

        // 更新授权（三项齐全 + TESTNET）→ PENDING；深币没有已核实测试网，校验不访问外网直接拒绝
        mockMvc.perform(put("/api/v1/accounts/" + accountPublicId + "/authorization").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"apiKey\":\"dc-key-" + System.nanoTime()
                                + "\",\"apiSecret\":\"dc-sec-" + System.nanoTime()
                                + "\",\"passphrase\":\"dc-pass-" + System.nanoTime()
                                + "\",\"network\":\"TESTNET\"}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.authStatus").value("PENDING"))
                .andExpect(jsonPath("$..apiKey").doesNotExist())
                .andExpect(jsonPath("$..apiSecret").doesNotExist())
                .andExpect(jsonPath("$..passphrase").doesNotExist());

        Account account = accountRepository.findByPublicId(UUID.fromString(accountPublicId)).orElseThrow();
        Connection connection = connectionRepository.findByAccountId(account.getId()).orElseThrow();
        assertThat(connection.getVenue()).isEqualTo("DEEPCOIN");
        assertThat(connection.getAccountId()).isEqualTo(account.getId());
        assertThat(connection.getStatus()).isEqualTo("PENDING");

        // 校验 → INVALID + VENUE_NETWORK_UNSUPPORTED（零外网请求）
        mockMvc.perform(post("/api/v1/accounts/" + accountPublicId + "/authorization/verify").header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.authStatus").value("INVALID"))
                .andExpect(jsonPath("$.statusReason").value("VENUE_NETWORK_UNSUPPORTED"))
                .andExpect(jsonPath("$.verified").value(false))
                .andExpect(jsonPath("$.authError").value(
                        org.hamcrest.Matchers.containsString("VENUE_NETWORK_UNSUPPORTED")));

        connection = connectionRepository.findByAccountId(account.getId()).orElseThrow();
        assertThat(connection.getStatus()).isEqualTo("INVALID");
        assertThat(connection.getStatusReason()).isEqualTo("VENUE_NETWORK_UNSUPPORTED");

        mockMvc.perform(get("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.authStatus").value("INVALID"))
                .andExpect(jsonPath("$..passphrase").doesNotExist());
    }

    // ------------------------------------------------------------------
    // 9. LIVE 账户只能下实盘单

    @Test
    void liveAccount_rejectsPaperOrder() throws Exception {
        String token = loginAccessToken();
        String accountPublicId = createLiveAccount(token, "BINANCE", "实盘拒模拟单");

        mockMvc.perform(post("/api/v1/paper/orders").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(orderBody(accountPublicId, "BUY", "1", "100")))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.messageZh").value("实盘账户只能下实盘单；模拟交易请使用模拟账户"));
    }

    // ------------------------------------------------------------------
    // 10. 多用户隔离

    @Test
    void crossUserAccess_forbidden_orNotFound() throws Exception {
        String token = loginAccessToken();
        String otherToken = registerAndLogin();

        String accountPublicId = createOwnAccount(token, "隔离账户", "100");

        // 别人登录访问 → 403
        mockMvc.perform(get("/api/v1/accounts/" + accountPublicId).header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isForbidden());

        // 不存在 → 404
        mockMvc.perform(get("/api/v1/accounts/" + UUID.randomUUID()).header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
    }

    // ------------------------------------------------------------------
    // helpers

    private static org.hamcrest.Matcher<String> containsPassphrase() {
        return org.hamcrest.Matchers.containsString("passphrase");
    }

    private static org.hamcrest.Matcher<String> containsAShareClosed() {
        return org.hamcrest.Matchers.containsString("A股账户暂未开放");
    }

    private static String liveBody(String venue, String name, String apiKey, String apiSecret, String passphrase) {
        return "{\"category\":\"CRYPTO\",\"mode\":\"LIVE\",\"venue\":\"" + venue
                + "\",\"name\":\"" + name + "\",\"cash\":\"100\","
                + "\"authorization\":{\"apiKey\":\"" + apiKey.trim() + "\",\"apiSecret\":\"" + apiSecret
                + "\",\"passphrase\":\"" + passphrase + "\"}}";
    }

    private static String authBody(String apiKey, String apiSecret, String passphrase) {
        StringBuilder sb = new StringBuilder();
        sb.append("{\"apiKey\":\"").append(apiKey).append("\",\"apiSecret\":\"").append(apiSecret).append("\"");
        if (passphrase != null) {
            sb.append(",\"passphrase\":\"").append(passphrase).append("\"");
        }
        sb.append("}");
        return sb.toString();
    }

    private static String orderBody(String accountPublicId, String side, String quantity, String price) {
        return "{\"accountPublicId\":\"" + accountPublicId + "\",\"instrumentId\":\"" + INSTRUMENT_CRYPTO
                + "\",\"side\":\"" + side + "\",\"quantity\":\"" + quantity + "\",\"price\":\"" + price + "\"}";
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

    private String registerAndLogin() throws Exception {
        String email = "acc-mgmt-" + System.nanoTime() + "@tradepulse.local";
        MvcResult registered =
                mockMvc.perform(
                                post("/api/v1/auth/register")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"email\":\"" + email + "\",\"password\":\"123456\"}"))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(registered, "accessToken");
    }

    private String createOwnAccount(String token, String name, String cash) throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"category\":\"OWN\",\"assetClass\":\"CN_STOCK\",\"name\":\""
                                        + name + "\",\"cash\":\"" + cash + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private String createCryptoPaperAccount(String token, String name) throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"category\":\"CRYPTO\",\"venue\":\"BINANCE\",\"name\":\""
                                        + name + "\",\"cash\":\"10000\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private String createCryptoPaperAccountWithFeeRate(String token, String name, String feeRate)
            throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"category\":\"CRYPTO\",\"venue\":\"BINANCE\",\"name\":\""
                                        + name + "\",\"cash\":\"10000\",\"feeRate\":\"" + feeRate + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private String createLiveAccount(String token, String venue, String name) throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/accounts").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(liveBody(venue, name,
                                        "key-" + System.nanoTime(),
                                        "secret-" + System.nanoTime(),
                                        "pass-" + System.nanoTime())))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private String createConnection(String token, String venue, String network, String passphrase) throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/exchange/connections").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"venue\":\"" + venue + "\",\"network\":\"" + network
                                                + "\",\"permissions\":\"SPOT_READ,SPOT_TRADE\","
                                                + "\"apiKey\":\"ck-" + System.nanoTime()
                                                + "\",\"apiSecret\":\"cs-" + System.nanoTime()
                                                + "\",\"passphrase\":\"" + passphrase + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private String placePaperOrder(String token, String accountPublicId, String side, String quantity, String price)
            throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/paper/orders").header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(orderBody(accountPublicId, side, quantity, price)))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private void seedPosition(Long accountId, String quantity) {
        positionRepository.save(new Position(
                accountId,
                INSTRUMENT_CRYPTO,
                new BigDecimal(quantity),
                new BigDecimal("100"),
                null));
    }

    private String jsonField(MvcResult result, String field) throws Exception {
        JsonNode root = jsonMapper.readTree(result.getResponse().getContentAsString());
        JsonNode value = root.get(field);
        if (value == null || value.isNull()) {
            throw new IllegalStateException("Field not found: " + field
                    + " in " + result.getResponse().getContentAsString());
        }
        return value.asString();
    }
}
