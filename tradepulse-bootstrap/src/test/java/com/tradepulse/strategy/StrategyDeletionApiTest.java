package com.tradepulse.strategy;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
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
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.book.domain.Book;
import com.tradepulse.book.domain.BookMember;
import com.tradepulse.book.repo.BookMemberRepository;
import com.tradepulse.book.repo.BookRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.repo.StrategyVersionRepository;
import com.tradepulse.strategy.service.PlatformStrategySeeder;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;

/**
 * 策略删除（D11 全量 + C.6 守卫）：带已完成回测结果的策略可删（修复前外键违例 500）、
 * 全量级联、订单/持仓解绑保留、越权 404、平台策略可删（事务内回滚）、重复删除 404。
 */
@SpringBootTest
@AutoConfigureMockMvc
class StrategyDeletionApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String INSTRUMENT_ID = "CN:SPOT:000001.SZ";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private StrategyVersionRepository strategyVersionRepository;

    @Autowired
    private StrategySubscriptionRepository subscriptionRepository;

    @Autowired
    private BookRepository bookRepository;

    @Autowired
    private BookMemberRepository bookMemberRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private OrderRepository orderRepository;

    @Autowired
    private PositionRepository positionRepository;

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

    @Test
    void delete_strategyWithCompletedBacktest_fullCascade_unbindsOrdersAndPositions() throws Exception {
        String token = loginAccessToken();
        String strategyPid = createPythonStrategy(token, "del-full-" + System.nanoTime());
        Strategy strategy = strategyRepository.findByPublicId(UUID.fromString(strategyPid)).orElseThrow();
        Long strategyId = strategy.getId();

        // 版本：创建接口自带版本 1
        assertThat(strategyVersionRepository.findTopByStrategyIdOrderByVersionNoDesc(strategyId))
                .isPresent();

        // 订阅、组合成员、信号、回测任务与结果、订单与持仓（引用该策略）
        String subPid = createSubscription(token, strategyPid);
        assertThat(subscriptionRepository.findByPublicId(UUID.fromString(subPid))).isPresent();

        String bookPid = createBook(token);
        Book book = bookRepository.findByPublicId(UUID.fromString(bookPid)).orElseThrow();
        bookMemberRepository.save(new BookMember(book.getId(), strategyId, 0, BigDecimal.ONE));

        jdbcTemplate.update(
                "INSERT INTO signals (strategy_id, instrument_id, \"interval\", side, strength, bar_time, "
                        + "runner_id, created_at) VALUES (?, ?, '1d', 'BUY', 0.8, ?, 'strategy-deletion-test', NOW())",
                strategyId,
                INSTRUMENT_ID,
                java.sql.Timestamp.from(Instant.now().minusSeconds(60)));

        String jobPid = createBacktestJob(token, strategyPid);
        Long jobId = jdbcTemplate.queryForObject(
                "SELECT id FROM backtest_jobs WHERE public_id = ?",
                Long.class,
                UUID.fromString(jobPid));
        // 已完成回测的任务带一行结果（修复前：该行无 ON DELETE → 删除策略外键违例 500）
        jdbcTemplate.update(
                "INSERT INTO backtest_results (job_id, equity, pnl, max_drawdown, trade_count) "
                        + "VALUES (?, 11000, 1000, 0.1, 2)",
                jobId);
        Integer resultRows = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM backtest_results WHERE job_id = ?", Integer.class, jobId);
        assertThat(resultRows).as("夹具：回测结果行应已存在").isEqualTo(1);

        String accountPid = createPaperAccount(token);
        Account account = accountRepository.findByPublicId(UUID.fromString(accountPid)).orElseThrow();
        Order order =
                new Order(
                        UUID.randomUUID(),
                        account.getId(),
                        INSTRUMENT_ID,
                        "BUY",
                        new BigDecimal("100"),
                        new BigDecimal("9.99"),
                        "FILLED",
                        "PAPER",
                        "del-ord-" + System.nanoTime(),
                        Instant.now(),
                        Instant.now());
        order.setStrategyId(strategyId);
        orderRepository.save(order);
        Position position =
                new Position(account.getId(), INSTRUMENT_ID, new BigDecimal("100"), new BigDecimal("9.99"), strategyId);
        positionRepository.save(position);

        // 修复前：backtest_results 无 ON DELETE → 删除策略外键违例 500
        mockMvc.perform(
                        delete("/api/v1/strategies/" + strategyPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        // 策略本体、版本、订阅、组合成员、信号全部清理
        assertThat(strategyRepository.findByPublicId(UUID.fromString(strategyPid))).isEmpty();
        assertThat(strategyVersionRepository.findTopByStrategyIdOrderByVersionNoDesc(strategyId)).isEmpty();
        assertThat(subscriptionRepository.findByStrategyIdOrderByCreatedAtAsc(strategyId)).isEmpty();
        Integer signals = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM signals WHERE strategy_id = ?", Integer.class, strategyId);
        assertThat(signals).as("信号应被清理").isZero();
        List<BookMember> members =
                bookMemberRepository.findAll().stream()
                        .filter(m -> m.getStrategyId().equals(strategyId))
                        .toList();
        assertThat(members).isEmpty();

        // 回测任务与结果行清理（净值点由库级 CASCADE 处理）
        Integer jobs = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM backtest_jobs WHERE strategy_id = ?", Integer.class, strategyId);
        assertThat(jobs).as("回测任务应被清理").isZero();
        Integer results = jdbcTemplate.queryForObject(
                "SELECT COUNT(*) FROM backtest_results WHERE job_id = ?", Integer.class, jobId);
        assertThat(results).as("回测结果应被清理").isZero();

        // 订单与持仓：行保留，strategy_id 解绑为 NULL（不留悬空 id）
        Order reloadedOrder = orderRepository.findByPublicId(order.getPublicId()).orElseThrow();
        assertThat(reloadedOrder.getStrategyId()).isNull();
        Position reloadedPosition =
                positionRepository.findAllByAccountIdAndInstrumentId(account.getId(), INSTRUMENT_ID)
                        .stream().findFirst().orElseThrow();
        assertThat(reloadedPosition.getStrategyId()).isNull();
    }

    @Test
    void delete_otherUsersStrategy_returns404_andDataIntact() throws Exception {
        String ownerToken = loginAccessToken();
        String otherToken = registerAccessToken();
        String strategyPid = createPythonStrategy(ownerToken, "del-priv-" + System.nanoTime());

        mockMvc.perform(
                        delete("/api/v1/strategies/" + strategyPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isNotFound());

        assertThat(strategyRepository.findByPublicId(UUID.fromString(strategyPid)))
                .as("越权删除后策略必须原样保留")
                .isPresent();
    }

    /** 平台策略可被任何登录用户删除（既有已验收行为）；事务内回滚，不影响其它测试类与 seeder。 */
    @Test
    @Transactional
    void delete_platformStrategy_byAnyLoginUser_rolledBackAfterTest() throws Exception {
        Strategy platform =
                strategyRepository
                        .findByBuiltinKey(PlatformStrategySeeder.SUPERTREND_BUILTIN_KEY)
                        .orElseThrow();
        String token = loginAccessToken();

        mockMvc.perform(
                        delete("/api/v1/strategies/" + platform.getPublicId())
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());

        assertThat(strategyRepository.findByBuiltinKey(PlatformStrategySeeder.SUPERTREND_BUILTIN_KEY))
                .as("同事务内平台策略应已删除")
                .isEmpty();
    }

    @Test
    void delete_twice_returns404_invalidUuid_returns404() throws Exception {
        String token = loginAccessToken();
        String strategyPid = createPythonStrategy(token, "del-twice-" + System.nanoTime());

        mockMvc.perform(
                        delete("/api/v1/strategies/" + strategyPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNoContent());
        // 重复删除：策略已不存在 → 404 而非 500
        mockMvc.perform(
                        delete("/api/v1/strategies/" + strategyPid)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
        // 非法 UUID：parsePublicId 按 NOT_FOUND 统一处理（既有语义，与 get/pause 一致）
        mockMvc.perform(
                        delete("/api/v1/strategies/not-a-uuid")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
    }

    // ------------------------------------------------------------------
    // helpers

    private String createPythonStrategy(String token, String name) throws Exception {
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"%s","assetClass":"CN_STOCK","dialect":"PYTHON",
                                                 "sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                                                """
                                                        .formatted(name)))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(create, "publicId");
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

    private String createBook(String token) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/strategy-books")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"del-book-%s","assetClass":"CN_STOCK","fusionPolicy":"PRIORITY"}
                                                """
                                                        .formatted(System.nanoTime())))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(created, "publicId");
    }

    private String createBacktestJob(String token, String strategyPid) throws Exception {
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/backtests")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"strategyPublicId":"%s","instrumentId":"%s","interval":"1d",
                                                 "startTime":"2025-01-01T00:00:00Z","endTime":"2025-01-10T00:00:00Z",
                                                 "initialCash":"10000"}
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

    private String registerAccessToken() throws Exception {
        String email = "del-it-" + UUID.randomUUID() + "@tradepulse.test";
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/register")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
                        .andExpect(status().isCreated())
                        .andReturn();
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
