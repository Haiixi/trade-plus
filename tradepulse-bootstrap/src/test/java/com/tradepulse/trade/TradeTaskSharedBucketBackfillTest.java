package com.tradepulse.trade;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * V52 回填 SQL 的真跑验证（需求 §5.3 占额方式 / 线上数据修复）：这段 SQL 会对线上数据执行，
 * 所以在测试库里按原样执行一遍——从 classpath 读 {@code db/migration/V52__trade_task_shared_bucket.sql}，
 * 去掉注释行、按分号切分，取出两条 UPDATE 原样执行，覆盖三种数据形状并断言幂等。
 *
 * <p>造数据沿用 TradeTaskApiTest 的 API 流程（账户 / 策略 / 订阅 / 交易），
 * 再用原生 SQL 把 {@code origin} 改成 'IMPORTED'、把订阅 execution_json 改成需要的形状，
 * 模拟线上 V51 时代导入的数据。
 */
@SpringBootTest
@AutoConfigureMockMvc
class TradeTaskSharedBucketBackfillTest {

    private static final String V52_CLASSPATH = "db/migration/V52__trade_task_shared_bucket.sql";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private JsonMapper jsonMapper;

    @Autowired
    private JdbcTemplate jdbcTemplate;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private StrategyRepository strategyRepository;

    @Autowired
    private TradeTaskRepository tradeTaskRepository;

