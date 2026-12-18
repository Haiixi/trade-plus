package com.tradepulse.trade;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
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
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.domain.StrategyVersion;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.repo.StrategyVersionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 第 13 轮运行态诊断（R13-1 停更行情 / R13-2 指标失效 / R13-3 重启与迟到的回补）：
 * 走 {@code GET /api/v1/trade-tasks/{publicId}/diagnosis}，用真实库里的 K 线、信号、
 * runner 进度游标与策略报错字段验证 CANDLE / RUNNER / SIGNAL / STALE_SIGNAL / STRATEGY_ERROR
 * 的诊断口径。不调用 Python runner，夹具直接写事实表。
 */
@SpringBootTest
@AutoConfigureMockMvc
class TradeDiagnosisRuntimeStateApiTest {

    private static final String INTERVAL = "5m";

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
    private StrategyVersionRepository strategyVersionRepository;

    @Autowired
    private SignalRepository signalRepository;

    @Autowired
    private TradeTaskRepository tradeTaskRepository;

    @Autowired
    private ExecutionTaskCursorRepository cursorRepository;

    @Test
    void r13a_staleCandleWarnsWaitingForMarket() throws Exception {
        R13Context ctx = newTrade();
        Instant open = Instant.now().minusSeconds(1500).truncatedTo(ChronoUnit.SECONDS);
        seedCandle(ctx.instrumentId(), open);

        JsonNode body = diagnosisBody(ctx);

        assertThat(checkLevel(body, "CANDLE")).isEqualTo("WARN");
        assertThat(checkMessage(body, "CANDLE"))
                .contains("K 线数据陈旧，策略在等待行情")
                .contains("分钟没有新 K 线");
        assertThat(checkHint(body, "CANDLE"))
                .isEqualTo("行情恢复后只评估新收盘的 K 线；停更期间的旧 K 线不会补单");
        assertThat(checkAt(body, "CANDLE")).isNotNull();
        assertThat(checkLevel(body, "SIGNAL")).isEqualTo("INFO");
        assertThat(checkMessage(body, "SIGNAL")).isEqualTo("行情停更，策略在等待新 K 线收盘后评估");
        assertThat(hasCheck(body, "RUNNER")).isFalse();
    }

    @Test
    void r13a_runnerBehindLatestClosedCandleWarnsPending() throws Exception {
        R13Context ctx = newTrade();
        Instant open = freshClosedBarOpen();
        seedCandle(ctx.instrumentId(), open);
        saveCursor(ctx, open.getEpochSecond() - 300, Instant.now().minusSeconds(100));

        JsonNode body = diagnosisBody(ctx);

        assertThat(checkLevel(body, "CANDLE")).isEqualTo("OK");
        assertThat(checkLevel(body, "RUNNER")).isEqualTo("WARN");
        assertThat(checkMessage(body, "RUNNER"))
                .contains("最新已收盘 K 线 " + open)
                .contains("尚未被策略处理");
        assertThat(checkHint(body, "RUNNER"))
                .isEqualTo("恢复后只处理仍在新鲜窗口内的 K 线；停机期间的旧 K 线不补单");
        assertThat(checkLevel(body, "SIGNAL")).isEqualTo("INFO");
        assertThat(checkMessage(body, "SIGNAL")).isEqualTo("最新 K 线尚未处理完成，暂无新信号");
    }

    @Test
    void r13a_runnerInPlaceWithoutSignalReportsNoTrigger() throws Exception {
        R13Context ctx = newTrade();
        Instant open = freshClosedBarOpen();
        seedCandle(ctx.instrumentId(), open);
        saveCursor(ctx, open.getEpochSecond(), Instant.now().minusSeconds(30));

        JsonNode body = diagnosisBody(ctx);

        assertThat(checkLevel(body, "CANDLE")).isEqualTo("OK");
        assertThat(hasCheck(body, "RUNNER")).isFalse();
        assertThat(checkLevel(body, "SIGNAL")).isEqualTo("INFO");
        assertThat(checkMessage(body, "SIGNAL"))
                .contains("行情正常：最新 K 线 " + open)
                .contains("已评估，未触发信号（无触发）");
    }

