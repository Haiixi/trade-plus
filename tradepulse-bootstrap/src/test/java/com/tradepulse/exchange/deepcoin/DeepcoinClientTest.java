package com.tradepulse.exchange.deepcoin;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.List;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.regex.Pattern;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import okhttp3.mockwebserver.Dispatcher;
import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.RecordedRequest;
import okhttp3.mockwebserver.SocketPolicy;
import tools.jackson.databind.JsonNode;

/**
 * Deepcoin 只读客户端单元测试：MockWebServer 使用测试凭据重算 HMAC，逐项校验方法、路径、
 * 四个签名头与查询串排序；断言业务错误/不可用错误分类。日志与断言消息不出现签名值或密钥。
 */
class DeepcoinClientTest {

    private static final String KEY = "r20-test-key";
    private static final String SECRET = "r20-test-secret-key";
    private static final String PASSPHRASE = "r20-test-passphrase";
    private static final Pattern TIMESTAMP =
            Pattern.compile("^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}\\.\\d{3}Z$");

    private MockWebServer server;
    private VerifyingDispatcher dispatcher;
    private DeepcoinClient client;
    private DeepcoinCredentials credentials;

    @BeforeEach
    void startServer() throws Exception {
        dispatcher = new VerifyingDispatcher();
        server = new MockWebServer();
        server.setDispatcher(dispatcher);
        server.start();
        String base = server.url("/").toString().replaceAll("/$", "");
        client = new DeepcoinClient(base, 400);
        credentials = new DeepcoinCredentials(KEY, SECRET, PASSPHRASE);
    }

    @AfterEach
    void stopServer() throws Exception {
        server.shutdown();
    }

    @Test
    void getUidSendsSignedHeadersAndParsesData() {
        dispatcher.enqueue(ok("{\"uid\":\"10001\"}"));

        JsonNode data = client.getUid(credentials);

        assertThat(data.path("uid").asString()).isEqualTo("10001");
        List<Seen> seen = dispatcher.seen();
        assertThat(seen).hasSize(1);
        Seen request = seen.get(0);
        assertThat(request.method()).isEqualTo("GET");
        assertThat(request.path()).isEqualTo("/deepcoin/account/uid");
        assertThat(request.hasKey()).isTrue();
        assertThat(request.hasSign()).isTrue();
        assertThat(request.hasTimestamp()).isTrue();
        assertThat(request.hasPassphrase()).isTrue();
    }

    @Test
    void getBalancesSortsQueryAndSignsPathWithQuery() {
        dispatcher.enqueue(ok("[{\"ccy\":\"USDT\",\"bal\":\"1000\",\"equity\":\"1000\"}]"));

        JsonNode data = client.getBalances(credentials, "SWAP", "USDT");

        assertThat(data.isArray()).isTrue();
        assertThat(data.path(0).path("ccy").asString()).isEqualTo("USDT");
        assertThat(dispatcher.seen().get(0).path())
                .isEqualTo("/deepcoin/account/balances?ccy=USDT&instType=SWAP");
    }

    @Test
    void getBalancesOmitsOptionalCcy() {
        dispatcher.enqueue(ok("[]"));

        client.getBalances(credentials, "SWAP", null);

        assertThat(dispatcher.seen().get(0).path())
                .isEqualTo("/deepcoin/account/balances?instType=SWAP");
    }

    @Test
    void getPositionsSignsSortedQuery() {
        dispatcher.enqueue(ok("[{\"instId\":\"BTC-USDT-SWAP\",\"pos\":\"3\"}]"));

        JsonNode data = client.getPositions(credentials, "SWAP", "BTC-USDT-SWAP");

        assertThat(data.path(0).path("pos").asString()).isEqualTo("3");
        assertThat(dispatcher.seen().get(0).path())
                .isEqualTo("/deepcoin/account/positions?instId=BTC-USDT-SWAP&instType=SWAP");
    }

