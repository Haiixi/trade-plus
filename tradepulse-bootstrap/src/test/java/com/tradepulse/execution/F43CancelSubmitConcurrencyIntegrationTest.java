package com.tradepulse.execution;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.BooleanSupplier;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.Mockito;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.context.annotation.Import;
import org.springframework.core.env.Environment;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.execution.support.DeepcoinTestServer;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.service.PaperService;
import com.tradepulse.web.ApiException;

/**
 * 第 26 轮 F-43 并发集成测试：撤单与真实提交（Python worker + 真实 PostgreSQL + 回环假 Deepcoin）。
 *
 * <p>覆盖：撤单读到 NEW 后真实 worker mark_submitted + 交易所接受，撤单不得覆盖为 CANCELLED；
 * 撤单先提交则意图 PENDING→CANCELED 且 mark_submitted 返回 false、零外写；真实 POST 在途时
 * 撤单必须 409 安全拒绝且不改本地状态、不产生额外外部写。无 sleep/固定延时，使用 spy 屏障、
 * Deepcoin pause、latch 与 pg/DB 条件轮询。
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@AutoConfigureMockMvc
@Import(RealExecutionFixtureService.class)
class F43CancelSubmitConcurrencyIntegrationTest {

    private static final String INTERNAL_TOKEN = "r26-f43-internal-token";
    private static final String AIK = "tradepulse-dev-aes-key-32bytes!!";
    private static final String BTC = RealExecutionFixtureService.BTC;
    private static final String SPEC_JSON =
            "{\"ctVal\":\"0.001\",\"ctValCcy\":\"BTC\",\"lotSz\":\"1\",\"minSz\":\"1\","
                    + "\"tickSz\":\"0.1\",\"maxMktSz\":\"100000\",\"maxLmtSz\":\"100000\","
                    + "\"lever\":\"5\",\"state\":\"live\",\"quoteCcy\":\"USDT\",\"ctType\":\"linear\"}";
    private static final DeepcoinTestServer DEEPCOIN = new DeepcoinTestServer().start();

    @DynamicPropertySource
    static void deepcoinProperties(DynamicPropertyRegistry registry) {
        registry.add("server.address", () -> "127.0.0.1");
        registry.add("tradepulse.deepcoin.base-url", () -> DEEPCOIN.baseUrl());
        registry.add("tradepulse.deepcoin.real-submit-armed", () -> "true");
        registry.add("tradepulse.internal-token", () -> INTERNAL_TOKEN);
    }

    @AfterAll
    static void shutdownServer() {
        DEEPCOIN.shutdown();
    }

    @LocalServerPort
    private int port;
    @Autowired
    private RealExecutionFixtureService fixtures;
    @Autowired
    private PaperService paperService;
    @Autowired
    private OrderSubmitIntentRepository intentRepository;
    @Autowired
    private JdbcTemplate jdbcTemplate;
    @Autowired
    private Environment environment;

    @MockitoSpyBean
    private OrderRepository orderRepository;

    @BeforeEach
    void resetServer() {
        DEEPCOIN.reset();
    }

    @AfterEach
    void cleanup() {
        DEEPCOIN.reset();
        Mockito.reset(orderRepository);
    }

    // ------------------------------------------------------------------
    // helpers

    private record Scenario(Fixture f, OrderSubmitIntent intent, Order order) {
    }

    private Scenario fresh() {
        DEEPCOIN.reset();
        Fixture f = fixtures.newRealFixture(BTC, "100000", "60000", true, true);
        fixtures.prepareFreshCandle(BTC, "1h", new BigDecimal("100000"));
        OrderSubmitIntent intent = fixtures.seedOrderAndIntent(
                f, "PENDING", "LONG", "OPEN", "MARKET",
                new BigDecimal("0.01"), new BigDecimal("100000"), new BigDecimal("200"));
        int updated = jdbcTemplate.update(
                "update order_submit_intents set spec_json = cast(? as jsonb) where id = ?",
                SPEC_JSON, intent.getId());
        assertThat(updated).isEqualTo(1);
        intent = intentRepository.findById(intent.getId()).orElseThrow();
        Order order = orderRepository.findById(intent.getOrderId()).orElseThrow();
        return new Scenario(f, intent, order);
    }

    private record CancelCapture(OrderResponse response, Throwable failure) {
    }

    private CancelCapture cancelQuietly(AuthUserPrincipal principal, String orderPublicId) {
        try {
            return new CancelCapture(paperService.cancelOrder(principal, orderPublicId), null);
        } catch (Throwable ex) {
            return new CancelCapture(null, ex);
        }
    }

    private static void awaitLatch(CountDownLatch latch, String description, long timeoutSeconds) {
        try {
            if (!latch.await(timeoutSeconds, TimeUnit.SECONDS)) {
                throw new AssertionError("等待超时：" + description);
            }
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new AssertionError("等待被中断：" + description, ex);
        }
    }

    private static ExecutorService namedPool(String name) {
        return Executors.newSingleThreadExecutor(r -> new Thread(r, name));
    }

    private static void awaitCondition(String description, BooleanSupplier condition) {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(15);
        while (System.nanoTime() < deadline) {
            if (condition.getAsBoolean()) {
                return;
            }
            Thread.onSpinWait();
        }
        throw new AssertionError("等待条件超时：" + description);
    }

    private static void awaitQuietly(Future<?> future, long timeoutSeconds) {
        if (future == null) {
            return;
        }
        try {
            future.get(timeoutSeconds, TimeUnit.SECONDS);
        } catch (Exception ignored) {
            // 清理阶段仅用于等待后台任务收敛
        }
    }

    private static String summarize(Throwable failure) {
        if (failure == null) {
            return "none";
        }
        String raw = failure.getClass().getSimpleName() + ": " + failure.getMessage();
        if (failure instanceof ApiException api) {
            raw += " [status=" + api.getHttpStatus().value() + ", messageZh="
                    + api.getMessageZh() + "]";
        }
        if (failure.getCause() != null) {
            raw += " <- " + failure.getCause().getClass().getSimpleName() + ": "
                    + failure.getCause().getMessage();
        }
        raw = sanitize(raw);
        return raw.length() > 600 ? raw.substring(0, 600) : raw;
    }

    private static String sanitize(String output) {
        String sanitized = output == null ? "" : output;
        sanitized = sanitized.replaceAll("postgresql://[^\\s\"']+", "postgresql://<redacted>");
        sanitized = sanitized.replaceAll("jdbc:[^\\s\"']+", "jdbc:<redacted>");
        if (INTERNAL_TOKEN != null && !INTERNAL_TOKEN.isEmpty()) {
            sanitized = sanitized.replace(INTERNAL_TOKEN, "<redacted-token>");
        }
        return sanitized;
    }

    private static String intentDiag(OrderSubmitIntent intent) {
        if (intent == null) {
            return "intent=null";
        }
        return "intentState=" + intent.getState()
                + " lastReason=" + sanitize(String.valueOf(intent.getLastReason()));
    }

    private void assertOrderAccepted(String context, Order order, OrderSubmitIntent intent) {
        System.out.println("R26 F43 " + context
                + " order=" + order.getStatus()
                + " " + intentDiag(intent)
                + " venueOrderId=" + order.getVenueOrderId()
                + " intentVenueOrderId=" + intent.getVenueOrderId()
                + " tradeWrites=" + DEEPCOIN.tradeWriteRequests());
        assertThat(order.getStatus()).as("%s: 订单必须为 SUBMITTED；%s",
                        context, intentDiag(intent))
                .isEqualTo("SUBMITTED");
        assertThat(intent.getState()).as("%s: 意图必须为 OPEN；%s", context, intentDiag(intent))
                .isEqualTo(OrderSubmitIntent.STATE_OPEN);
        assertThat(order.getVenueOrderId()).as("%s: 订单必须绑定交易所订单号", context)
                .isNotBlank();
        assertThat(intent.getVenueOrderId()).as("%s: 意图必须绑定交易所订单号", context)
                .isNotBlank();
        assertThat(intent.getVenueOrderId()).as("%s: 订单/意图交易所订单号必须一致", context)
                .isEqualTo(order.getVenueOrderId());
        assertThat(DEEPCOIN.tradeWriteRequests()).as("%s: 仅应有一次外部 POST", context)
                .isEqualTo(1);
    }

    // ------------------------------------------------------------------
    // 1. 撤单读到 NEW 后阻塞；worker 完成提交并被接受；撤单不得覆盖为 CANCELLED

    @Test
    void cancelReadsNewThenWorkerAccepted_cancelMustNotOverwriteOrder() throws Exception {
        Scenario s = fresh();
        UUID orderPublicId = s.order().getPublicId();

        CountDownLatch cancelRead = new CountDownLatch(1);
        CountDownLatch releaseCancel = new CountDownLatch(1);
        AtomicBoolean firstCancelRead = new AtomicBoolean(true);
        final long targetOrderId = s.order().getId();
        final UUID targetPublicId = orderPublicId;
        Mockito.doAnswer(invocation -> {
            Object result = targetPublicId.equals(invocation.getArgument(0))
                    ? orderRepository.findById(targetOrderId)
                    : java.util.Optional.empty();
            if ("cancel-thread".equals(Thread.currentThread().getName())
                    && firstCancelRead.compareAndSet(true, false)) {
                cancelRead.countDown();
                awaitLatch(releaseCancel, "releaseCancel", 20);
            }
            return result;
        }).when(orderRepository).findByPublicId(Mockito.any(UUID.class));

        ExecutorService cancelPool = namedPool("cancel-thread");
        Future<CancelCapture> cancelFuture = null;
        try {
            cancelFuture = cancelPool.submit(
                    () -> cancelQuietly(s.f().principal(), orderPublicId.toString()));
            awaitLatch(cancelRead, "cancel 已读到 NEW 并停在继续决策之前", 15);

            String workerResult = runWorkerToCompletion(s.order());
            assertThat(workerResult).isEqualTo("OK");

            Order afterWorker = orderRepository.findByPublicId(orderPublicId).orElseThrow();
            OrderSubmitIntent intentAfterWorker =
                    intentRepository.findById(s.intent().getId()).orElseThrow();
            assertOrderAccepted("T1 afterWorker", afterWorker, intentAfterWorker);

            releaseCancel.countDown();
            CancelCapture cancel = cancelFuture.get(30, TimeUnit.SECONDS);
            Order finalOrder = orderRepository.findByPublicId(orderPublicId).orElseThrow();
            OrderSubmitIntent finalIntent =
                    intentRepository.findById(s.intent().getId()).orElseThrow();
            System.out.println("R26 F43 T1 cancel="
                    + (cancel.failure() == null
                            ? "OK status=" + (cancel.response() == null
                                    ? null : cancel.response().status())
                            : "FAIL " + summarize(cancel.failure()))
                    + " finalOrder=" + finalOrder.getStatus()
                    + " finalIntent=" + finalIntent.getState()
                    + " finalIntentLastReason=" + sanitize(String.valueOf(finalIntent.getLastReason()))
                    + " finalVenueOrderId=" + finalOrder.getVenueOrderId()
                    + " finalIntentVenue=" + finalIntent.getVenueOrderId()
                    + " tradeWrites=" + DEEPCOIN.tradeWriteRequests());

            assertThat(finalOrder.getStatus())
                    .as("撤单不得把已 SUBMITTED/接受的订单覆盖为 CANCELLED；finalOrder=%s finalIntent=%s lastReason=%s finalVenueOrderId=%s finalIntentVenue=%s writes=%s",
                            finalOrder.getStatus(), finalIntent.getState(),
                            sanitize(String.valueOf(finalIntent.getLastReason())),
                            finalOrder.getVenueOrderId(), finalIntent.getVenueOrderId(),
                            DEEPCOIN.tradeWriteRequests())
                    .isEqualTo("SUBMITTED");
            assertThat(finalIntent.getState()).isEqualTo(OrderSubmitIntent.STATE_OPEN);
            assertThat(finalIntent.getVenueOrderId()).isNotBlank();
            assertThat(finalOrder.getVenueOrderId()).isNotBlank();
            assertThat(finalIntent.getVenueOrderId()).isEqualTo(finalOrder.getVenueOrderId());
            assertThat(DEEPCOIN.tradeWriteRequests()).isEqualTo(1);
            assertThat(cancel.response()).isNull();
            assertThat(cancel.failure()).isInstanceOf(ApiException.class);
            assertThat(((ApiException) cancel.failure()).getHttpStatus().value()).isEqualTo(409);
        } finally {
            releaseCancel.countDown();
            awaitQuietly(cancelFuture, 15);
            cancelPool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // 2. 撤单先成功提交：意图条件取消、mark_submitted 返回 false、零外写

    @Test
    void cancelCommittedFirst_markSubmittedReturnsFalse_noSend_intentCanceled() throws Exception {
        Scenario s = fresh();
        OrderResponse response = paperService.cancelOrder(
                s.f().principal(), s.order().getPublicId().toString());
        String markResult = runMarkSubmitted(s.order());
        Order finalOrder = orderRepository.findById(s.order().getId()).orElseThrow();
        OrderSubmitIntent finalIntent =
                intentRepository.findById(s.intent().getId()).orElseThrow();
        System.out.println("R26 F43 T2 cancelStatus=" + response.status()
                + " finalOrder=" + finalOrder.getStatus()
                + " finalIntent=" + finalIntent.getState()
                + " finalIntentLastReason=" + sanitize(String.valueOf(finalIntent.getLastReason()))
                + " markSubmitted=" + markResult
                + " tradeWrites=" + DEEPCOIN.tradeWriteRequests());

        assertThat(response.status()).isEqualTo("CANCELLED");
        assertThat(finalOrder.getStatus()).isEqualTo("CANCELLED");
        assertThat(markResult).isEqualTo("FALSE");
        assertThat(finalIntent.getState())
                .as("撤单先提交必须条件取消 PENDING 意图；finalIntent=%s", finalIntent.getState())
                .isEqualTo(OrderSubmitIntent.STATE_CANCELED);
        assertThat(DEEPCOIN.tradeWriteRequests()).isZero();
        assertThat(DEEPCOIN.nonGetRequests()).isZero();
    }

    // ------------------------------------------------------------------
    // 3. 真实 POST 在途时撤单必须安全拒绝；worker 放行后接受并绑定

    @Test
    void cancelWhileRealPostInFlight_conflictNoLocalCancel_workerCompletesAccepted()
            throws Exception {
        Scenario s = fresh();
        DeepcoinTestServer.PauseOnPath pause =
                DEEPCOIN.pauseOnceOnPath("/deepcoin/trade/order");
        ExecutorService workerPool = namedPool("python-worker");
        Future<String> workerFuture = null;
        try {
            workerFuture = workerPool.submit(() -> runWorkerToCompletion(s.order()));
            boolean reached = pause.awaitReached(20_000);
            if (!reached) {
                String detail = "running";
                if (workerFuture.isDone()) {
                    try {
                        detail = "result=" + workerFuture.get();
                    } catch (ExecutionException ex) {
                        detail = "failure=" + summarize(ex.getCause());
                    }
                }
                Order dbOrder = orderRepository.findById(s.order().getId()).orElse(null);
                OrderSubmitIntent dbIntent =
                        intentRepository.findById(s.intent().getId()).orElse(null);
                throw new AssertionError("Python worker 未到达 POST 暂停点；detail=" + detail
                        + " order=" + (dbOrder == null ? null : dbOrder.getStatus())
                        + " rejectReason=" + (dbOrder == null
                                ? null : sanitize(dbOrder.getRejectReason()))
                        + " " + intentDiag(dbIntent)
                        + " intentLastDetail=" + (dbIntent == null
                                ? null : sanitize(dbIntent.getLastDetail()))
                        + " tradeWrites=" + DEEPCOIN.tradeWriteRequests());
            }

            awaitCondition("真实 POST 在途时数据库状态应为 orders=SUBMITTED、intent=UNKNOWN", () -> {
                String orderStatus = jdbcTemplate.queryForObject(
                        "select status from orders where id = ?", String.class, s.order().getId());
                String intentState = jdbcTemplate.queryForObject(
                        "select state from order_submit_intents where id = ?",
                        String.class, s.intent().getId());
                return "SUBMITTED".equals(orderStatus) && "UNKNOWN".equals(intentState);
            });

            long writesBeforeCancel = DEEPCOIN.tradeWriteRequests();
            CancelCapture cancel =
                    cancelQuietly(s.f().principal(), s.order().getPublicId().toString());
            long writesAfterCancel = DEEPCOIN.tradeWriteRequests();
            Order orderDuringCancel = orderRepository.findById(s.order().getId()).orElseThrow();
            OrderSubmitIntent intentDuringCancel =
                    intentRepository.findById(s.intent().getId()).orElseThrow();
            System.out.println("R26 F43 T3 inFlight cancel="
                    + (cancel.failure() == null
                            ? "OK status=" + (cancel.response() == null
                                    ? null : cancel.response().status())
                            : "FAIL " + summarize(cancel.failure()))
                    + " order=" + orderDuringCancel.getStatus()
                    + " intent=" + intentDuringCancel.getState()
                    + " intentLastReason="
                    + sanitize(String.valueOf(intentDuringCancel.getLastReason()))
                    + " writesBeforeCancel=" + writesBeforeCancel
                    + " writesAfterCancel=" + writesAfterCancel);

            assertThat(writesBeforeCancel).isEqualTo(1);
            assertThat(writesAfterCancel).isEqualTo(writesBeforeCancel);
            assertThat(cancel.response()).isNull();
            assertThat(cancel.failure()).isInstanceOf(ApiException.class);
            assertThat(((ApiException) cancel.failure()).getHttpStatus().value()).isEqualTo(409);
            assertThat(orderDuringCancel.getStatus()).isEqualTo("SUBMITTED");
            assertThat(intentDuringCancel.getState()).isEqualTo(OrderSubmitIntent.STATE_UNKNOWN);

            pause.release();
            String workerResult;
            try {
                workerResult = workerFuture.get(30, TimeUnit.SECONDS);
            } catch (ExecutionException ex) {
                throw new AssertionError("Python worker 失败：" + summarize(ex.getCause()),
                        ex.getCause());
            }
            assertThat(workerResult).isEqualTo("OK");

            Order finalOrder = orderRepository.findById(s.order().getId()).orElseThrow();
            OrderSubmitIntent finalIntent =
                    intentRepository.findById(s.intent().getId()).orElseThrow();
            assertOrderAccepted("T3 afterRelease", finalOrder, finalIntent);

            CancelCapture secondCancel =
                    cancelQuietly(s.f().principal(), s.order().getPublicId().toString());
            Order afterSecondCancel = orderRepository.findById(s.order().getId()).orElseThrow();
            OrderSubmitIntent intentAfterSecondCancel =
                    intentRepository.findById(s.intent().getId()).orElseThrow();
            System.out.println("R26 F43 T3 secondCancel="
                    + (secondCancel.failure() == null
                            ? "OK status=" + (secondCancel.response() == null
                                    ? null : secondCancel.response().status())
                            : "FAIL " + summarize(secondCancel.failure()))
                    + " order=" + afterSecondCancel.getStatus()
                    + " intent=" + intentAfterSecondCancel.getState()
                    + " intentLastReason="
                    + sanitize(String.valueOf(intentAfterSecondCancel.getLastReason()))
                    + " tradeWrites=" + DEEPCOIN.tradeWriteRequests());
            assertThat(secondCancel.response()).isNull();
            assertThat(secondCancel.failure()).isInstanceOf(ApiException.class);
            assertThat(((ApiException) secondCancel.failure()).getHttpStatus().value())
                    .isEqualTo(409);
            assertThat(afterSecondCancel.getStatus()).isEqualTo("SUBMITTED");
            assertThat(intentAfterSecondCancel.getState())
                    .isEqualTo(OrderSubmitIntent.STATE_OPEN);
            assertThat(afterSecondCancel.getVenueOrderId())
                    .isEqualTo(intentAfterSecondCancel.getVenueOrderId());
            assertThat(DEEPCOIN.tradeWriteRequests()).isEqualTo(1);
        } finally {
            pause.release();
            awaitQuietly(workerFuture, 30);
            workerPool.shutdownNow();
        }
    }

    // ------------------------------------------------------------------
    // Python worker / DB helpers

    private static final String WORKER_CODE = """
            import sys
            from tradepulse_runtime.execution_engine import db, engine
            conn = db.connect()
            order = None
            try:
                order = db.claim_public_id(conn, sys.argv[1])
                if order is None:
                    print("RESULT=CLAIM_NONE")
                    sys.exit(2)
                engine.process_order(conn, order)
                print("RESULT=OK")
            finally:
                if order is not None:
                    try:
                        db.release_order_claim(conn, int(order["id"]))
                    except Exception:
                        pass
                conn.close()
            """;

    private static final String MARK_SUBMITTED_CODE = """
            import sys
            from tradepulse_runtime.execution_engine import db
            conn = db.connect()
            try:
                changed = db.mark_submitted(conn, int(sys.argv[1]))
                conn.commit()
                print("RESULT=" + ("TRUE" if changed else "FALSE"))
            finally:
                conn.close()
            """;

    private record PythonRun(Process process, Path outputFile) {
        String awaitResult() throws Exception {
            boolean finished = process.waitFor(30, TimeUnit.SECONDS);
            String output = Files.exists(outputFile)
                    ? Files.readString(outputFile, StandardCharsets.UTF_8)
                    : "";
            if (!finished) {
                process.destroyForcibly();
                throw new AssertionError("Python 子进程超时：" + sanitize(output));
            }
            if (process.exitValue() != 0) {
                throw new AssertionError("Python 子进程失败 exit=" + process.exitValue()
                        + " output=" + sanitize(output));
            }
            for (String line : output.split("\\R")) {
                if (line.startsWith("RESULT=")) {
                    return line.substring("RESULT=".length()).trim();
                }
            }
            throw new AssertionError("Python 子进程输出缺少 RESULT：" + sanitize(output));
        }

        void close() {
            if (process.isAlive()) {
                process.destroyForcibly();
            }
            try {
                Files.deleteIfExists(outputFile);
            } catch (Exception ignored) {
                // ignore cleanup
            }
        }
    }

    private String runWorkerToCompletion(Order order) throws Exception {
        PythonRun run = startPython("r26-f43-worker-", WORKER_CODE,
                order.getPublicId().toString());
        try {
            return run.awaitResult();
        } finally {
            run.close();
        }
    }

    private String runMarkSubmitted(Order order) throws Exception {
        PythonRun run = startPython("r26-f43-mark-submitted-", MARK_SUBMITTED_CODE,
                Long.toString(order.getId()));
        try {
            return run.awaitResult();
        } finally {
            run.close();
        }
    }

    private PythonRun startPython(String prefix, String code, String... args) throws Exception {
        Path repoRoot = locateRepoRoot();
        Path python = repoRoot.resolve("runtime/python/.venv/bin/python");
        Path scriptDir = repoRoot.resolve("runtime/python");
        if (!Files.isExecutable(python)) {
            throw new AssertionError("缺少 Python venv 解释器：" + python);
        }
        List<String> command = new ArrayList<>();
        command.add(python.toString());
        command.add("-c");
        command.add(code);
        command.addAll(List.of(args));
        Path output = Files.createTempFile(prefix, ".log");
        ProcessBuilder builder = new ProcessBuilder(command);
        builder.directory(scriptDir.toFile());
        builder.environment().put("PG_DSN", postgresDsn());
        builder.environment().put("PYTHONPATH", scriptDir.toString());
        builder.environment().put("PYTHONUNBUFFERED", "1");
        builder.environment().put("TRADEPULSE_DEEPCOIN_BASE_URL", DEEPCOIN.baseUrl());
        builder.environment().put("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true");
        builder.environment().put("TRADEPULSE_RISK_API_BASE_URL", "http://127.0.0.1:" + port);
        builder.environment().put("TRADEPULSE_INTERNAL_TOKEN", INTERNAL_TOKEN);
        builder.environment().put("TRADEPULSE_RISK_API_TIMEOUT_SEC", "5");
        builder.environment().put("TRADEPULSE_SECRETS_AES_KEY", AIK);
        builder.redirectErrorStream(true);
        builder.redirectOutput(output.toFile());
        try {
            return new PythonRun(builder.start(), output);
        } catch (Exception ex) {
            Files.deleteIfExists(output);
            throw ex;
        }
    }

    private String postgresDsn() throws Exception {
        String jdbcUrl;
        String user;
        try (Connection connection = jdbcTemplate.getDataSource().getConnection()) {
            DatabaseMetaData meta = connection.getMetaData();
            jdbcUrl = meta.getURL();
            user = meta.getUserName();
        }
        String password = environment.getProperty("spring.datasource.password", "");
        String raw = jdbcUrl.startsWith("jdbc:") ? jdbcUrl.substring(5) : jdbcUrl;
        URI uri = URI.create(raw);
        StringBuilder dsn = new StringBuilder("postgresql://");
        dsn.append(URLEncoder.encode(user, StandardCharsets.UTF_8));
        if (!password.isEmpty()) {
            dsn.append(':').append(URLEncoder.encode(password, StandardCharsets.UTF_8));
        }
        dsn.append('@').append(uri.getHost());
        if (uri.getPort() > 0) {
            dsn.append(':').append(uri.getPort());
        }
        dsn.append(uri.getPath());
        return dsn.toString();
    }

    private static Path locateRepoRoot() {
        Path current = Paths.get(System.getProperty("user.dir")).toAbsolutePath();
        while (current != null) {
            if (Files.isDirectory(current.resolve("runtime/python"))
                    && Files.isDirectory(current.resolve("tradepulse-bootstrap"))) {
                return current;
            }
            current = current.getParent();
        }
        throw new IllegalStateException(
                "repository root not found from " + System.getProperty("user.dir"));
    }
}