    @Test
    void r13a_runnerProgressMissingDoesNotClaimNoTrigger() throws Exception {
        R13Context ctx = newTrade();
        Instant open = freshClosedBarOpen();
        seedCandle(ctx.instrumentId(), open);

        JsonNode body = diagnosisBody(ctx);

        assertThat(checkLevel(body, "CANDLE")).isEqualTo("OK");
        assertThat(hasCheck(body, "RUNNER")).isFalse();
        assertThat(checkLevel(body, "SIGNAL")).isEqualTo("WARN");
        assertThat(checkMessage(body, "SIGNAL")).contains("还没有产生信号");
        assertThat(checkMessage(body, "SIGNAL")).doesNotContain("无触发");
    }

    @Test
    void r13a_runnerSkippedStaleCandleWarns() throws Exception {
        R13Context ctx = newTrade();
        Instant open = Instant.now().minusSeconds(1500).truncatedTo(ChronoUnit.SECONDS);
        seedCandle(ctx.instrumentId(), open);
        saveCursor(ctx, open.getEpochSecond(), Instant.now().minusSeconds(600));

        JsonNode body = diagnosisBody(ctx);

        assertThat(checkLevel(body, "RUNNER")).isEqualTo("WARN");
        assertThat(checkMessage(body, "RUNNER"))
                .contains("已过新鲜窗口")
                .contains("已按陈旧")
                .contains("不补单");
        assertThat(checkHint(body, "RUNNER"))
                .isEqualTo("等待下一根新收盘的 K 线；这根 K 线不会补开订单");
        assertThat(checkLevel(body, "SIGNAL")).isEqualTo("INFO");
        assertThat(checkMessage(body, "SIGNAL")).isEqualTo("行情停更，策略在等待新 K 线收盘后评估");
    }

    @Test
    void r13a_staleSignalNotExecutedOutOfFreshWindowWarns() throws Exception {
        R13Context ctx = newTrade();
        Instant open = freshClosedBarOpen();
        seedCandle(ctx.instrumentId(), open);
        Instant barTime = Instant.now().minusSeconds(1500).truncatedTo(ChronoUnit.SECONDS);
        insertSignal(ctx, barTime, Instant.now().minusSeconds(1200));
        saveCursor(ctx, open.getEpochSecond(), Instant.now().minusSeconds(30));
        // 交易本次生效时间早于信号收盘时间 → 原因是「超出新鲜窗口」
        jdbcTemplate.update(
                "update trade_task_logs set created_at = ? "
                        + "where trade_task_id = ? and event in ('ENABLED', 'RESUMED')",
                Timestamp.from(Instant.now().minusSeconds(3600)), ctx.task().getId());

        JsonNode body = diagnosisBody(ctx);

        assertThat(checkLevel(body, "STALE_SIGNAL")).isEqualTo("WARN");
        assertThat(checkMessage(body, "STALE_SIGNAL"))
                .contains("最近一次信号未自动执行")
                .contains("已超出新鲜窗口（300 秒）")
                .contains("停更、中断或暂停期间的旧信号不补单");
        assertThat(checkHint(body, "STALE_SIGNAL")).isEqualTo("等待恢复后的新信号；复投同一根 K 线不会补单");
    }

    @Test
    void r13a_staleSignalBeforeTradeEnabledWarns() throws Exception {
        R13Context ctx = newTrade();
        Instant open = freshClosedBarOpen();
        seedCandle(ctx.instrumentId(), open);
        Instant barTime = Instant.now().minusSeconds(1500).truncatedTo(ChronoUnit.SECONDS);
        insertSignal(ctx, barTime, Instant.now().minusSeconds(1200));
        saveCursor(ctx, open.getEpochSecond(), Instant.now().minusSeconds(30));

        JsonNode body = diagnosisBody(ctx);

        assertThat(checkLevel(body, "STALE_SIGNAL")).isEqualTo("WARN");
        assertThat(checkMessage(body, "STALE_SIGNAL"))
                .contains("最近一次信号未自动执行")
                .contains("早于交易本次生效时间")
                .doesNotContain("已超出新鲜窗口");
        assertThat(checkHint(body, "STALE_SIGNAL")).isEqualTo("等待恢复后的新信号；复投同一根 K 线不会补单");
    }