    @Test
    void listPendingOrdersIsSignedGetWithSortedQuery() {
        dispatcher.enqueue(ok("[{\"instId\":\"BTC-USDT-SWAP\",\"clOrdId\":\"TP000000000000000001\"}]"));

        JsonNode data = client.listPendingOrders(credentials, "BTC-USDT-SWAP");

        assertThat(data.isArray()).isTrue();
        assertThat(data.path(0).path("clOrdId").asString()).isEqualTo("TP000000000000000001");
        Seen request = dispatcher.seen().get(0);
        assertThat(request.method()).isEqualTo("GET");
        assertThat(request.path())
                .isEqualTo("/deepcoin/trade/v2/orders-pending?index=1&instId=BTC-USDT-SWAP&limit=100");
        assertThat(request.hasKey()).isTrue();
        assertThat(request.hasSign()).isTrue();
        assertThat(request.hasTimestamp()).isTrue();
        assertThat(request.hasPassphrase()).isTrue();
    }

    @Test
    void listPendingOrdersPaginatesByIndexUntilShortPage() {
        dispatcher.enqueue(ok(pendingPage(100)));
        dispatcher.enqueue(ok(pendingPage(1)));

        JsonNode data = client.listPendingOrders(credentials, "BTC-USDT-SWAP");

        assertThat(data.isArray()).isTrue();
        assertThat(data.size()).isEqualTo(101);
        List<Seen> seen = dispatcher.seen();
        assertThat(seen).hasSize(2);
        assertThat(seen.get(0).path())
                .isEqualTo("/deepcoin/trade/v2/orders-pending?index=1&instId=BTC-USDT-SWAP&limit=100");
        assertThat(seen.get(1).path())
                .isEqualTo("/deepcoin/trade/v2/orders-pending?index=2&instId=BTC-USDT-SWAP&limit=100");
    }

    @Test
    void listPendingOrdersOmitsOptionalInstId() {
        dispatcher.enqueue(ok("[]"));

        client.listPendingOrders(credentials, null);

        assertThat(dispatcher.seen()).hasSize(1);
        assertThat(dispatcher.seen().get(0).path())
                .isEqualTo("/deepcoin/trade/v2/orders-pending?index=1&limit=100");
    }

    @Test
    void listPendingOrdersFailsAfterMaxPagesStillFull() {
        for (int i = 0; i < DeepcoinClient.PENDING_MAX_PAGES; i++) {
            dispatcher.enqueue(ok(pendingPage(100)));
        }

        assertThatThrownBy(() -> client.listPendingOrders(credentials, null))
                .isInstanceOf(DeepcoinUnavailableException.class)
                .hasMessageContaining("max pages");
        assertThat(dispatcher.seen()).hasSize(DeepcoinClient.PENDING_MAX_PAGES);
    }

    @Test
    void getLeverageInfoSendsAllRequiredParamsSorted() {
        dispatcher.enqueue(ok("{\"instId\":\"BTC-USDT-SWAP\",\"lever\":\"5\","
                + "\"mgnMode\":\"cross\",\"mrgPosition\":\"merge\"}"));

        JsonNode data = client.getLeverageInfo(credentials, "BTC-USDT-SWAP", "cross", "merge");

        assertThat(data.path("lever").asString()).isEqualTo("5");
        assertThat(dispatcher.seen().get(0).path())
                .isEqualTo("/deepcoin/account/leverage-info?instId=BTC-USDT-SWAP&mgnMode=cross&mrgPosition=merge");
    }

    @Test
    void getInstrumentsIsPublicAndUnsigned() {
        dispatcher.enqueue(ok("[{\"instId\":\"BTC-USDT-SWAP\",\"ctVal\":\"0.001\"}]"));

        JsonNode data = client.getInstruments("SWAP", null);

        assertThat(data.path(0).path("ctVal").asString()).isEqualTo("0.001");
        Seen request = dispatcher.seen().get(0);
        assertThat(request.path()).isEqualTo("/deepcoin/market/instruments?instType=SWAP");
        assertThat(request.hasKey()).isFalse();
        assertThat(request.hasSign()).isFalse();
        assertThat(request.hasTimestamp()).isFalse();
        assertThat(request.hasPassphrase()).isFalse();
    }

    @Test
    void getInstrumentsOptionalInstId() {
        dispatcher.enqueue(ok("[]"));

        client.getInstruments("SWAP", "ETH-USDT-SWAP");

        assertThat(dispatcher.seen().get(0).path())
                .isEqualTo("/deepcoin/market/instruments?instId=ETH-USDT-SWAP&instType=SWAP");
    }

