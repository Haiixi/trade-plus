package com.tradepulse.protection;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.fail;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.math.BigDecimal;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.MethodOrderer;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestMethodOrder;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.context.annotation.Import;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import org.testcontainers.utility.DockerImageName;

import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.execution.support.RealExecutionFixtureService;
import com.tradepulse.execution.support.RealExecutionFixtureService.Fixture;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.position.dto.response.PlanViews;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.position.service.OrderTokenStore;
import com.tradepulse.position.service.PositionPlanService;
import com.tradepulse.protection.domain.PositionProtection;
import com.tradepulse.protection.domain.ProtectionAction;
import com.tradepulse.protection.domain.ProtectionEvent;
import com.tradepulse.protection.domain.ProtectionLeg;
import com.tradepulse.protection.repo.PositionProtectionRepository;
import com.tradepulse.protection.repo.ProtectionActionRepository;
import com.tradepulse.protection.repo.ProtectionEventRepository;
import com.tradepulse.protection.repo.ProtectionLegRepository;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * F-54 真实跨语言闭环契约测试：Python 持仓保护执行器 ↔ 真实 Spring Boot ↔ 真实 PostgreSQL。
 *
 * <p>链路约束：
 * <ul>
 *   <li>订单 / 提交意图 / 保护行 / 腿 / 事件 / 动作 / 成交 / 持仓全部由真实 Java 服务与真实
 *       Python 执行引擎模块产生；测试代码不向这些业务表插入任何行。</li>
 *   <li>测试只通过既有夹具创建用户/账户/策略/订阅/资金桶/交易/计划/参考 K 线，以及通过
 *       替身控制 API 注入交易所行为与同步持仓视图。</li>
 *   <li>Python 子进程经真实 HTTP 调本测试进程内的 Spring 服务器（{@code @LocalServerPort}
 *       真实随机端口）的 {@code /internal/v1/execution/protections/actions} 与内部准入接口；
 *       pytest 输出中的 {@code [cross-language]} 行记录真实 URL/状态码/响应体原文，JUnit
 *       断言这些证据包含真实端口与期望响应片段。</li>
 *   <li>JUnit 使用仓储/JDBC 独立核对数据库终态，不只依赖 pytest 自述。</li>
 * </ul>
 *
 * <p>7 个场景分别使用独立用户/账户/任务夹具；场景 5（MARK_PRICE_UNAVAILABLE）分两个
 * pytest 阶段，中间由 JUnit 用既有夹具清除 K 线，确保派发时真实 Java 取不到现价。
 */
@Testcontainers
@TestMethodOrder(MethodOrderer.OrderAnnotation.class)
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@Import(RealExecutionFixtureService.class)
class ProtectionCrossLanguageContractTest {

    private static final String INTERNAL_TOKEN = "r29-cross-language-internal-token";
    /** 与 Python 侧 TRADEPULSE_SECRETS_AES_KEY 相同的测试密钥（base64 32 字节）。 */
    private static final String AES_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=";
    private static final String BTC = RealExecutionFixtureService.BTC;
    private static final String DEEPCOIN_INST = "BTC-USDT-SWAP";
    private static final String PYTHON_TEST_NODE = "tests/test_protection_cross_language.py::";

    private static final DockerImageName POSTGRES_IMAGE =
            DockerImageName.parse("postgres:16-alpine");

    @Container
    private static final PostgreSQLContainer POSTGRES =
            new PostgreSQLContainer(POSTGRES_IMAGE)
                    .withDatabaseName("tradepulse")
                    .withUsername("test")
                    .withPassword("test");

    static {
        // 保证 @DynamicPropertySource 解析前容器已就绪（@Container 扩展随后 start 幂等）。
        POSTGRES.start();
    }