    @Test
    void r13a_activeStrategyErrorWarnsStrategyErrorAndSignalErrored() throws Exception {
        R13Context ctx = newTrade();
        Instant open = freshClosedBarOpen();
        seedCandle(ctx.instrumentId(), open);
        saveCursor(ctx, open.getEpochSecond(), Instant.now().minusSeconds(30));
        Strategy strategy = strategyRepository.findById(ctx.task().getStrategyId()).orElseThrow();
        strategy.setStatus("ACTIVE");
        strategy.setErrorCount(2);
        strategy.setLastError("KeyError: indicator 'SMA3' not found");
        strategy.setUpdatedAt(Instant.now().minusSeconds(200));
        strategyRepository.save(strategy);
        saveEvaluation(ctx, open, "ERROR");

        JsonNode body = diagnosisBody(ctx);

        assertThat(checkLevel(body, "STRATEGY")).isEqualTo("OK");
        assertThat(checkLevel(body, "STRATEGY_ERROR")).isEqualTo("WARN");
        assertThat(checkMessage(body, "STRATEGY_ERROR"))
                .contains("策略在最近一次 K 线收盘处理时报错（连续 2 次）")
                .contains("KeyError: indicator 'SMA3' not found");
        assertThat(checkHint(body, "STRATEGY_ERROR"))
                .isEqualTo("按报错内容处理策略或它引用的指标；连续 5 次报错后策略会自动暂停");
        assertThat(checkLevel(body, "SIGNAL")).isEqualTo("INFO");
        assertThat(checkMessage(body, "SIGNAL")).contains("策略报错，未产生信号");
    }

    @Test
    void r13a_errorStrategyBlocksWithLastError() throws Exception {
        R13Context ctx = newTrade();
        Instant open = freshClosedBarOpen();
        seedCandle(ctx.instrumentId(), open);
        Strategy strategy = strategyRepository.findById(ctx.task().getStrategyId()).orElseThrow();
        strategy.setStatus("ERROR");
        strategy.setErrorCount(5);
        strategy.setLastError("KeyError: indicator missing");
        strategyRepository.save(strategy);

        JsonNode body = diagnosisBody(ctx);

        assertThat(body.get("status").asString()).isEqualTo("BLOCKED");
        assertThat(checkLevel(body, "STRATEGY")).isEqualTo("BLOCK");
        assertThat(checkMessage(body, "STRATEGY"))
                .contains("策略状态为 ERROR，不会产生新信号")
                .contains("KeyError: indicator missing");
    }

    @Test
    void r14a_nonActiveStrategyDoesNotClaimEvaluation() throws Exception {
        R13Context ctx = newTrade();
        Instant open = freshClosedBarOpen();
        seedCandle(ctx.instrumentId(), open);
        saveCursor(ctx, open.getEpochSecond(), Instant.now().minusSeconds(30));
        Strategy strategy = strategyRepository.findById(ctx.task().getStrategyId()).orElseThrow();
        strategy.setStatus("ERROR");
        strategy.setErrorCount(5);
        strategy.setLastError("指标不存在");
        strategyRepository.save(strategy);

        JsonNode body = diagnosisBody(ctx);

        for (JsonNode check : body.get("checks")) {
            String message = check.get("message").asString();
            assertThat(message).doesNotContain("已评估").doesNotContain("无触发");
        }
        assertThat(checkLevel(body, "SIGNAL")).isEqualTo("WARN");
        assertThat(checkMessage(body, "SIGNAL"))
                .contains("策略未在运行")
                .contains("状态 ERROR");
        assertThat(checkLevel(body, "STRATEGY")).isEqualTo("BLOCK");

        strategy.setStatus("PAUSED");
        strategyRepository.save(strategy);
        JsonNode paused = diagnosisBody(ctx);

        for (JsonNode check : paused.get("checks")) {
            String message = check.get("message").asString();
            assertThat(message).doesNotContain("已评估").doesNotContain("无触发");
        }
        assertThat(checkMessage(paused, "SIGNAL")).contains("状态 PAUSED");
    }

