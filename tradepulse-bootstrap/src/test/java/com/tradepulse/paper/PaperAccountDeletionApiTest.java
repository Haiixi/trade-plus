package com.tradepulse.paper;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.patch;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Instant;
import java.util.LinkedHashMap;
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

import com.tradepulse.book.domain.Book;
import com.tradepulse.book.repo.BookRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;

/**
 * 删除模拟账户的级联与软引用清理（需求 D11）：
 * 绑定该账户且启用执行的组合先停用执行（否则库级 SET NULL 违反
 * chk_strategy_books_execution_account → 500）；PAPER 订阅与遗留策略 execution_json
 * 的 accountPublicId 软引用重置为 OFF，不留悬空引用。
 */
@SpringBootTest
@AutoConfigureMockMvc
class PaperAccountDeletionApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String INSTRUMENT_ID = "CN:SPOT:000001.SZ";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private BookRepository bookRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private StrategySubscriptionRepository subscriptionRepository;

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

    /**
     * 启用执行并绑定该账户的组合：删除账户必须 204（修复前库级 SET NULL 触发
     * CHECK chk_strategy_books_execution_account 违例 500），组合执行停用、账户解绑、行保留。
     */
    @Test
    void deleteAccount_boundExecutionBook_disablesExecution() throws Exception {
        String token = loginAccessToken();
        String bookPid = createBook(token);
        String accountPid = createPaperAccount(token);
        mockMvc.perform(
                        patch("/api/v1/strategy-books/" + bookPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"executionEnabled":true,"accountPublicId":"%s","executionMode":"PAPER"}
                                        """
                                                .formatted(accountPid)))
                .andExpect(status().isOk());

        // 修复前：strategy_books.account_id ON DELETE SET NULL + CHECK（enabled 要求 account 非空）→ 500
        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        Book book = bookRepository.findByPublicId(UUID.fromString(bookPid)).orElseThrow();
        assertThat(book.isExecutionEnabled()).as("组合执行应被停用").isFalse();
        assertThat(book.getAccountId()).as("组合应与账户解绑").isNull();
    }

    /** PAPER 订阅引用该账户：删除账户后订阅执行配置重置为 OFF，不静默失效。 */
    @Test
    void deleteAccount_resetsPaperSubscriptionToOff() throws Exception {
        String token = loginAccessToken();
        String strategyPid = createStrategy(token);
        String subPid = createSubscription(token, strategyPid);
        String accountPid = createPaperAccount(token);

        mockMvc.perform(
                        put("/api/v1/strategy-subscriptions/" + subPid + "/execution")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"mode":"PAPER","accountPublicId":"%s","qty":"100"}
                                        """
                                                .formatted(accountPid)))
                .andExpect(status().isOk());

        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        var subscription =
                subscriptionRepository.findByPublicId(UUID.fromString(subPid)).orElseThrow();
        assertThat(subscription.getExecutionJson().get("mode")).as("订阅执行模式应重置为 OFF").isEqualTo("OFF");
        assertThat(subscription.getExecutionJson())
                .as("订阅不应再引用已删除的账户")
                .doesNotContainKey("accountPublicId");
    }

    /** 遗留 strategies.execution_json 的 accountPublicId 软引用：同样重置为 OFF（Python 回退读取）。 */
    @Test
    void deleteAccount_resetsLegacyStrategyExecutionToOff() throws Exception {
        String token = loginAccessToken();
        String strategyPid = createStrategy(token);
        String accountPid = createPaperAccount(token);
        // 遗留列不再有 API 写入口（updateExecution 已指向订阅），夹具直接按实体写入
        Strategy strategy = strategyRepository.findByPublicId(UUID.fromString(strategyPid)).orElseThrow();
        Map<String, Object> legacy = new LinkedHashMap<>();
        legacy.put("mode", "PAPER");
        legacy.put("accountPublicId", accountPid);
        legacy.put("qty", "100");
        strategy.setExecutionJson(legacy);
        strategyRepository.save(strategy);

        mockMvc.perform(
                        delete("/api/v1/paper/accounts/" + accountPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        Strategy reloaded = strategyRepository.findByPublicId(UUID.fromString(strategyPid)).orElseThrow();
        assertThat(reloaded.getExecutionJson().get("mode")).as("遗留执行配置应重置为 OFF").isEqualTo("OFF");
        assertThat(reloaded.getExecutionJson())
                .as("遗留配置不应再引用已删除的账户")
                .doesNotContainKey("accountPublicId");
    }

    // ------------------------------------------------------------------
    // helpers

    private String createBook(String token) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/strategy-books")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"acct-del-book-%s","assetClass":"CN_STOCK","fusionPolicy":"PRIORITY"}
                                                """
                                                        .formatted(System.nanoTime())))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(created, "publicId");
    }

    private String createStrategy(String token) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"acct-del-strategy-%s","assetClass":"CN_STOCK",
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