    private static final Path REPO_ROOT = locateRepoRoot();
    private static final Path PYTHON = resolvePython(REPO_ROOT);
    private static final FakeServerHandle FAKE = startFakeServer(PYTHON, REPO_ROOT);
    private static final HttpClient HTTP =
            HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(5)).build();

    @DynamicPropertySource
    static void properties(DynamicPropertyRegistry registry) {
        registry.add("spring.datasource.url", POSTGRES::getJdbcUrl);
        registry.add("spring.datasource.username", POSTGRES::getUsername);
        registry.add("spring.datasource.password", POSTGRES::getPassword);
        // 测试 application.properties 默认用 Testcontainers JDBC 驱动（jdbc:tc:...）；
        // 本测试显式管理 @Container，需切回真实 PostgreSQL 驱动。
        registry.add("spring.datasource.driver-class-name", () -> "org.postgresql.Driver");
        registry.add("spring.flyway.enabled", () -> "true");
        registry.add("server.address", () -> "127.0.0.1");
        registry.add("tradepulse.deepcoin.base-url", () -> FAKE.baseUrl());
        registry.add("tradepulse.deepcoin.real-submit-armed", () -> "true");
        registry.add("tradepulse.internal-token", () -> INTERNAL_TOKEN);
        registry.add("tradepulse.secrets.aes-key", () -> AES_KEY);
        // 关闭测试无关的后台信号计划轮询，避免并发夹具噪音。
        registry.add("tradepulse.execution.signal-plan-enabled", () -> "false");
    }

    @LocalServerPort
    private int port;

    @Autowired
    private RealExecutionFixtureService fixtures;
    @Autowired
    private PositionPlanService positionPlanService;
    @Autowired
    private OrderTokenStore tokenStore;
    @Autowired
    private PositionPlanRepository planRepository;
    @Autowired
    private OrderRepository orderRepository;
    @Autowired
    private OrderSubmitIntentRepository intentRepository;
    @Autowired
    private PositionProtectionRepository protectionRepository;
    @Autowired
    private ProtectionActionRepository actionRepository;
    @Autowired
    private ProtectionEventRepository eventRepository;
    @Autowired
    private ProtectionLegRepository legRepository;
    @Autowired
    private JdbcTemplate jdbcTemplate;
    @Autowired
    private JsonMapper jsonMapper;

    @AfterAll
    static void shutdownFake() {
        if (FAKE == null || FAKE.process() == null) {
            return;
        }
        Process process = FAKE.process();
        if (process.isAlive()) {
            process.destroy();
            try {
                if (!process.waitFor(5, TimeUnit.SECONDS)) {
                    process.destroyForcibly();
                }
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                process.destroyForcibly();
            }
        }
    }

    // ------------------------------------------------------------------
    // 场景 1：全仓成功 CLOSE_SUBMITTED

    @Test
    @org.junit.jupiter.api.Order(1)
    void scenario1_fallbackCloseSubmitted_realJavaCreatesSingleCloseOrder() throws Exception {
        CrossFixture cf = prepareFixture();
        runPytest(
                cf,
                "fallback_close_submitted",
                PYTHON_TEST_NODE + "test_r29_cross_language_fallback_close_submitted",
                null,
                List.of(
                        protectionActionsUrl(),
                        "\"code\":\"CLOSE_SUBMITTED\""),
                Map.of());

        PositionProtection p = reloadProtection(cf);
        assertThat(p.getStatus()).isEqualTo("CLOSED");
        assertThat(p.getClosedAt()).isNotNull();
        assertThat(p.getFallbackOrderId()).isNotNull();

        List<Order> closes = nonProtectionCloseOrders(cf);
        assertThat(closes).hasSize(1);
        Order close = closes.get(0);
        assertThat(close.getId()).isEqualTo(p.getFallbackOrderId());
        assertThat(close.getStatus()).isEqualTo("FILLED");
        assertThat(close.getQuantity()).isEqualByComparingTo("0.01");
        assertThat(close.getPositionEffect()).isEqualTo("CLOSE");
        assertThat(close.getOrderSource()).isNotEqualToIgnoringCase("PROTECTION");

        assertThat(count("SELECT COUNT(*) FROM orders WHERE trade_task_id = ?", taskId(cf)))
                .isEqualTo(2);
        List<OrderSubmitIntent> intents =
                intentRepository.findByTradeTaskIdOrderByIdDesc(taskId(cf));
        assertThat(intents).hasSize(2);
        assertThat(intents).allMatch(intent -> "FILLED".equals(intent.getState()));
        assertThat(intents)
                .filteredOn(intent -> intent.getOrderId().equals(close.getId()))
                .singleElement()
                .satisfies(intent -> {
                    assertThat(intent.getContracts()).isEqualByComparingTo("10");
                    assertThat(intent.getPositionEffect()).isEqualTo("CLOSE");
                });
        assertThat(count(
                        "SELECT COUNT(*) FROM fills WHERE order_id IN "
                                + "(SELECT id FROM orders WHERE trade_task_id = ?)",
                        taskId(cf)))
                .isEqualTo(2);
        assertThat(count(
                        "SELECT COUNT(*) FROM positions WHERE trade_task_id = ? AND quantity > 0",
                        taskId(cf)))
                .isZero();

        List<ProtectionAction> actions = actions(cf);
        assertThat(actions).hasSize(1);
        ProtectionAction action = actions.get(0);
        assertThat(action.getActor()).isEqualTo("SYSTEM");
        assertThat(action.getAction()).isEqualTo("FALLBACK_CLOSE");
        assertThat(action.getIdempotencyKey()).isEqualTo("auto-fallback-1");
        assertThat(action.getStatus()).isEqualTo("APPLIED");
        assertThat(action.getAppliedAt()).isNotNull();
        assertThat(action.getErrorCode()).isNull();
        JsonNode result = jsonMapper.readTree(action.getResult());
        assertThat(result.get("applied").asBoolean()).isTrue();
        assertThat(result.get("code").asString()).isEqualTo("CLOSE_SUBMITTED");
        assertThat(result.get("orderPublicId").asString())
                .isEqualTo(close.getPublicId().toString());

        assertThat(eventCount(cf, "fallback_requested")).isEqualTo(1);
        assertThat(eventCount(cf, "retry_exhausted")).isEqualTo(1);
        assertThat(eventCount(cf, "fallback_submitted")).isEqualTo(1); // Java 写
        assertThat(eventCount(cf, "fallback_dispatch_outcome")).isEqualTo(1); // Python 写
        assertThat(eventCount(cf, "fallback_filled")).isEqualTo(1);
        assertThat(eventCount(cf, "closed")).isEqualTo(1);
        assertThat(eventCount(cf, "fallback_failed")).isZero();
        assertThat(eventCount(cf, "fallback_retry_scheduled")).isZero();
        assertRejectedStopLossLegs(cf, 4);
        assertNoPendingTriggerOrders();
    }

    // ------------------------------------------------------------------
    // 场景 2：全仓在途 EXISTING_CLOSE

    @Test
    @org.junit.jupiter.api.Order(2)
    void scenario2_existingCloseFullInFlight_reusesRestCloseOrderOnly() throws Exception {
        CrossFixture cf = prepareFixture();
        runPytest(
                cf,
                "existing_close_full_in_flight",
                PYTHON_TEST_NODE + "test_r29_cross_language_existing_close_full_in_flight",
                null,
                List.of(
                        protectionActionsUrl(),
                        "\"code\":\"EXISTING_CLOSE\""),
                Map.of());

        PositionProtection p = reloadProtection(cf);
        assertThat(p.getStatus()).isEqualTo("CLOSED");
        assertThat(p.getClosedAt()).isNotNull();
        assertThat(p.getFallbackOrderId()).isNotNull();

        List<Order> closes = nonProtectionCloseOrders(cf);
        assertThat(closes).hasSize(1); // 不出现第二张全平单
        Order close = closes.get(0);
        assertThat(close.getId()).isEqualTo(p.getFallbackOrderId());
        assertThat(close.getStatus()).isEqualTo("FILLED");
        assertThat(close.getQuantity()).isEqualByComparingTo("0.01");

        assertThat(count("SELECT COUNT(*) FROM orders WHERE trade_task_id = ?", taskId(cf)))
                .isEqualTo(2);
        List<OrderSubmitIntent> intents =
                intentRepository.findByTradeTaskIdOrderByIdDesc(taskId(cf));
        assertThat(intents).hasSize(2);
        assertThat(intents).allMatch(intent -> "FILLED".equals(intent.getState()));
        assertThat(count(
                        "SELECT COUNT(*) FROM fills WHERE order_id IN "
                                + "(SELECT id FROM orders WHERE trade_task_id = ?)",
                        taskId(cf)))
                .isEqualTo(2);
        assertThat(count(
                        "SELECT COUNT(*) FROM positions WHERE trade_task_id = ? AND quantity > 0",
                        taskId(cf)))
                .isZero();

        List<ProtectionAction> actions = actions(cf);
        assertThat(actions).hasSize(1);
        ProtectionAction action = actions.get(0);
        assertThat(action.getIdempotencyKey()).isEqualTo("auto-fallback-1");
        assertThat(action.getStatus()).isEqualTo("APPLIED");
        assertThat(action.getAppliedAt()).isNotNull();
        JsonNode result = jsonMapper.readTree(action.getResult());
        assertThat(result.get("applied").asBoolean()).isTrue();
        assertThat(result.get("code").asString()).isEqualTo("EXISTING_CLOSE");
        assertThat(result.get("orderPublicId").asString())
                .isEqualTo(close.getPublicId().toString());

        assertThat(eventCount(cf, "fallback_existing_close")).isEqualTo(1); // Java 写
        assertThat(eventCount(cf, "fallback_submitted")).isZero();
        assertThat(eventCount(cf, "fallback_dispatch_outcome")).isEqualTo(1);
        assertThat(eventCount(cf, "fallback_filled")).isEqualTo(1);
        assertThat(eventCount(cf, "closed")).isEqualTo(1);
        assertThat(eventCount(cf, "fallback_failed")).isZero();
        // 首次派发时指向不可达端口保留 PENDING 的真实网络失败退避事件
        assertThat(eventCount(cf, "fallback_retry_scheduled")).isEqualTo(1);
        assertRejectedStopLossLegs(cf, 4);
        assertNoPendingTriggerOrders();
    }

    // ------------------------------------------------------------------
    // 场景 3：部分平仓在途 PARTIAL_CLOSE_IN_FLIGHT → 补发 CLOSE_SUBMITTED

    @Test
    @org.junit.jupiter.api.Order(3)
    void scenario3_partialCloseInFlight_thenSingleFullCloseForRemaining() throws Exception {
        CrossFixture cf = prepareFixture();
        runPytest(
                cf,
                "partial_close_in_flight_then_submitted",
                PYTHON_TEST_NODE
                        + "test_r29_cross_language_partial_close_in_flight_then_submitted",
                null,
                List.of(
                        protectionActionsUrl(),
                        "\"code\":\"PARTIAL_CLOSE_IN_FLIGHT\"",
                        "\"code\":\"CLOSE_SUBMITTED\""),
                Map.of());

        PositionProtection p = reloadProtection(cf);
        assertThat(p.getStatus()).isEqualTo("CLOSED");
        assertThat(p.getClosedAt()).isNotNull();
        assertThat(p.getFallbackOrderId()).isNotNull();

        List<Order> closes = nonProtectionCloseOrders(cf);
        assertThat(closes).hasSize(2); // 真实 REST 部分平仓 + 兜底全平剩余
        List<Order> fullCloses = closes.stream()
                .filter(order -> order.getQuantity().compareTo(new BigDecimal("0.008")) == 0)
                .toList();
        assertThat(fullCloses).hasSize(1);
        Order fullClose = fullCloses.get(0);
        assertThat(fullClose.getId()).isEqualTo(p.getFallbackOrderId());
        assertThat(fullClose.getStatus()).isEqualTo("FILLED");
        assertThat(fullClose.getDirection()).isEqualTo("LONG");
        assertThat(fullClose.getSide()).isEqualTo("SELL");
        List<Order> partialCloses = closes.stream()
                .filter(order -> order.getQuantity().compareTo(new BigDecimal("0.002")) == 0)
                .toList();
        assertThat(partialCloses).hasSize(1);
        assertThat(partialCloses.get(0).getStatus()).isEqualTo("FILLED");

        assertThat(count("SELECT COUNT(*) FROM orders WHERE trade_task_id = ?", taskId(cf)))
                .isEqualTo(3);
        List<OrderSubmitIntent> intents =
                intentRepository.findByTradeTaskIdOrderByIdDesc(taskId(cf));
        assertThat(intents).hasSize(3);
        assertThat(intents).allMatch(intent -> "FILLED".equals(intent.getState()));
        assertThat(intents)
                .filteredOn(intent -> intent.getOrderId().equals(fullClose.getId()))
                .singleElement()
                .satisfies(intent -> {
                    assertThat(intent.getContracts()).isEqualByComparingTo("8");
                    assertThat(intent.getPositionEffect()).isEqualTo("CLOSE");
                });
        assertThat(count(
                        "SELECT COUNT(*) FROM fills WHERE order_id IN "
                                + "(SELECT id FROM orders WHERE trade_task_id = ?)",
                        taskId(cf)))
                .isEqualTo(3);
        assertThat(count(
                        "SELECT COUNT(*) FROM positions WHERE trade_task_id = ? AND quantity > 0",
                        taskId(cf)))
                .isZero();

        List<ProtectionAction> actions = actions(cf);
        assertThat(actions).hasSize(1); // 同一周期幂等键，无第二条动作行
        ProtectionAction action = actions.get(0);
        assertThat(action.getIdempotencyKey()).isEqualTo("auto-fallback-1");
        assertThat(action.getStatus()).isEqualTo("APPLIED");
        assertThat(action.getAppliedAt()).isNotNull();
        JsonNode result = jsonMapper.readTree(action.getResult());
        assertThat(result.get("applied").asBoolean()).isTrue();
        assertThat(result.get("code").asString()).isEqualTo("CLOSE_SUBMITTED");
        assertThat(result.get("orderPublicId").asString())
                .isEqualTo(fullClose.getPublicId().toString());

        List<ProtectionEvent> retryEvents = eventsOfType(cf, "fallback_retry_scheduled");
        assertThat(retryEvents).hasSize(1);
        JsonNode retryDetail = jsonMapper.readTree(retryEvents.get(0).getDetail());
        assertThat(retryDetail.get("code").asString()).isEqualTo("PARTIAL_CLOSE_IN_FLIGHT");
        assertThat(retryDetail.get("retryable").asBoolean()).isTrue();
        assertThat(eventCount(cf, "fallback_dispatch_outcome")).isEqualTo(1);
        assertThat(eventCount(cf, "fallback_submitted")).isEqualTo(1);
        assertThat(eventCount(cf, "fallback_filled")).isEqualTo(1);
        assertThat(eventCount(cf, "closed")).isEqualTo(1);
        assertThat(eventCount(cf, "fallback_failed")).isZero();
        assertRejectedStopLossLegs(cf, 4);
        assertNoPendingTriggerOrders();
    }

    // ------------------------------------------------------------------
    // 场景 4：PENDING 期间持仓归零 → NO_POSITION

    @Test
    @org.junit.jupiter.api.Order(4)
    void scenario4_noPosition_rejectsActionAndClosesWithoutFallbackFilled() throws Exception {
        CrossFixture cf = prepareFixture();
        runPytest(
                cf,
                "no_position",
                PYTHON_TEST_NODE + "test_r29_cross_language_no_position",
                null,
                List.of(
                        protectionActionsUrl(),
                        "\"code\":\"NO_POSITION\"",
                        "internal/v1/execution/protections/actions -> ERROR"),
                Map.of());

        PositionProtection p = reloadProtection(cf);
        assertThat(p.getStatus()).isEqualTo("CLOSED");
        assertThat(p.getClosedAt()).isNotNull();
        assertThat(p.getFallbackOrderId()).isNull();

        List<Order> closes = nonProtectionCloseOrders(cf);
        assertThat(closes).hasSize(1); // 真实 REST 全平单，无兜底新单
        assertThat(closes.get(0).getStatus()).isEqualTo("FILLED");
        assertThat(closes.get(0).getQuantity()).isEqualByComparingTo("0.01");
        assertThat(count("SELECT COUNT(*) FROM orders WHERE trade_task_id = ?", taskId(cf)))
                .isEqualTo(2);
        List<OrderSubmitIntent> intents =
                intentRepository.findByTradeTaskIdOrderByIdDesc(taskId(cf));
        assertThat(intents).hasSize(2);
        assertThat(intents).allMatch(intent -> "FILLED".equals(intent.getState()));
        assertThat(count(
                        "SELECT COUNT(*) FROM fills WHERE order_id IN "
                                + "(SELECT id FROM orders WHERE trade_task_id = ?)",
                        taskId(cf)))
                .isEqualTo(2);
        assertThat(count(
                        "SELECT COUNT(*) FROM positions WHERE trade_task_id = ? AND quantity > 0",
                        taskId(cf)))
                .isZero();

        List<ProtectionAction> actions = actions(cf);
        assertThat(actions).hasSize(1);
        ProtectionAction action = actions.get(0);
        assertThat(action.getIdempotencyKey()).isEqualTo("auto-fallback-1");
        assertThat(action.getStatus()).isEqualTo("REJECTED");
        assertThat(action.getErrorCode()).isEqualTo("NO_POSITION");
        assertThat(action.getAppliedAt()).isNull();
        JsonNode result = jsonMapper.readTree(action.getResult());
        assertThat(result.get("applied").asBoolean()).isFalse();
        assertThat(result.get("code").asString()).isEqualTo("NO_POSITION");
        assertThat(result.get("orderPublicId").isNull()).isTrue();

        assertThat(eventCount(cf, "fallback_no_position")).isEqualTo(1); // Java 写
        List<ProtectionEvent> outcomes = eventsOfType(cf, "fallback_dispatch_outcome");
        assertThat(outcomes).hasSize(1);
        JsonNode outcomeDetail = jsonMapper.readTree(outcomes.get(0).getDetail());
        assertThat(outcomeDetail.get("applied").asBoolean()).isFalse();
        assertThat(outcomeDetail.get("code").asString()).isEqualTo("NO_POSITION");
        assertThat(outcomeDetail.get("localPosition").asString()).isEqualTo("0");
        assertThat(eventCount(cf, "fallback_filled")).isZero();
        assertThat(eventCount(cf, "fallback_submitted")).isZero();
        assertThat(eventCount(cf, "fallback_failed")).isZero();
        assertThat(eventCount(cf, "closed")).isEqualTo(1);
        assertThat(eventCount(cf, "fallback_retry_scheduled")).isEqualTo(1);
        assertRejectedStopLossLegs(cf, 4);
        assertNoPendingTriggerOrders();
    }

    // ------------------------------------------------------------------
    // 场景 5：明确失败 MARK_PRICE_UNAVAILABLE（JUnit 清 K 线分隔两阶段）

    @Test
    @org.junit.jupiter.api.Order(5)
    void scenario5_definitiveFailure_markPriceUnavailableNoRetry() throws Exception {
        CrossFixture cf = prepareFixture();
        runPytest(
                cf,
                "definitive_failure",
                PYTHON_TEST_NODE + "test_r29_cross_language_definitive_failure",
                "prepare",
                List.of(
                        "http://127.0.0.1:" + port + "/internal/v1/execution/admission",
                        "\"allowed\":true"),
                Map.of());

        PositionProtection before = reloadProtection(cf);
        assertThat(before.getStatus()).isEqualTo("RETRY_WAIT");
        assertThat(before.getRetryCount()).isEqualTo(3);
        assertRejectedStopLossLegs(cf, 3);

        // 清除参考 K 线：真实 Java 兜底预检取不到现价 → MARK_PRICE_UNAVAILABLE。
        fixtures.clearCandles(BTC);

        runPytest(
                cf,
                "definitive_failure",
                PYTHON_TEST_NODE + "test_r29_cross_language_definitive_failure",
                "dispatch",
                List.of(
                        protectionActionsUrl(),
                        "\"code\":\"MARK_PRICE_UNAVAILABLE\""),
                Map.of());

        PositionProtection p = reloadProtection(cf);
        assertThat(p.getStatus()).isEqualTo("MANUAL_REVIEW");
        assertThat(p.getLastError()).isEqualTo("FALLBACK_REJECTED");
        assertThat(p.getLastDetail()).contains("MARK_PRICE_UNAVAILABLE");
        assertThat(p.getFallbackOrderId()).isNull();
        assertThat(p.getClosedAt()).isNull();

        List<ProtectionAction> actions = actions(cf);
        assertThat(actions).hasSize(1);
        ProtectionAction action = actions.get(0);
        assertThat(action.getIdempotencyKey()).isEqualTo("auto-fallback-1");
        assertThat(action.getStatus()).isEqualTo("FAILED");
        assertThat(action.getErrorCode()).isEqualTo("MARK_PRICE_UNAVAILABLE");
        assertThat(action.getAppliedAt()).isNull();
        JsonNode result = jsonMapper.readTree(action.getResult());
        assertThat(result.get("applied").asBoolean()).isFalse();
        assertThat(result.get("code").asString()).isEqualTo("MARK_PRICE_UNAVAILABLE");

        assertThat(eventCount(cf, "fallback_failed")).isEqualTo(1); // Java 写
        List<ProtectionEvent> outcomes = eventsOfType(cf, "fallback_dispatch_outcome");
        assertThat(outcomes).hasSize(1);
        JsonNode outcomeDetail = jsonMapper.readTree(outcomes.get(0).getDetail());
        assertThat(outcomeDetail.get("applied").asBoolean()).isFalse();
        assertThat(outcomeDetail.get("code").asString()).isEqualTo("MARK_PRICE_UNAVAILABLE");
        assertThat(eventCount(cf, "fallback_retry_scheduled")).isZero();
        assertThat(eventCount(cf, "fallback_filled")).isZero();
        assertThat(eventCount(cf, "fallback_submitted")).isZero();
        assertThat(eventCount(cf, "closed")).isZero();

        assertThat(count("SELECT COUNT(*) FROM orders WHERE trade_task_id = ?", taskId(cf)))
                .isEqualTo(1); // 仅入场单，无平仓单
        List<OrderSubmitIntent> intents =
                intentRepository.findByTradeTaskIdOrderByIdDesc(taskId(cf));
        assertThat(intents).hasSize(1);
        assertThat(intents.get(0).getState()).isEqualTo("FILLED");
        assertThat(count(
                        "SELECT COUNT(*) FROM positions WHERE trade_task_id = ? AND quantity > 0",
                        taskId(cf)))
                .isEqualTo(1);
        assertThat(positionQuantity(cf)).isEqualByComparingTo("0.01");
        assertRejectedStopLossLegs(cf, 4);
        assertNoPendingTriggerOrders();
    }

    // ------------------------------------------------------------------
    // 场景 6：内部接口不可达

    @Test
    @org.junit.jupiter.api.Order(6)
    void scenario6_unreachable_keepsActionPendingAndFallbackClose() throws Exception {
        CrossFixture cf = prepareFixture();
        runPytest(
                cf,
                "unreachable",
                PYTHON_TEST_NODE + "test_r29_cross_language_unreachable",
                null,
                List.of(
                        "http://127.0.0.1:" + port + "/internal/v1/execution/admission",
                        "\"allowed\":true",
                        "internal/v1/execution/protections/actions -> ERROR"),
                Map.of());

        PositionProtection p = reloadProtection(cf);
        assertThat(p.getStatus()).isEqualTo("FALLBACK_CLOSE");
        assertThat(p.getFallbackOrderId()).isNull();
        assertThat(p.getClosedAt()).isNull();

        List<ProtectionAction> actions = actions(cf);
        assertThat(actions).hasSize(1);
        ProtectionAction action = actions.get(0);
        assertThat(action.getIdempotencyKey()).isEqualTo("auto-fallback-1");
        assertThat(action.getStatus()).isEqualTo("PENDING");
        assertThat(action.getAppliedAt()).isNull();
        JsonNode result = jsonMapper.readTree(action.getResult());
        assertThat(result.get("attempts").asInt()).isEqualTo(1);
        assertThat(result.get("lastError").asString()).contains("ConnectError");
        assertThat(result.get("lastRetryable").asBoolean()).isFalse();
        assertThat(result.get("lastCode").isNull()).isTrue();
        assertThat(result.get("nextRetryAt").asString()).isNotBlank();

        List<ProtectionEvent> retryEvents = eventsOfType(cf, "fallback_retry_scheduled");
        assertThat(retryEvents).hasSize(1);
        JsonNode retryDetail = jsonMapper.readTree(retryEvents.get(0).getDetail());
        assertThat(retryDetail.get("unavailable").asBoolean()).isTrue();
        assertThat(retryDetail.get("retryable").asBoolean()).isFalse();
        assertThat(retryDetail.get("reason").asString()).contains("ConnectError");
        assertThat(eventCount(cf, "fallback_dispatch_outcome")).isZero();
        assertThat(eventCount(cf, "fallback_submitted")).isZero();
        assertThat(eventCount(cf, "fallback_filled")).isZero();
        assertThat(eventCount(cf, "fallback_failed")).isZero();
        assertThat(eventCount(cf, "closed")).isZero();

        assertThat(count("SELECT COUNT(*) FROM orders WHERE trade_task_id = ?", taskId(cf)))
                .isEqualTo(1); // 未建全平单
        List<OrderSubmitIntent> intents =
                intentRepository.findByTradeTaskIdOrderByIdDesc(taskId(cf));
        assertThat(intents).hasSize(1);
        assertThat(intents.get(0).getState()).isEqualTo("FILLED");
        assertThat(count(
                        "SELECT COUNT(*) FROM positions WHERE trade_task_id = ? AND quantity > 0",
                        taskId(cf)))
                .isEqualTo(1);
        assertThat(positionQuantity(cf)).isEqualByComparingTo("0.01");
        assertRejectedStopLossLegs(cf, 4);
        assertNoPendingTriggerOrders();
    }

    // ------------------------------------------------------------------
    // 场景 7：内部令牌错误（401 永久失败）

    @Test
    @org.junit.jupiter.api.Order(7)
    void scenario7_wrongToken_realSpring401_permanentFailureNoRetry() throws Exception {
        CrossFixture cf = prepareFixture();
        runPytest(
                cf,
                "wrong_token",
                PYTHON_TEST_NODE + "test_r29_cross_language_wrong_token",
                null,
                List.of(
                        protectionActionsUrl(),
                        "-> 401",
                        "UNAUTHORIZED"),
                Map.of());

        PositionProtection p = reloadProtection(cf);
        assertThat(p.getStatus()).isEqualTo("MANUAL_REVIEW");
        assertThat(p.getLastError()).isEqualTo("FALLBACK_REJECTED");
        assertThat(p.getFallbackOrderId()).isNull();
        assertThat(p.getClosedAt()).isNull();

        List<ProtectionAction> actions = actions(cf);
        assertThat(actions).hasSize(1);
        ProtectionAction action = actions.get(0);
        assertThat(action.getIdempotencyKey()).isEqualTo("auto-fallback-1");
        assertThat(action.getStatus()).isEqualTo("FAILED");
        assertThat(action.getAppliedAt()).isNull();
        assertThat(action.getErrorCode()).isIn("UNAUTHORIZED", "HTTP_401");
        JsonNode result = jsonMapper.readTree(action.getResult());
        assertThat(result.get("applied").asBoolean()).isFalse();
        assertThat(result.get("code").asString()).isIn("UNAUTHORIZED", "HTTP_401");

        List<ProtectionEvent> failed = eventsOfType(cf, "fallback_dispatch_failed");
        assertThat(failed).hasSize(1);
        JsonNode failedDetail = jsonMapper.readTree(failed.get(0).getDetail());
        assertThat(failedDetail.get("httpStatus").asInt()).isEqualTo(401);
        assertThat(failedDetail.get("code").asString()).isIn("UNAUTHORIZED", "HTTP_401");
        assertThat(eventCount(cf, "naked_alert")).isGreaterThanOrEqualTo(1);
        assertThat(eventCount(cf, "fallback_retry_scheduled")).isZero();
        assertThat(eventCount(cf, "fallback_submitted")).isZero();
        assertThat(eventCount(cf, "fallback_filled")).isZero();
        // Java 在鉴权阶段即拒绝，未进入保护动作业务处理
        assertThat(eventCount(cf, "fallback_failed")).isZero();
        assertThat(eventCount(cf, "closed")).isZero();

        assertThat(count("SELECT COUNT(*) FROM orders WHERE trade_task_id = ?", taskId(cf)))
                .isEqualTo(1); // 未建全平单
        List<OrderSubmitIntent> intents =
                intentRepository.findByTradeTaskIdOrderByIdDesc(taskId(cf));
        assertThat(intents).hasSize(1);
        assertThat(intents.get(0).getState()).isEqualTo("FILLED");
        assertThat(count(
                        "SELECT COUNT(*) FROM positions WHERE trade_task_id = ? AND quantity > 0",
                        taskId(cf)))
                .isEqualTo(1);
        assertThat(positionQuantity(cf)).isEqualByComparingTo("0.01");
        assertRejectedStopLossLegs(cf, 4);
        assertNoPendingTriggerOrders();
    }

    // ------------------------------------------------------------------
    // 场景 8（R30 F-85）：真实套接字读超时 / 断开 / 5xx 均按可重试保留 PENDING

    @Test
    @org.junit.jupiter.api.Order(8)
    void scenario8_transportFaults_retryablePending_noDuplicateOrders() throws Exception {
        CrossFixture cf = prepareFixture();
        runPytest(
                cf,
                "r30_transport_faults",
                PYTHON_TEST_NODE + "test_r30_cross_language_transport_faults",
                null,
                List.of(
                        "internal/v1/execution/protections/actions -> ERROR ReadTimeout",
                        "internal/v1/execution/protections/actions -> ERROR RemoteProtocolError",
                        "internal/v1/execution/protections/actions -> 500"),
                Map.of());

        PositionProtection p = reloadProtection(cf);
        assertThat(p.getStatus()).isEqualTo("FALLBACK_CLOSE");
        assertThat(p.getFallbackOrderId()).isNull();
        assertThat(p.getClosedAt()).isNull();

        List<ProtectionAction> actions = actions(cf);
        assertThat(actions).hasSize(1);
        ProtectionAction action = actions.get(0);
        assertThat(action.getAction()).isEqualTo("FALLBACK_CLOSE");
        assertThat(action.getActor()).isEqualTo("SYSTEM");
        assertThat(action.getIdempotencyKey()).isEqualTo("auto-fallback-1");
        assertThat(action.getStatus()).isEqualTo("PENDING");
        assertThat(action.getAppliedAt()).isNull();
        JsonNode result = readJson(action.getResult());
        assertThat(result.get("attempts").asInt()).isEqualTo(3);
        assertThat(result.get("lastError").asString()).contains("HTTP 500");
        assertThat(result.get("nextRetryAt").asString()).isNotBlank();

        List<ProtectionEvent> retryEvents = eventsOfType(cf, "fallback_retry_scheduled");
        assertThat(retryEvents).hasSize(3);
        assertThat(retryEvents.stream()
                        .map(event -> readJson(event.getDetail()).get("attempts").asInt())
                        .toList())
                .containsExactly(1, 2, 3);
        assertThat(retryEvents).allSatisfy(event -> {
            JsonNode d = readJson(event.getDetail());
            assertThat(d.get("unavailable").asBoolean()).isTrue();
            assertThat(d.get("idempotencyKey").asString()).isEqualTo("auto-fallback-1");
            assertThat(d.get("reason").asString()).isNotBlank();
        });
        assertThat(retryEvents.get(0).getDetail()).contains("ReadTimeout");
        assertThat(retryEvents.get(1).getDetail()).contains("RemoteProtocolError");
        assertThat(retryEvents.get(2).getDetail()).contains("HTTP 500");
        assertThat(eventCount(cf, "fallback_dispatch_outcome")).isZero();
        assertThat(eventCount(cf, "fallback_submitted")).isZero();
        assertThat(eventCount(cf, "fallback_filled")).isZero();
        assertThat(eventCount(cf, "fallback_failed")).isZero();
        assertThat(eventCount(cf, "closed")).isZero();

        assertThat(count("SELECT COUNT(*) FROM orders WHERE trade_task_id = ?", taskId(cf)))
                .isEqualTo(1); // 仅入场单，故障不建兜底单、不重复下单
        List<OrderSubmitIntent> intents =
                intentRepository.findByTradeTaskIdOrderByIdDesc(taskId(cf));
        assertThat(intents).hasSize(1);
        assertThat(intents.get(0).getState()).isEqualTo("FILLED");
        assertThat(count(
                        "SELECT COUNT(*) FROM fills WHERE order_id IN "
                                + "(SELECT id FROM orders WHERE trade_task_id = ?)",
                        taskId(cf)))
                .isEqualTo(1);
        assertThat(positionQuantity(cf)).isEqualByComparingTo("0.01");
        assertRejectedStopLossLegs(cf, 4);
        assertNoPendingTriggerOrders();
    }

    // ------------------------------------------------------------------
    // 场景 9（R30 F-86）：真实 Java 返回 NO_POSITION 且扫描开始本地仓为正

    @Test
    @org.junit.jupiter.api.Order(9)
    void scenario9_noPositionWithLocalPositive_javaRejectsAndNoFallbackFilled()
            throws Exception {
        CrossFixture cf = prepareFixture();
        runPytest(
                cf,
                "r30_no_position_local_positive",
                PYTHON_TEST_NODE + "test_r30_cross_language_no_position_local_positive",
                null,
                List.of(
                        protectionActionsUrl(),
                        "\"code\":\"NO_POSITION\""),
                Map.of());

        PositionProtection p = reloadProtection(cf);
        assertThat(p.getStatus()).isEqualTo("CLOSED");
        assertThat(p.getClosedAt()).isNotNull();
        assertThat(p.getFallbackOrderId()).isNull();
        assertThat(p.getFallbackRequestedAt()).isNotNull();

        List<ProtectionAction> actions = actions(cf);
        assertThat(actions).hasSize(1);
        ProtectionAction action = actions.get(0);
        assertThat(action.getAction()).isEqualTo("FALLBACK_CLOSE");
        assertThat(action.getActor()).isEqualTo("SYSTEM");
        assertThat(action.getIdempotencyKey()).isEqualTo("auto-fallback-1");
        assertThat(action.getStatus()).isEqualTo("REJECTED");
        assertThat(action.getErrorCode()).isEqualTo("NO_POSITION");
        assertThat(action.getAppliedAt()).isNull();
        JsonNode result = readJson(action.getResult());
        assertThat(result.get("applied").asBoolean()).isFalse();
        assertThat(result.get("code").asString()).isEqualTo("NO_POSITION");

        List<ProtectionEvent> noPosition = eventsOfType(cf, "fallback_no_position");
        assertThat(noPosition).hasSize(1);
        List<ProtectionEvent> outcome = eventsOfType(cf, "fallback_dispatch_outcome");
        assertThat(outcome).hasSize(1);
        JsonNode outcomeDetail = readJson(outcome.get(0).getDetail());
        assertThat(outcomeDetail.get("applied").asBoolean()).isFalse();
        assertThat(outcomeDetail.get("code").asString()).isEqualTo("NO_POSITION");
        assertThat(outcomeDetail.get("localPosition").asString()).isEqualTo("0");
        assertThat(eventCount(cf, "fallback_filled")).isZero();
        assertThat(eventCount(cf, "fallback_submitted")).isZero();
        assertThat(eventCount(cf, "fallback_failed")).isZero();
        assertThat(eventCount(cf, "fallback_retry_scheduled")).isZero();
        assertThat(eventCount(cf, "closed")).isEqualTo(1);

        assertThat(count("SELECT COUNT(*) FROM orders WHERE trade_task_id = ?", taskId(cf)))
                .isEqualTo(2); // 入场单 + 真实 REST 全平单，无兜底新单
        List<Order> closes = nonProtectionCloseOrders(cf);
        assertThat(closes).hasSize(1);
        Order close = closes.get(0);
        assertThat(close.getStatus()).isEqualTo("FILLED");
        assertThat(close.getQuantity()).isEqualByComparingTo("0.01");
        assertThat(close.getPositionEffect()).isEqualTo("CLOSE");
        List<OrderSubmitIntent> intents =
                intentRepository.findByTradeTaskIdOrderByIdDesc(taskId(cf));
        assertThat(intents).hasSize(2);
        assertThat(intents).allSatisfy(intent -> assertThat(intent.getState()).isEqualTo("FILLED"));
        assertThat(count(
                        "SELECT COUNT(*) FROM fills WHERE order_id IN "
                                + "(SELECT id FROM orders WHERE trade_task_id = ?)",
                        taskId(cf)))
                .isEqualTo(2);
        assertThat(positionQuantity(cf)).isEqualByComparingTo("0");
        assertRejectedStopLossLegs(cf, 4);
        assertNoPendingTriggerOrders();
    }

    // ------------------------------------------------------------------
    // 场景 10（R30-7）：真实 REST REARM 后新代次 clOrdId 实际挂单

    @Test
    @org.junit.jupiter.api.Order(10)
    void scenario10_restRearm_createsNewGenerationOrdersWithNewClOrdIds()
            throws Exception {
        CrossFixture cf = prepareFixture();
        runPytest(
                cf,
                "r30_rearm_new_generation",
                PYTHON_TEST_NODE + "test_r30_cross_language_rearm_new_generation",
                null,
                List.of(
                        "/actions",
                        "ALERT_ONLY_ACCEPTED",
                        "\"outcome\":\"REARMED\"",
                        "\"statusAfter\":\"ATTACHING\""),
                Map.of());

        PositionProtection p = reloadProtection(cf);
        assertThat(p.getStatus()).isEqualTo("ATTACHED");
        assertThat(p.getRetryCount()).isEqualTo(0);
        assertThat(p.getCancelRequestedAt()).isNull();
        assertThat(p.getFallbackOrderId()).isNull();
        assertThat(p.getFallbackRequestedAt()).isNull();
        assertThat(p.getLastError()).isNull();
        assertThat(p.getFallbackMode()).isEqualTo("ALERT_ONLY");

        List<ProtectionAction> actions = actions(cf);
        assertThat(actions).hasSize(2);
        ProtectionAction accept = actions.get(0);
        assertThat(accept.getAction()).isEqualTo("ACCEPT_ALERT_ONLY");
        assertThat(accept.getActor()).startsWith("user:");
        assertThat(accept.getStatus()).isEqualTo("APPLIED");
        assertThat(accept.getStatusBefore()).isEqualTo("ATTACHED");
        assertThat(accept.getStatusAfter()).isEqualTo("ATTACHED");
        ProtectionAction rearm = actions.get(1);
        assertThat(rearm.getAction()).isEqualTo("REARM");
        assertThat(rearm.getActor()).startsWith("user:");
        assertThat(rearm.getStatus()).isEqualTo("APPLIED");
        assertThat(rearm.getStatusBefore()).isEqualTo("ALERT_ONLY");
        assertThat(rearm.getStatusAfter()).isEqualTo("ATTACHING");
        assertThat(rearm.getAppliedAt()).isNotNull();

        List<ProtectionLeg> legs = legs(cf);
        assertThat(legs).hasSize(6);
        List<ProtectionLeg> oldLegs = legs.subList(0, 4);
        List<ProtectionLeg> newLegs = legs.subList(4, 6);
        assertThat(oldLegs).allSatisfy(leg -> {
            assertThat(leg.getStatus()).isEqualTo("CANCELLED");
            assertThat(leg.getErrorCode()).isEqualTo("CANCELLED_EXTERNALLY");
            assertThat(leg.getAttemptNo()).isIn(1, 2);
        });
        assertThat(newLegs).allSatisfy(leg -> {
            assertThat(leg.getStatus()).isEqualTo("OPEN");
            assertThat(leg.getAttemptNo()).isEqualTo(3);
            assertThat(leg.getVenueOrderId()).isNotBlank();
        });
        assertThat(newLegs.stream().map(ProtectionLeg::getLegType).toList())
                .containsExactlyInAnyOrder("STOP_LOSS", "TAKE_PROFIT");
        assertThat(legs.stream()
                        .filter(leg -> "STOP_LOSS".equals(leg.getLegType()))
                        .map(ProtectionLeg::getAttemptNo)
                        .toList())
                .containsExactly(1, 2, 3);
        assertThat(legs.stream()
                        .filter(leg -> "TAKE_PROFIT".equals(leg.getLegType()))
                        .map(ProtectionLeg::getAttemptNo)
                        .toList())
                .containsExactly(1, 2, 3);
        Set<String> oldIds = new HashSet<>();
        oldLegs.forEach(leg -> oldIds.add(leg.getClientOrderId()));
        Set<String> newIds = new HashSet<>();
        newLegs.forEach(leg -> newIds.add(leg.getClientOrderId()));
        assertThat(oldIds).hasSize(4);
        assertThat(newIds).hasSize(2);
        assertThat(newIds).doesNotContainAnyElementsOf(oldIds);

        // 本地 orders：入场单 + 6 条保护腿本地 orders 行（PROTECTION/LIVE/CLOSE）
        assertThat(count("SELECT COUNT(*) FROM orders WHERE trade_task_id = ?", taskId(cf)))
                .isEqualTo(7);
        assertThat(count(
                        "SELECT COUNT(*) FROM orders WHERE trade_task_id = ? "
                                + "AND order_source = 'PROTECTION'",
                        taskId(cf)))
                .isEqualTo(6);
        assertThat(count(
                        "SELECT COUNT(*) FROM orders WHERE trade_task_id = ? "
                                + "AND order_source = 'PROTECTION' AND status = 'CANCELLED'",
                        taskId(cf)))
                .isEqualTo(4);
        assertThat(count(
                        "SELECT COUNT(*) FROM orders WHERE trade_task_id = ? "
                                + "AND order_source = 'PROTECTION' AND status = 'SUBMITTED'",
                        taskId(cf)))
                .isEqualTo(2);
        assertThat(nonProtectionCloseOrders(cf)).isEmpty();
        for (ProtectionLeg leg : newLegs) {
            assertThat(leg.getOrderId()).isNotNull();
            Map<String, Object> row = jdbcTemplate.queryForMap(
                    "SELECT status, order_source, position_effect, client_order_id, "
                            + "venue_order_id FROM orders WHERE id = ?",
                    leg.getOrderId());
            assertThat(row.get("status")).isEqualTo("SUBMITTED");
            assertThat(row.get("order_source")).isEqualTo("PROTECTION");
            assertThat(row.get("position_effect")).isEqualTo("CLOSE");
            assertThat(row.get("client_order_id")).isEqualTo(leg.getClientOrderId());
            assertThat(row.get("venue_order_id")).isEqualTo(leg.getVenueOrderId());
        }
        List<OrderSubmitIntent> intents =
                intentRepository.findByTradeTaskIdOrderByIdDesc(taskId(cf));
        assertThat(intents).hasSize(1);
        assertThat(intents.get(0).getState()).isEqualTo("FILLED");
        assertThat(positionQuantity(cf)).isEqualByComparingTo("0.01");
        assertThat(count(
                        "SELECT COUNT(*) FROM fills WHERE order_id IN "
                                + "(SELECT id FROM orders WHERE trade_task_id = ?)",
                        taskId(cf)))
                .isEqualTo(1);

        // 独立核对替身交易所：新代次双腿正在挂单，旧腿全部进入历史且终态
        JsonNode state = fakeState();
        JsonNode pending = state.get("triggerOrders");
        assertThat(pending.size()).isEqualTo(2);
        Set<String> pendingIds = new HashSet<>();
        for (JsonNode row : pending) {
            pendingIds.add(row.get("clOrdId").asString());
        }
        assertThat(pendingIds).containsExactlyInAnyOrderElementsOf(newIds);

        Set<String> allIds = new HashSet<>(oldIds);
        allIds.addAll(newIds);
        Set<String> historyIds = new HashSet<>();
        for (JsonNode row : state.get("triggerHistory")) {
            JsonNode cl = row.get("clOrdId");
            if (cl != null && !cl.isNull() && allIds.contains(cl.asString())) {
                historyIds.add(cl.asString());
            }
        }
        assertThat(historyIds).containsExactlyInAnyOrderElementsOf(oldIds);

        Map<String, Integer> placeCounts = new HashMap<>();
        for (JsonNode request : state.get("requestsSeen")) {
            if (!"POST".equals(request.get("method").asString())) {
                continue;
            }
            if (!"/deepcoin/trade/trigger-order".equals(request.get("path").asString())) {
                continue;
            }
            JsonNode body = request.get("body");
            JsonNode cl = body == null ? null : body.get("clOrdId");
            if (cl == null || cl.isNull()) {
                continue;
            }
            String clText = cl.asString();
            if (allIds.contains(clText)) {
                placeCounts.merge(clText, 1, Integer::sum);
            }
        }
        assertThat(placeCounts.keySet()).containsExactlyInAnyOrderElementsOf(allIds);
        assertThat(placeCounts.values()).allMatch(value -> value == 1);
    }

    // ------------------------------------------------------------------
    // 场景 11（R31 F-86）：真实 Java 返回 NO_POSITION 且 Python 响应处理时本地仓 > 0

    @Test
    @org.junit.jupiter.api.Order(11)
    void scenario11_noPositionLocalPositive_marksManualReviewViewMismatch()
            throws Exception {
        CrossFixture cf = prepareFixture();
        runPytest(
                cf,
                "r31_no_position_local_positive_view_mismatch",
                PYTHON_TEST_NODE
                        + "test_r31_cross_language_no_position_local_positive_marks_view_mismatch",
                null,
                List.of(
                        protectionActionsUrl(),
                        protectionActionsUrl() + " -> 200",
                        "\"code\":\"NO_POSITION\""),
                Map.of());

        PositionProtection p = reloadProtection(cf);
        assertThat(p.getStatus()).isEqualTo("MANUAL_REVIEW");
        assertThat(p.getLastError()).isEqualTo("POSITION_VIEW_MISMATCH");
        assertThat(p.getLastDetail()).contains("code=NO_POSITION");
        assertThat(p.getLastDetail()).contains("localPosition=");
        assertThat(p.getClosedAt()).isNull();
        assertThat(p.getFallbackOrderId()).isNull();
        assertThat(p.getFallbackRequestedAt()).isNotNull();

        List<ProtectionAction> actions = actions(cf);
        assertThat(actions).hasSize(1);
        ProtectionAction action = actions.get(0);
        assertThat(action.getAction()).isEqualTo("FALLBACK_CLOSE");
        assertThat(action.getActor()).isEqualTo("SYSTEM");
        assertThat(action.getIdempotencyKey()).isEqualTo("auto-fallback-1");
        assertThat(action.getStatus()).isEqualTo("REJECTED");
        assertThat(action.getStatus()).isNotEqualTo("APPLIED");
        assertThat(action.getErrorCode()).isEqualTo("NO_POSITION");
        assertThat(action.getAppliedAt()).isNull();
        JsonNode result = readJson(action.getResult());
        assertThat(result.get("applied").asBoolean()).isFalse();
        assertThat(result.get("code").asString()).isEqualTo("NO_POSITION");
        assertThat(result.get("orderPublicId").isNull()).isTrue();

        List<ProtectionEvent> noPosition = eventsOfType(cf, "fallback_no_position");
        assertThat(noPosition).hasSize(1); // Java 写，真实端点判定 NO_POSITION
        List<ProtectionEvent> outcome = eventsOfType(cf, "fallback_dispatch_outcome");
        assertThat(outcome).hasSize(1);
        JsonNode outcomeDetail = readJson(outcome.get(0).getDetail());
        assertThat(outcomeDetail.get("applied").asBoolean()).isFalse();
        assertThat(outcomeDetail.get("code").asString()).isEqualTo("NO_POSITION");
        BigDecimal localPosition =
                new BigDecimal(outcomeDetail.get("localPosition").asString());
        assertThat(localPosition.signum()).isGreaterThan(0);
        assertThat(localPosition).isEqualByComparingTo("0.01");
        assertThat(eventCount(cf, "fallback_filled")).isZero();
        assertThat(eventCount(cf, "fallback_submitted")).isZero();
        assertThat(eventCount(cf, "fallback_failed")).isZero();
        assertThat(eventCount(cf, "closed")).isZero();
        assertThat(eventCount(cf, "fallback_requested")).isEqualTo(1);
        assertThat(eventCount(cf, "fallback_retry_scheduled")).isEqualTo(1);

        // 无兜底新单/平仓单：仅入场单与已成交入场意图；本地正仓在响应处理后仍为正
        assertThat(count("SELECT COUNT(*) FROM orders WHERE trade_task_id = ?", taskId(cf)))
                .isEqualTo(1);
        assertThat(nonProtectionCloseOrders(cf)).isEmpty();
        List<OrderSubmitIntent> intents =
                intentRepository.findByTradeTaskIdOrderByIdDesc(taskId(cf));
        assertThat(intents).hasSize(1);
        assertThat(intents.get(0).getState()).isEqualTo("FILLED");
        assertThat(count(
                        "SELECT COUNT(*) FROM fills WHERE order_id IN "
                                + "(SELECT id FROM orders WHERE trade_task_id = ?)",
                        taskId(cf)))
                .isEqualTo(1);
        assertThat(count(
                        "SELECT COUNT(*) FROM positions WHERE trade_task_id = ? AND quantity > 0",
                        taskId(cf)))
                .isEqualTo(1);
        assertThat(positionQuantity(cf)).isEqualByComparingTo("0.01");
        assertRejectedStopLossLegs(cf, 4);
    }

    // ------------------------------------------------------------------
    // fixture & helpers

    private record CrossFixture(
            Fixture f, Order entryOrder, PositionProtection protection, OrderSubmitIntent intent) {
    }

    private CrossFixture prepareFixture() throws Exception {
        // 前一场景可能留下未平持仓；只清空替身持仓视图（不 reset ordId 序列，避免
        // order_submit_intents.venue_order_id 唯一索引冲突）。
        clearFakePositions();
        Fixture f = fixtures.newRealFixture(BTC, "100000", "60000", true, true);
        fixtures.prepareFreshCandle(BTC, "1h", new BigDecimal("100000"));
        PositionPlan plan = approveRealPlan(f, "LONG", "0.01", "90000", "120000");
        String token = tokenStore.issue(
                f.user().getId(), f.account().getId(), BTC, "LONG",
                new BigDecimal("0.01"), new BigDecimal("100000"));
        PlanViews.Plan executed =
                positionPlanService.execute(f.principal(), plan.getPublicId().toString(), token);
        assertThat(executed.status()).isEqualTo("EXECUTED");
        Order entry = orderRepository
                .findByPublicId(UUID.fromString(executed.orderPublicId()))
                .orElseThrow();
        OrderSubmitIntent intent = intentRepository.findByOrderId(entry.getId()).orElseThrow();
        PositionProtection protection =
                protectionRepository.findByEntryOrderId(entry.getId()).orElseThrow();
        assertThat(intent.getState()).isEqualTo("PENDING");
        assertThat(intent.getClientOrderId()).isNotBlank();
        assertThat(protection.getStatus()).isEqualTo("PENDING");
        assertThat(protection.getStopPrice()).isEqualByComparingTo("90000");
        assertThat(protection.getTakeProfitPrice()).isEqualByComparingTo("120000");
        assertThat(protection.getMaxRetries()).isEqualTo(3);
        assertThat(protection.getFallbackMode()).isEqualTo("FULL_CLOSE");
        return new CrossFixture(f, entry, protection, intent);
    }

    private PositionPlan approveRealPlan(
            Fixture f, String side, String qty, String stop, String target) {
        Map<String, Object> input = new LinkedHashMap<>();
        input.put("side", side);
        input.put("entry", "100000");
        input.put("leverage", 5);
        input.put("period", "INTRADAY");
        input.put("stop", stop);
        input.put("target", target);
        String inputJson = jsonMapper.writeValueAsString(input);
        String computed = "{\"qty\":\"" + qty + "\",\"notional\":\"1000\"}";
        PositionPlan plan = PositionPlan.draft(
                f.user().getId(), f.account().getId(), BTC, "PRICE", inputJson, computed,
                "{\"allowed\":true,\"checks\":[],\"suggestions\":[]}");
        plan.setStrategyId(f.strategy().getId());
        plan.setSubscriptionId(f.subscription().getId());
        plan.setTradeTaskId(f.task().getId());
        plan.setAllocationId(f.allocation().getId());
        plan.setOrigin(PositionPlan.Origin.SIGNAL.name());
        plan.setExecutionMode("LIVE");
        plan.moveTo(PositionPlan.Status.APPROVED);
        Instant now = Instant.now();
        plan.setApprovedBy(f.user().getId());
        plan.setApprovedAt(now);
        plan.setExpiresAt(now.plusSeconds(3600));
        return planRepository.saveAndFlush(plan);
    }

    private String protectionActionsUrl() {
        return "http://127.0.0.1:" + port + "/internal/v1/execution/protections/actions";
    }

    private String runPytest(
            CrossFixture cf,
            String scenario,
            String node,
            String phase,
            List<String> expectedFragments,
            Map<String, String> extraEnv) throws Exception {
        Path logDir = Paths.get("/tmp/r29/cross");
        Files.createDirectories(logDir);
        String suffix = phase == null ? "" : "-" + phase;
        Path outputFile = logDir.resolve("pytest-" + scenario + suffix + ".log");

        List<String> command = new ArrayList<>(List.of(
                PYTHON.toString(),
                "-m",
                "pytest",
                "-q",
                "-s",
                "-p",
                "no:cacheprovider",
                "-m",
                "integration",
                node));
        ProcessBuilder builder = new ProcessBuilder(command);
        builder.directory(REPO_ROOT.resolve("runtime/python").toFile());
        Map<String, String> env = builder.environment();
        env.put("PG_DSN", pgDsn());
        env.put("R29_SCENARIO", scenario);
        env.remove("R29_PHASE");
        if (phase != null) {
            env.put("R29_PHASE", phase);
        }
        env.put("R29_PROTECTION_ID", String.valueOf(cf.protection().getId()));
        env.put("R29_PROTECTION_PUBLIC_ID", cf.protection().getPublicId().toString());
        env.put("R29_TASK_ID", String.valueOf(taskId(cf)));
        env.put("R29_TASK_PUBLIC_ID", cf.f().task().getPublicId().toString());
        env.put("R29_ACCOUNT_ID", String.valueOf(cf.f().account().getId()));
        env.put("R29_ACCOUNT_PUBLIC_ID", cf.f().account().getPublicId().toString());
        env.put("R29_ENTRY_ORDER_ID", String.valueOf(cf.entryOrder().getId()));
        env.put("R29_JAVA_BASE_URL", "http://127.0.0.1:" + port);
        env.put("R29_USER_TOKEN", cf.f().token());
        env.put("TRADEPULSE_DEEPCOIN_BASE_URL", FAKE.baseUrl());
        env.put("TRADEPULSE_RISK_API_BASE_URL", "http://127.0.0.1:" + port);
        env.put("TRADEPULSE_INTERNAL_TOKEN", INTERNAL_TOKEN);
        env.put("TRADEPULSE_SECRETS_AES_KEY", AES_KEY);
        env.put("TRADEPULSE_RISK_API_TIMEOUT_SEC", "5");
        env.put("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true");
        env.put("TRADEPULSE_PROTECTION_SCAN_ARMED", "true");
        env.put("TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED", "true");
        env.put("TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC", "0,0,0");
        env.put("TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC", "120");
        env.remove("TRADEPULSE_ALLOW_MAINNET");
        env.putAll(extraEnv);
        builder.redirectErrorStream(true);
        builder.redirectOutput(outputFile.toFile());

        Process process = builder.start();
        boolean finished = process.waitFor(180, TimeUnit.SECONDS);
        String output = Files.readString(outputFile, StandardCharsets.UTF_8);
        if (!finished) {
            process.destroyForcibly();
            fail("pytest timed out (180s) scenario=" + scenario + ": \n" + output);
        }
        if (process.exitValue() != 0) {
            fail("pytest failed exit=" + process.exitValue()
                    + " scenario=" + scenario + ": \n" + output);
        }
        assertThat(output)
                .as("pytest must not skip any test:\n" + output)
                .doesNotContain("skipped");
        assertThat(output)
                .as("pytest must execute exactly one test:\n" + output)
                .contains("1 passed");
        assertThat(output)
                .as("pytest must not report no tests ran:\n" + output)
                .doesNotContain("no tests ran");
        System.out.println("[pytest " + scenario + suffix + "] log=" + outputFile + "\n" + output);
        for (String fragment : expectedFragments) {
            assertThat(output)
                    .as("pytest output must contain cross-language evidence fragment '%s'\n%s",
                            fragment, output)
                    .contains(fragment);
        }
        return output;
    }

    private PositionProtection reloadProtection(CrossFixture cf) {
        return protectionRepository.findById(cf.protection().getId()).orElseThrow();
    }

    private long taskId(CrossFixture cf) {
        return cf.f().task().getId();
    }

    private List<ProtectionAction> actions(CrossFixture cf) {
        return actionRepository
                .findByProtectionIdOrderByIdDesc(cf.protection().getId())
                .stream()
                .sorted(Comparator.comparing(ProtectionAction::getId))
                .toList();
    }

    private List<ProtectionEvent> events(CrossFixture cf) {
        return eventRepository.findByProtectionIdOrderByIdAsc(cf.protection().getId());
    }

    private List<ProtectionEvent> eventsOfType(CrossFixture cf, String type) {
        return events(cf).stream()
                .filter(event -> type.equals(event.getEventType()))
                .toList();
    }

    private long eventCount(CrossFixture cf, String type) {
        return eventsOfType(cf, type).size();
    }

    private List<ProtectionLeg> legs(CrossFixture cf) {
        return legRepository.findByProtectionIdOrderByIdAsc(cf.protection().getId());
    }

    private void assertRejectedStopLossLegs(CrossFixture cf, int expectedAttempts) {
        List<ProtectionLeg> legs = legs(cf);
        assertThat(legs).hasSize(expectedAttempts);
        assertThat(legs).allSatisfy(leg -> {
            assertThat(leg.getLegType()).isEqualTo("STOP_LOSS");
            assertThat(leg.getStatus()).isEqualTo("REJECTED");
            assertThat(leg.getVenueOrderId()).isNull();
        });
        List<Integer> attempts = legs.stream().map(ProtectionLeg::getAttemptNo).toList();
        assertThat(attempts)
                .containsExactlyElementsOf(
                        java.util.stream.IntStream.rangeClosed(1, expectedAttempts)
                                .boxed()
                                .toList());
    }

    private List<Order> nonProtectionCloseOrders(CrossFixture cf) {
        return orderRepository.findByTradeTaskId(taskId(cf)).stream()
                .filter(order -> "CLOSE".equalsIgnoreCase(order.getPositionEffect()))
                .filter(order -> !"PROTECTION".equalsIgnoreCase(order.getOrderSource()))
                .sorted(Comparator.comparing(Order::getId))
                .toList();
    }

    private long count(String sql, Object... args) {
        Long value = jdbcTemplate.queryForObject(sql, Long.class, args);
        return value == null ? 0L : value;
    }

    private BigDecimal positionQuantity(CrossFixture cf) {
        BigDecimal value = jdbcTemplate.queryForObject(
                "SELECT COALESCE(SUM(quantity), 0) FROM positions WHERE trade_task_id = ?",
                BigDecimal.class,
                taskId(cf));
        return value == null ? BigDecimal.ZERO : value;
    }

    private void clearFakePositions() throws Exception {
        HttpRequest request = HttpRequest.newBuilder(
                        URI.create(FAKE.baseUrl() + "/__control/positions"))
                .timeout(Duration.ofSeconds(10))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString("{\"positions\":[]}"))
                .build();
        HttpResponse<String> response =
                HTTP.send(request, HttpResponse.BodyHandlers.ofString());
        assertThat(response.statusCode()).isEqualTo(200);
    }

    private JsonNode fakeState() throws Exception {
        HttpRequest request = HttpRequest.newBuilder(
                        URI.create(FAKE.baseUrl() + "/__control/state"))
                .timeout(Duration.ofSeconds(10))
                .GET()
                .build();
        HttpResponse<String> response =
                HTTP.send(request, HttpResponse.BodyHandlers.ofString());
        assertThat(response.statusCode()).isEqualTo(200);
        return jsonMapper.readTree(response.body());
    }

    private JsonNode readJson(String raw) {
        try {
            return jsonMapper.readTree(raw);
        } catch (Exception ex) {
            throw new IllegalStateException("invalid json: " + raw, ex);
        }
    }

    private void assertNoPendingTriggerOrders() throws Exception {
        JsonNode state = fakeState();
        assertThat(state.get("triggerOrders").size()).isZero();
    }

    private String pgDsn() {
        return "postgresql://"
                + POSTGRES.getUsername()
                + ":"
                + POSTGRES.getPassword()
                + "@"
                + POSTGRES.getHost()
                + ":"
                + POSTGRES.getMappedPort(PostgreSQLContainer.POSTGRESQL_PORT)
                + "/"
                + POSTGRES.getDatabaseName();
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

    private static Path resolvePython(Path repoRoot) {
        String override = System.getenv("PAPER_ENGINE_PYTHON");
        Path python = override == null || override.isBlank()
                ? repoRoot.resolve("runtime/python/.venv/bin/python")
                : Paths.get(override.trim());
        if (!Files.isExecutable(python)) {
            throw new IllegalStateException(
                    python + " not found or not executable (set PAPER_ENGINE_PYTHON)");
        }
        return python;
    }

    private record FakeServerHandle(Process process, String baseUrl) {
    }

    /** 独立嵌套类：避免在外部类 <clinit> 期间由 lambda 触发再次初始化。 */
    private static final class OutputCollector implements Runnable {
        private final java.io.InputStream input;
        private final BlockingQueue<String> lines;

        OutputCollector(java.io.InputStream input, BlockingQueue<String> lines) {
            this.input = input;
            this.lines = lines;
        }

        @Override
        public void run() {
            try (BufferedReader buffered = new BufferedReader(
                    new InputStreamReader(input, StandardCharsets.UTF_8))) {
                String line;
                while ((line = buffered.readLine()) != null) {
                    lines.offer(line);
                }
            } catch (IOException ignored) {
                // process shutdown
            }
        }
    }

    private static FakeServerHandle startFakeServer(Path python, Path repoRoot) {
        try {
            Path script = repoRoot.resolve("scripts/e2e/deepcoin_fake_server.py");
            ProcessBuilder builder = new ProcessBuilder(
                    python.toString(),
                    script.toString(),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "0",
                    "--control-api");
            builder.directory(repoRoot.toFile());
            builder.redirectErrorStream(true);
            builder.environment().put(
                    "PYTHONPATH", repoRoot.resolve("runtime/python").toString());
            Process process = builder.start();
            BlockingQueue<String> lines = new LinkedBlockingQueue<>();
            Thread reader = new Thread(
                    new OutputCollector(process.getInputStream(), lines),
                    "r29-fake-deepcoin-stdout");
            reader.setDaemon(true);
            reader.start();

            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(20);
            StringBuilder seen = new StringBuilder();
            while (System.nanoTime() < deadline) {
                String line = lines.poll(200, TimeUnit.MILLISECONDS);
                if (line != null) {
                    seen.append(line).append('\n');
                    String marker = "fake Deepcoin listening on ";
                    int idx = line.indexOf(marker);
                    if (idx >= 0) {
                        String url = line.substring(idx + marker.length()).trim();
                        return new FakeServerHandle(process, url);
                    }
                } else if (!process.isAlive()) {
                    break;
                }
            }
            process.destroyForcibly();
            throw new IllegalStateException(
                    "fake deepcoin server failed to start; output:\n" + seen);
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("fake deepcoin startup interrupted", ex);
        } catch (IOException ex) {
            throw new IllegalStateException("fake deepcoin startup failed", ex);
        }
    }
}