    @Test
    void r15a_resumedStrategyBeforeNextBarExplainsPendingEvaluationUntilFactArrives()
            throws Exception {
        R13Context ctx = newTrade();
        Instant open = freshClosedBarOpen();
        seedCandle(ctx.instrumentId(), open);
        // runner 进度在策略非 ACTIVE 期间已追平，但本策略没有评估过这根 K 线
        saveCursorWithoutEvaluation(ctx, open.getEpochSecond(), Instant.now().minusSeconds(30));
        seedStrategyVersion(ctx.task().getStrategyId());
        String strategyPublicId =
                strategyRepository.findById(ctx.task().getStrategyId()).orElseThrow()
                        .getPublicId().toString();

        MvcResult paused = mockMvc.perform(post("/api/v1/strategies/" + strategyPublicId + "/pause")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.user().token())))
                .andExpect(status().isOk())
                .andReturn();
        assertThat(jsonField(paused, "status")).isEqualTo("PAUSED");
        MvcResult resumedStrategy = mockMvc.perform(post("/api/v1/strategies/" + strategyPublicId + "/resume")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.user().token())))
                .andExpect(status().isOk())
                .andReturn();
        assertThat(jsonField(resumedStrategy, "status")).isEqualTo("ACTIVE");

        JsonNode beforeEvaluation = diagnosisBody(ctx);
        assertThat(checkLevel(beforeEvaluation, "SIGNAL")).isEqualTo("INFO");
        assertThat(checkMessage(beforeEvaluation, "SIGNAL"))
                .contains("尚未被本策略评估")
                .contains("下一根")
                .doesNotContain("已评估")
                .doesNotContain("无触发")
                .doesNotContain("策略未在运行");
        assertThat(checkHint(beforeEvaluation, "SIGNAL"))
                .isEqualTo("等待下一根 K 线收盘后自动评估；无需重复恢复策略，旧 K 线不会补开订单");
        assertThat(checkLevel(beforeEvaluation, "STRATEGY")).isEqualTo("OK");
        for (JsonNode item : beforeEvaluation.get("checks")) {
            String message = item.get("message").asString();
            assertThat(message).doesNotContain("无触发").doesNotContain("策略未在运行");
        }

        // 下一根 K 线被该策略真实评估（或同事实补齐）后恢复「已评估 / 无触发」正常文案
        saveEvaluation(ctx, open);
        JsonNode evaluated = diagnosisBody(ctx);
        assertThat(checkLevel(evaluated, "SIGNAL")).isEqualTo("INFO");
        assertThat(checkMessage(evaluated, "SIGNAL"))
                .contains("行情正常：最新 K 线 " + open)
                .contains("已评估，未触发信号（无触发）");
        assertThat(checkLevel(evaluated, "STRATEGY")).isEqualTo("OK");
    }

    @Test
    void r16a_resumedSameBarErroredEvaluationExplainsRecoveredError() throws Exception {
        R13Context ctx = newTrade();
        Instant open = freshClosedBarOpen();
        seedCandle(ctx.instrumentId(), open);
        saveCursorWithoutEvaluation(ctx, open.getEpochSecond(), Instant.now().minusSeconds(20));
        saveEvaluation(ctx, open, "ERROR");
        seedStrategyVersion(ctx.task().getStrategyId());
        Strategy strategy = strategyRepository.findById(ctx.task().getStrategyId()).orElseThrow();
        strategy.setStatus("ERROR");
        strategy.setErrorCount(5);
        strategy.setLastError("策略引用的指标不存在（第 16 轮回归）");
        strategy.setUpdatedAt(Instant.now());
        strategyRepository.save(strategy);
        String strategyPublicId = strategy.getPublicId().toString();

        JsonNode before = diagnosisBody(ctx);
        assertThat(before.get("status").asString()).isEqualTo("BLOCKED");
        assertThat(checkLevel(before, "STRATEGY")).isEqualTo("BLOCK");
        assertThat(checkMessage(before, "SIGNAL"))
                .contains("策略未在运行")
                .contains("状态 ERROR");
        for (JsonNode item : before.get("checks")) {
            String message = item.get("message").asString();
            assertThat(message).doesNotContain("已评估").doesNotContain("无触发");
        }

        MvcResult resumed = mockMvc.perform(post("/api/v1/strategies/" + strategyPublicId + "/resume")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.user().token())))
                .andExpect(status().isOk())
                .andReturn();
        assertThat(jsonField(resumed, "status")).isEqualTo("ACTIVE");

        JsonNode after = diagnosisBody(ctx);
        assertRecoveredErroredBarDiagnosis(after, open);
    }

    @Test
    void r16b_addVersionClearsLastErrorAndExplainsRecoveredErroredBar() throws Exception {
        R13Context ctx = newTrade();
        Instant open = freshClosedBarOpen();
        seedCandle(ctx.instrumentId(), open);
        saveCursorWithoutEvaluation(ctx, open.getEpochSecond(), Instant.now().minusSeconds(20));
        saveEvaluation(ctx, open, "ERROR");
        seedStrategyVersion(ctx.task().getStrategyId());
        Strategy strategy = strategyRepository.findById(ctx.task().getStrategyId()).orElseThrow();
        strategy.setStatus("ACTIVE");
        strategy.setErrorCount(3);
        strategy.setLastError("策略引用的指标不存在（第 16 轮回归）");
        strategy.setUpdatedAt(Instant.now());
        strategyRepository.save(strategy);
        String strategyPublicId = strategy.getPublicId().toString();

        JsonNode before = diagnosisBody(ctx);
        assertThat(before.get("status").asString()).isEqualTo("WARNING");
        assertThat(checkLevel(before, "STRATEGY")).isEqualTo("OK");
        assertThat(checkLevel(before, "STRATEGY_ERROR")).isEqualTo("WARN");
        assertThat(checkMessage(before, "SIGNAL"))
                .contains("策略报错，未产生信号")
                .doesNotContain("无触发");

        MvcResult added = mockMvc.perform(post("/api/v1/strategies/" + strategyPublicId + "/versions")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.user().token()))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"sourceText\":\"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        JsonNode addedBody = jsonMapper.readTree(added.getResponse().getContentAsString());
        assertThat(addedBody.get("status").asString()).isEqualTo("ACTIVE");
        assertThat(addedBody.get("errorCount").asInt()).isEqualTo(3);
        JsonNode addedLastError = addedBody.get("lastError");
        assertThat(addedLastError == null || addedLastError.isNull()).isTrue();

        Strategy reloaded = strategyRepository.findById(ctx.task().getStrategyId()).orElseThrow();
        assertThat(reloaded.getStatus()).isEqualTo("ACTIVE");
        assertThat(reloaded.getErrorCount()).isEqualTo(3);
        assertThat(reloaded.getLastError()).isNull();

        JsonNode after = diagnosisBody(ctx);
        assertRecoveredErroredBarDiagnosis(after, open);
    }

    // ------------------------------------------------------------------
    // helpers

    private void assertRecoveredErroredBarDiagnosis(JsonNode body, Instant open) {
        assertThat(body.get("status").asString()).isEqualTo("HEALTHY");
        assertThat(checkLevel(body, "STRATEGY")).isEqualTo("OK");
        assertThat(checkMessage(body, "STRATEGY")).isEqualTo("策略运行中");
        assertThat(hasCheck(body, "STRATEGY_ERROR")).isFalse();
        assertThat(checkLevel(body, "SIGNAL")).isEqualTo("INFO");
        assertThat(checkMessage(body, "SIGNAL")).isEqualTo(
                "最新 K 线 " + open
                        + " 在策略报错时处理，未产生信号；策略已恢复运行，等待下一根 K 线收盘后才会重新评估，这根 K 线不会补单");
        assertThat(checkHint(body, "SIGNAL")).isEqualTo("无需重复恢复策略；旧 K 线不会补开订单");
        assertThat(Instant.parse(checkAt(body, "SIGNAL").asString())).isEqualTo(open);
        assertThat(checkMessage(body, "STRATEGY")).doesNotContain("策略未在运行");
        for (JsonNode item : body.get("checks")) {
            String message = item.get("message").asString();
            assertThat(message)
                    .doesNotContain("行情正常")
                    .doesNotContain("已评估")
                    .doesNotContain("无触发")
                    .doesNotContain("策略未在运行");
        }
    }

    private record R13Context(UserContext user, String instrumentId, String taskPublicId, TradeTask task) {
    }

    private record UserContext(String email, String token, Long userId) {
    }

    /** 建用户 / 标的 / 5m 策略 / 账户 / 交易并开启；调用方随后按用例补 K 线等事实。 */
    private R13Context newTrade() throws Exception {
        UserContext user = newUser();
        String instrumentId = seedInstrument("R13A");
        String strategyId = seedStrategy(user.userId(), instrumentId);
        String accountPublicId = createAccount(user.token(), "r13 诊断账户", "10000");
        String taskPublicId = createTask(user.token(), accountPublicId, strategyId, instrumentId);
        // 先放一根旧 K 线让开启校验通过；各用例再插入自己要断言的那根最新 K 线
        seedCandle(instrumentId, Instant.now().minus(3, ChronoUnit.DAYS).truncatedTo(ChronoUnit.SECONDS));
        enableTask(user.token(), taskPublicId);
        TradeTask task = tradeTaskRepository.findByPublicId(UUID.fromString(taskPublicId)).orElseThrow();
        return new R13Context(user, instrumentId, taskPublicId, task);
    }

    private Instant freshClosedBarOpen() {
        return Instant.now().minusSeconds(360).truncatedTo(ChronoUnit.SECONDS);
    }

    private void seedCandle(String instrumentId, Instant openTime) {
        BigDecimal closePrice = BigDecimal.valueOf(100);
        candleRepository.save(new Candle(
                instrumentId, "BINANCE", INTERVAL, openTime,
                closePrice, closePrice.add(BigDecimal.ONE), closePrice.subtract(BigDecimal.ONE), closePrice,
                new BigDecimal("100"), "TEST", Instant.now(), Instant.now()));
    }

    private void saveCursor(R13Context ctx, long lastId, Instant updatedAt) {
        saveCursorWithoutEvaluation(ctx, lastId, updatedAt);
        // 第 15 轮：默认让进度对应的 K 线带有按策略评估事实，保持既有「进度到位 = 已评估」语义。
        saveEvaluation(ctx, Instant.ofEpochSecond(lastId));
    }

    /** 只写 runner 进度、不写 strategy_evaluations（策略非 ACTIVE 期间收盘的 K 线）。 */
    private void saveCursorWithoutEvaluation(R13Context ctx, long lastId, Instant updatedAt) {
        String name = "strategy_runner:" + ctx.instrumentId() + ":" + INTERVAL;
        ExecutionTaskCursor cursor = cursorRepository.findById(name)
                .orElseGet(() -> ExecutionTaskCursor.of(name, lastId));
        cursor.setLastId(lastId);
        cursor.setUpdatedAt(updatedAt);
        cursorRepository.save(cursor);
    }

    /** 写入按策略评估事实（与 Python runner 的 GREATEST 单调更新一致）。 */
    private void saveEvaluation(R13Context ctx, Instant lastBarOpenTime) {
        saveEvaluation(ctx, lastBarOpenTime, "SUCCESS");
    }

    private void saveEvaluation(R13Context ctx, Instant lastBarOpenTime, String result) {
        jdbcTemplate.update(
                "insert into strategy_evaluations "
                        + "(strategy_id, instrument_id, interval, last_bar_open_time, "
                        + "last_result, last_evaluated_at) "
                        + "values (?, ?, ?, ?, ?, now()) "
                        + "on conflict (strategy_id, instrument_id, interval) do update set "
                        + "last_bar_open_time = greatest(strategy_evaluations.last_bar_open_time, "
                        + "excluded.last_bar_open_time), "
                        + "last_result = case when excluded.last_bar_open_time >= "
                        + "strategy_evaluations.last_bar_open_time then excluded.last_result "
                        + "else strategy_evaluations.last_result end, "
                        + "last_evaluated_at = case when excluded.last_bar_open_time >= "
                        + "strategy_evaluations.last_bar_open_time then now() "
                        + "else strategy_evaluations.last_evaluated_at end",
                ctx.task().getStrategyId(),
                ctx.instrumentId(),
                INTERVAL,
                Timestamp.from(lastBarOpenTime),
                result);
    }

    private void seedStrategyVersion(Long strategyId) {
        Strategy strategy = strategyRepository.findById(strategyId).orElseThrow();
        if (strategyVersionRepository.findTopByStrategyIdOrderByVersionNoDesc(strategyId).isEmpty()) {
            Instant now = Instant.now();
            strategyVersionRepository.save(new StrategyVersion(
                    strategy, 1, "PYTHON",
                    "def on_bar(ctx):\n    return {'side': 'FLAT'}\n",
                    "def on_bar(ctx):\n    return {'side': 'FLAT'}\n",
                    "OK", null, now));
        }
    }

    private void insertSignal(R13Context ctx, Instant barTime, Instant createdAt) {
        signalRepository.save(new Signal(
                ctx.task().getStrategyId(), null, ctx.task().getSubscriptionId(),
                ctx.instrumentId(), INTERVAL, "BUY", BigDecimal.ONE, barTime,
                Map.of(), "r13-diagnosis-test", createdAt));
    }

    private JsonNode diagnosisBody(R13Context ctx) throws Exception {
        MvcResult result = mockMvc.perform(get("/api/v1/trade-tasks/" + ctx.taskPublicId() + "/diagnosis")
                        .header(HttpHeaders.AUTHORIZATION, bearer(ctx.user().token())))
                .andExpect(status().isOk())
                .andReturn();
        return jsonMapper.readTree(result.getResponse().getContentAsString());
    }

    private boolean hasCheck(JsonNode body, String code) {
        for (JsonNode check : body.get("checks")) {
            if (code.equals(check.get("code").asString())) {
                return true;
            }
        }
        return false;
    }

    private JsonNode check(JsonNode body, String code) {
        for (JsonNode check : body.get("checks")) {
            if (code.equals(check.get("code").asString())) {
                return check;
            }
        }
        throw new AssertionError("diagnosis check not found: " + code);
    }

    private String checkLevel(JsonNode body, String code) {
        return check(body, code).get("level").asString();
    }

    private String checkMessage(JsonNode body, String code) {
        return check(body, code).get("message").asString();
    }

    private String checkHint(JsonNode body, String code) {
        JsonNode hint = check(body, code).get("hint");
        return hint == null || hint.isNull() ? null : hint.asString();
    }

    private JsonNode checkAt(JsonNode body, String code) {
        JsonNode at = check(body, code).get("at");
        return at == null || at.isNull() ? null : at;
    }

    private UserContext newUser() throws Exception {
        String email = "r13-diagnosis-" + System.nanoTime() + "@tradepulse.local";
        MvcResult registered = mockMvc.perform(post("/api/v1/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"123456\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        String token = jsonField(registered, "accessToken");
        User user = userRepository.findByEmailIgnoreCase(email).orElseThrow();
        return new UserContext(email, token, user.getId());
    }

    private static String bearer(String token) {
        return "Bearer " + token;
    }

    private String seedInstrument(String prefix) {
        String instrumentId = "BINANCE:SPOT:" + prefix
                + UUID.randomUUID().toString().substring(0, 6).toUpperCase();
        Instant now = Instant.now();
        instrumentRepository.save(new Instrument(
                instrumentId, AssetClass.CRYPTO, "BINANCE", prefix + "USDT",
                "r13 诊断测试", prefix, "USDT", "SPOT", "ACTIVE", now, now));
        return instrumentId;
    }

    private String seedStrategy(Long userId, String instrumentId) {
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "r13-diagnosis-" + UUID.randomUUID(), "CRYPTO",
                instrumentId, INTERVAL, "ACTIVE", 0, null, Instant.now(), Instant.now());
        strategy.setExecutionJson(Map.of("mode", "OFF"));
        return strategyRepository.save(strategy).getPublicId().toString();
    }

    private String createAccount(String token, String name, String cash) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/accounts")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"category\":\"CRYPTO\",\"venue\":\"BINANCE\",\"name\":\"" + name
                                + "\",\"cash\":\"" + cash + "\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private String createTask(
            String token, String accountPublicId, String strategyPublicId, String instrumentId)
            throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/trade-tasks")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"accountPublicId\":\"" + accountPublicId
                                + "\",\"strategyPublicId\":\"" + strategyPublicId
                                + "\",\"instrumentId\":\"" + instrumentId
                                + "\",\"interval\":\"" + INTERVAL
                                + "\",\"amount\":\"500\"}"))
                .andExpect(status().isCreated())
                .andReturn();
        return jsonField(result, "publicId");
    }

    private void enableTask(String token, String taskPublicId) throws Exception {
        mockMvc.perform(post("/api/v1/trade-tasks/" + taskPublicId + "/enable")
                        .header(HttpHeaders.AUTHORIZATION, bearer(token))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isOk());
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