    @Test
    void wrongKeyThrowsDeepcoinExceptionWithCode50113() {
        DeepcoinCredentials wrong =
                new DeepcoinCredentials("r20-wrong-key", SECRET, PASSPHRASE);
        assertThatThrownBy(() -> client.getUid(wrong))
                .isInstanceOfSatisfying(DeepcoinException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo("50113");
                    assertThat(ex.getHttpStatus()).isEqualTo(401);
                    assertThat(ex.getMessage()).doesNotContain("r20-wrong-key", SECRET, PASSPHRASE);
                });
    }

    @Test
    void wrongSecretThrowsDeepcoinExceptionWithCode50111() {
        DeepcoinCredentials wrong =
                new DeepcoinCredentials(KEY, "r20-wrong-secret", PASSPHRASE);
        assertThatThrownBy(() -> client.getUid(wrong))
                .isInstanceOfSatisfying(DeepcoinException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo("50111");
                    assertThat(ex.getHttpStatus()).isEqualTo(401);
                    assertThat(ex.getMessage()).doesNotContain(KEY, "r20-wrong-secret", PASSPHRASE);
                });
    }

    @Test
    void wrongPassphraseThrowsDeepcoinExceptionWithCode50105() {
        DeepcoinCredentials wrong =
                new DeepcoinCredentials(KEY, SECRET, "r20-wrong-passphrase");
        assertThatThrownBy(() -> client.getUid(wrong))
                .isInstanceOfSatisfying(DeepcoinException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo("50105");
                    assertThat(ex.getHttpStatus()).isEqualTo(401);
                    assertThat(ex.getMessage()).doesNotContain(KEY, SECRET, "r20-wrong-passphrase");
                });
    }

    @Test
    void numericCodeInHttp200EnvelopeIsNormalizedAndThrowsDeepcoinException() {
        dispatcher.enqueue(new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "application/json")
                .setBody("{\"code\":50114,\"msg\":\"Invalid authorization\",\"data\":null}"));

        assertThatThrownBy(() -> client.getUid(credentials))
                .isInstanceOfSatisfying(DeepcoinException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo("50114");
                    assertThat(ex.getMsg()).isEqualTo("Invalid authorization");
                    assertThat(ex.getHttpStatus()).isEqualTo(200);
                });
    }

    @Test
    void nonZeroEnvelopeWithHttp400IsBusinessException() {
        dispatcher.enqueue(new MockResponse()
                .setResponseCode(400)
                .setHeader("Content-Type", "application/json")
                .setBody("{\"code\":\"50100\",\"msg\":\"API is frozen\",\"data\":null}"));

        assertThatThrownBy(() -> client.getUid(credentials))
                .isInstanceOfSatisfying(DeepcoinException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo("50100");
                    assertThat(ex.getHttpStatus()).isEqualTo(400);
                });
    }

    @Test
    void timeoutThrowsDeepcoinUnavailableWithoutLeakingSecrets() {
        dispatcher.enqueue(new MockResponse().setSocketPolicy(SocketPolicy.NO_RESPONSE));

        assertThatThrownBy(() -> client.getUid(credentials))
                .isInstanceOfSatisfying(DeepcoinUnavailableException.class, ex -> {
                    assertThat(ex.getMessage())
                            .doesNotContain(KEY, SECRET, PASSPHRASE, "DC-ACCESS");
                });
    }

    @Test
    void nonJsonResponseThrowsUnavailable() {
        dispatcher.enqueue(new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "text/plain")
                .setBody("not-json"));

        assertThatThrownBy(() -> client.getUid(credentials))
                .isInstanceOfSatisfying(DeepcoinUnavailableException.class, ex ->
                        assertThat(ex.getMessage()).doesNotContain(KEY, SECRET, PASSPHRASE));
    }

    @Test
    void http500ThrowsUnavailableEvenWithJsonEnvelope() {
        dispatcher.enqueue(new MockResponse()
                .setResponseCode(500)
                .setHeader("Content-Type", "application/json")
                .setBody("{\"code\":\"500\",\"msg\":\"internal error\",\"data\":null}"));

        assertThatThrownBy(() -> client.getUid(credentials))
                .isInstanceOf(DeepcoinUnavailableException.class);
    }

    @Test
    void envelopeWithoutCodeThrowsUnavailable() {
        dispatcher.enqueue(new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "application/json")
                .setBody("{\"msg\":\"missing code\",\"data\":{}}"));

        assertThatThrownBy(() -> client.getUid(credentials))
                .isInstanceOf(DeepcoinUnavailableException.class);
    }

    @Test
    void invalidQueryValueIsRejectedBeforeSendingRequest() {
        assertThatThrownBy(() -> client.getBalances(credentials, "SWAP", "US DT"))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("UNSUPPORTED_QUERY_VALUE");
        assertThat(dispatcher.seen()).isEmpty();
    }

    @Test
    void requiredQueryParamsAreValidated() {
        assertThatThrownBy(() -> client.getBalances(credentials, " ", "USDT"))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> client.getLeverageInfo(credentials, "BTC-USDT-SWAP", null, "merge"))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> client.getInstruments(null, null))
                .isInstanceOf(IllegalArgumentException.class);
        assertThat(dispatcher.seen()).isEmpty();
    }

    @Test
    void credentialsToStringNeverContainsSecrets() {
        assertThat(credentials.toString())
                .isEqualTo("DeepcoinCredentials[REDACTED]")
                .doesNotContain(KEY, SECRET, PASSPHRASE);
    }

    private static MockResponse ok(String dataJson) {
        return new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "application/json")
                .setBody("{\"code\":\"0\",\"msg\":\"\",\"data\":" + dataJson + "}");
    }

    private static String pendingPage(int count) {
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < count; i++) {
            if (i > 0) {
                sb.append(',');
            }
            sb.append("{\"instId\":\"BTC-USDT-SWAP\",\"clOrdId\":\"TPPAGE")
                    .append(i)
                    .append("\"}");
        }
        return sb.append(']').toString();
    }

    /** 只记录头是否存在，不保存签名值、密钥或 Passphrase。 */
    private record Seen(
            String method,
            String path,
            boolean hasKey,
            boolean hasSign,
            boolean hasTimestamp,
            boolean hasPassphrase) {}

    /**
     * MockWebServer Dispatcher：用测试凭据重算 HMAC 校验方法、路径、四个头；
     * 任一不符返回官方错误码（50103/50104/50105/50106/50107/50111/50112/50113）。
     */
    private static final class VerifyingDispatcher extends Dispatcher {

        private final ConcurrentLinkedQueue<MockResponse> queue = new ConcurrentLinkedQueue<>();
        private final CopyOnWriteArrayList<Seen> seen = new CopyOnWriteArrayList<>();

        void enqueue(MockResponse response) {
            queue.add(response);
        }

        List<Seen> seen() {
            return List.copyOf(seen);
        }

        @Override
        public MockResponse dispatch(RecordedRequest request) {
            String path = request.getPath();
            String method = request.getMethod();
            if (!"GET".equals(method)) {
                return error(405, "50115", "Invalid request type");
            }
            String basePath = path.contains("?") ? path.substring(0, path.indexOf('?')) : path;
            boolean publicPath = DeepcoinClient.INSTRUMENTS_PATH.equals(basePath);
            String key = request.getHeader("DC-ACCESS-KEY");
            String sign = request.getHeader("DC-ACCESS-SIGN");
            String timestamp = request.getHeader("DC-ACCESS-TIMESTAMP");
            String passphrase = request.getHeader("DC-ACCESS-PASSPHRASE");
            if (!publicPath) {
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
            seen.add(new Seen(
                    method,
                    path,
                    key != null,
                    sign != null,
                    timestamp != null,
                    passphrase != null));
            MockResponse response = queue.poll();
            if (response == null) {
                return error(500, "500", "no scripted response");
            }
            return response;
        }

        private static MockResponse error(int status, String code, String msg) {
            return new MockResponse()
                    .setResponseCode(status)
                    .setHeader("Content-Type", "application/json")
                    .setBody("{\"code\":\"" + code + "\",\"msg\":\"" + msg + "\",\"data\":null}");
        }
    }
}