    @Test
    void backfill_recomputesImportedAmountAndSharedBucket_idempotent() throws Exception {
        UserContext ctx = newUser();
        String instrumentA = seedInstrument("BK1");
        String instrumentB = seedInstrument("BK2");
        String instrumentC = seedInstrument("BK3");
        String strategyId = seedStrategy(ctx.userId(), instrumentA);
        String accountPublicId = createAccount(ctx.token(), "回填账户", "20000");
        seedCandle(instrumentA, "1d", 100);
        seedCandle(instrumentB, "1d", 100);
        seedCandle(instrumentC, "1d", 100);

        // (a) 交易 amount=1000；订阅 execution_json.maxNotional="600" → 导入形状
        String taskAPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentA, "1d", "1000");
        // (b) 交易 amount=1000；订阅 execution_json 无 maxNotional → 导入形状
        String taskBPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentB, "1d", "1000");
        // (c) MANUAL 交易：开启成整桶型（amount=500、shared_bucket=true），origin 保持 MANUAL
        String taskCPublicId = createTask(ctx.token(), accountPublicId, strategyId, instrumentC, "1d", "500");
        enableTask(ctx.token(), taskCPublicId);

        TradeTask taskA = taskByPublicId(taskAPublicId);
        TradeTask taskB = taskByPublicId(taskBPublicId);
        TradeTask taskC = taskByPublicId(taskCPublicId);

        // 原生 SQL 把 (a)/(b) 改成线上 V51 时代导入的数据：origin=IMPORTED + 订阅执行配置形状
        jdbcTemplate.update("UPDATE trade_tasks SET origin = 'IMPORTED' WHERE id = ?", taskA.getId());
        jdbcTemplate.update("UPDATE trade_tasks SET origin = 'IMPORTED' WHERE id = ?", taskB.getId());
        jdbcTemplate.update(
                "UPDATE strategy_subscriptions SET execution_json = ?::jsonb WHERE id = ?",
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountPublicId + "\",\"maxNotional\":\"600\"}",
                taskA.getSubscriptionId());
        jdbcTemplate.update(
                "UPDATE strategy_subscriptions SET execution_json = ?::jsonb WHERE id = ?",
                "{\"mode\":\"PAPER\",\"accountPublicId\":\"" + accountPublicId + "\"}",
                taskB.getSubscriptionId());

        // 前置自检：两条交易 amount=1000、shared_bucket=false（V52 加列的默认值，同线上）
        assertThat(decimal(taskRow(taskA.getId()).get("amount"))).isEqualByComparingTo("1000");
        assertThat((Boolean) taskRow(taskA.getId()).get("shared_bucket")).isFalse();
        assertThat(decimal(taskRow(taskB.getId()).get("amount"))).isEqualByComparingTo("1000");
        assertThat((Boolean) taskRow(taskB.getId()).get("shared_bucket")).isFalse();

        // 从 classpath 原样取两条 UPDATE 执行
        List<String> updates = readBackfillUpdates();
        org.assertj.core.api.Assertions.assertThat(updates).hasSize(2);
        updates.forEach(jdbcTemplate::execute);

        // (a) 订阅带 maxNotional=600 → amount 重算为 600、保持子额度型
        Map<String, Object> rowA = taskRow(taskA.getId());
        assertThat(decimal(rowA.get("amount"))).isEqualByComparingTo("600");
        assertThat((Boolean) rowA.get("shared_bucket")).isFalse();
        assertThat(rowA.get("origin")).isEqualTo("IMPORTED");
        // (b) 订阅无 maxNotional → amount 不变、转为整桶型
        Map<String, Object> rowB = taskRow(taskB.getId());
        assertThat(decimal(rowB.get("amount"))).isEqualByComparingTo("1000");
        assertThat((Boolean) rowB.get("shared_bucket")).isTrue();
        assertThat(rowB.get("origin")).isEqualTo("IMPORTED");
        // (c) MANUAL 交易：两列都不变（回填只碰 origin='IMPORTED'）
        Map<String, Object> rowC = taskRow(taskC.getId());
        assertThat(decimal(rowC.get("amount"))).isEqualByComparingTo("500");
        assertThat((Boolean) rowC.get("shared_bucket")).isTrue();
        assertThat(rowC.get("origin")).isEqualTo("MANUAL");

        // 幂等：再执行一遍，结果不变
        updates.forEach(jdbcTemplate::execute);
        assertThat(decimal(taskRow(taskA.getId()).get("amount"))).isEqualByComparingTo("600");
        assertThat((Boolean) taskRow(taskA.getId()).get("shared_bucket")).isFalse();
        assertThat(decimal(taskRow(taskB.getId()).get("amount"))).isEqualByComparingTo("1000");
        assertThat((Boolean) taskRow(taskB.getId()).get("shared_bucket")).isTrue();
        assertThat(decimal(taskRow(taskC.getId()).get("amount"))).isEqualByComparingTo("500");
        assertThat((Boolean) taskRow(taskC.getId()).get("shared_bucket")).isTrue();
    }

    // —— V52 原文提取：注释行去掉、按分号切分、只留 UPDATE ——

    private List<String> readBackfillUpdates() throws Exception {
        try (var in = getClass().getClassLoader().getResourceAsStream(V52_CLASSPATH)) {
            if (in == null) {
                throw new IllegalStateException("classpath 资源不存在：" + V52_CLASSPATH);
            }
            String sql = new String(in.readAllBytes(), StandardCharsets.UTF_8);
            StringBuilder withoutComments = new StringBuilder();
            for (String line : sql.split("\n")) {
                if (!line.trim().startsWith("--")) {
                    withoutComments.append(line).append('\n');
                }
            }
            List<String> updates = new ArrayList<>();
            for (String statement : withoutComments.toString().split(";")) {
                if (statement.trim().toUpperCase().startsWith("UPDATE")) {
                    updates.add(statement.trim());
                }
            }
            return updates;
        }
    }

    private Map<String, Object> taskRow(Long id) {
        return jdbcTemplate.queryForMap(
                "SELECT amount, shared_bucket, origin FROM trade_tasks WHERE id = ?", id);
    }

    private static BigDecimal decimal(Object value) {
        return (BigDecimal) value;
    }

    // —— 造数据 helpers（与 TradeTaskApiTest 同流程，保持本类独立） ——

    private record UserContext(String email, String token, Long userId) {
    }

    private UserContext newUser() throws Exception {
        String email = "trade-backfill-" + System.nanoTime() + "@tradepulse.local";
        MvcResult registered = mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                        .post("/api/v1/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"123456\"}"))
                .andExpect(org.springframework.test.web.servlet.result.MockMvcResultMatchers.status().isCreated())
                .andReturn();
        String token = jsonField(registered, "accessToken");
        User user = userRepository.findByEmailIgnoreCase(email).orElseThrow();
        return new UserContext(email, token, user.getId());
    }

    private static String bearer(String token) {
        return "Bearer " + token;
    }

    private String seedInstrument(String prefix) {
        String instrumentId = "BINANCE:SPOT:" + prefix + UUID.randomUUID().toString().substring(0, 6).toUpperCase();
        Instant now = Instant.now();
        instrumentRepository.save(new Instrument(
                instrumentId, AssetClass.CRYPTO, "BINANCE", prefix + "USDT",
                "回填测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private String seedStrategy(Long userId, String instrumentId) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "backfill-it-" + UUID.randomUUID(), "CRYPTO",
                instrumentId, "1d", "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(Map.of("mode", "OFF"));
        return strategyRepository.save(strategy).getPublicId().toString();
    }

    private void seedCandle(String instrumentId, String interval, long close) {
        BigDecimal closePrice = BigDecimal.valueOf(close);
        Instant barTime = Instant.now().minusSeconds(3600).truncatedTo(java.time.temporal.ChronoUnit.MINUTES);
        candleRepository.save(new Candle(
                instrumentId, "BINANCE", interval, barTime,
                closePrice, closePrice.add(BigDecimal.ONE), closePrice.subtract(BigDecimal.ONE), closePrice,
                new BigDecimal("100"), "TEST", Instant.now(), Instant.now()));
    }

    private String createAccount(String token, String name, String cash) throws Exception {
        MvcResult result = mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                        .post("/api/v1/accounts")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"category\":\"CRYPTO\",\"venue\":\"BINANCE\",\"name\":\"" + name
                                + "\",\"cash\":\"" + cash + "\"}"))
                .andExpect(org.springframework.test.web.servlet.result.MockMvcResultMatchers.status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private String createTask(
            String token, String accountPublicId, String strategyPublicId,
            String instrumentId, String interval, String amount) throws Exception {
        MvcResult result = mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                        .post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId + "\",\"strategyPublicId\":\""
                                + strategyPublicId + "\",\"instrumentId\":\"" + instrumentId
                                + "\",\"interval\":\"" + interval + "\",\"amount\":\"" + amount + "\"}"))
                .andExpect(org.springframework.test.web.servlet.result.MockMvcResultMatchers.status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private void enableTask(String token, String taskPublicId) throws Exception {
        mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                        .post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(org.springframework.test.web.servlet.result.MockMvcResultMatchers.status().isOk());
    }

    private TradeTask taskByPublicId(String publicId) {
        return tradeTaskRepository.findByPublicId(UUID.fromString(publicId)).orElseThrow();
    }

    private String jsonField(MvcResult result, String field) throws Exception {
        JsonNode value = jsonMapper.readTree(result.getResponse().getContentAsString()).get(field);
        if (value == null || value.isNull()) {
            throw new IllegalStateException("Field not found: " + field
                    + " in " + result.getResponse().getContentAsString());
        }
        return value.asString();
    }
}
