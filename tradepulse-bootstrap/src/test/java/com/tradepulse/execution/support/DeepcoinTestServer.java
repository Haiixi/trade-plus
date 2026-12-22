package com.tradepulse.execution.support;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;
import java.util.regex.Pattern;

import com.tradepulse.exchange.deepcoin.DeepcoinSigner;

import okhttp3.mockwebserver.Dispatcher;
import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.RecordedRequest;

/**
 * 回环假 Deepcoin HTTP 服务（测试专用）：逐项校验方法/路径/四个签名头并重算 HMAC；
 * 只记录去敏后的方法+路径，绝不记录请求头、签名值或凭据。
 */
public final class DeepcoinTestServer {

    public static final String KEY = "r20-test-key";
    public static final String SECRET = "r20-test-secret-key";
    public static final String PASSPHRASE = "r20-test-passphrase";
    private static final Pattern TIMESTAMP =
            Pattern.compile("^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}\\.\\d{3}Z$");

    private static final String DEFAULT_BTC_SPEC =
            "{\"instType\":\"SWAP\",\"instId\":\"BTC-USDT-SWAP\",\"uly\":\"BTC-USDT\","
                    + "\"baseCcy\":\"BTC\",\"quoteCcy\":\"USDT\",\"ctVal\":\"0.001\","
                    + "\"ctValCcy\":\"BTC\",\"listTime\":\"1600000000000\",\"lever\":\"125\","
                    + "\"tickSz\":\"0.1\",\"lotSz\":\"1\",\"minSz\":\"1\",\"ctType\":\"linear\","
                    + "\"alias\":\"BTC\",\"state\":\"live\",\"maxLmtSz\":\"200000\","
                    + "\"maxMktSz\":\"200000\"}";
    private static final String DEFAULT_ETH_SPEC =
            "{\"instType\":\"SWAP\",\"instId\":\"ETH-USDT-SWAP\",\"uly\":\"ETH-USDT\","
                    + "\"baseCcy\":\"ETH\",\"quoteCcy\":\"USDT\",\"ctVal\":\"0.1\","
                    + "\"ctValCcy\":\"ETH\",\"listTime\":\"1600000000000\",\"lever\":\"100\","
                    + "\"tickSz\":\"0.01\",\"lotSz\":\"1\",\"minSz\":\"1\",\"ctType\":\"linear\","
                    + "\"alias\":\"ETH\",\"state\":\"live\",\"maxLmtSz\":\"100000\","
                    + "\"maxMktSz\":\"100000\"}";

    private static final String ORDER_PATH = "/deepcoin/trade/order";

    private final MockWebServer server = new MockWebServer();
    private final CopyOnWriteArrayList<String> seenPaths = new CopyOnWriteArrayList<>();
    private final CopyOnWriteArrayList<String> seenMethods = new CopyOnWriteArrayList<>();
    private final AtomicLong orderIdSeq = new AtomicLong(1000);

    private volatile String btcSpec = DEFAULT_BTC_SPEC;
    private volatile String ethSpec = DEFAULT_ETH_SPEC;
    private volatile String lever = "5";
    private volatile String mgnMode = "cross";
    private volatile String mrgPosition = "merge";
    private volatile String equity = "100000";
    private volatile String availBal = "1000000";
    private volatile String positionsJson = "[]";
    private volatile String pendingOrdersJson = "[]";
    private volatile String failInstruments = null;
    private volatile String failLeverage = null;
    private volatile String failBalances = null;
    private volatile String failPositions = null;
    private volatile String failPending = null;
    private volatile PauseOnPath pause = null;

    /**
     * 确定性交错屏障：命中指定路径子串时先 released 闩通知测试线程，再等待测试放行；
     * 只触发一次，带 20 秒超时避免测试失败时永久阻塞 MockWebServer 线程。
     */
    public static final class PauseOnPath {
        private final String pathSubstring;
        private final CountDownLatch reached = new CountDownLatch(1);
        private final CountDownLatch release = new CountDownLatch(1);
        private final AtomicBoolean triggered = new AtomicBoolean(false);

        private PauseOnPath(String pathSubstring) {
            this.pathSubstring = pathSubstring;
        }

        boolean matches(String path) {
            return path != null && path.contains(pathSubstring);
        }

        public boolean awaitReached(long timeoutMillis) throws InterruptedException {
            return reached.await(timeoutMillis, TimeUnit.MILLISECONDS);
        }

        public void release() {
            release.countDown();
        }

        private void awaitRelease() {
            try {
                release.await(20, TimeUnit.SECONDS);
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
            }
        }
    }

    public DeepcoinTestServer() {
        server.setDispatcher(new Dispatcher() {
            @Override
            public MockResponse dispatch(RecordedRequest request) {
                return handle(request);
            }
        });
    }

    public DeepcoinTestServer start() {
        try {
            server.start();
        } catch (Exception ex) {
            throw new IllegalStateException("mock Deepcoin server failed to start", ex);
        }
        return this;
    }

    public void shutdown() {
        try {
            server.shutdown();
        } catch (Exception ignored) {
            // test teardown
        }
    }

    public String baseUrl() {
        return server.url("/").toString().replaceAll("/$", "");
    }

    public void reset() {
        btcSpec = DEFAULT_BTC_SPEC;
        ethSpec = DEFAULT_ETH_SPEC;
        lever = "5";
        mgnMode = "cross";
        mrgPosition = "merge";
        equity = "100000";
        availBal = "1000000";
        positionsJson = "[]";
        pendingOrdersJson = "[]";
        failInstruments = null;
        failLeverage = null;
        failBalances = null;
        failPositions = null;
        failPending = null;
        pause = null;
        seenPaths.clear();
        seenMethods.clear();
    }

    /** 在命中指定路径子串的下一次交易所读取处暂停（释放前不返回响应）。 */
    public PauseOnPath pauseOnceOnPath(String pathSubstring) {
        PauseOnPath created = new PauseOnPath(pathSubstring);
        this.pause = created;
        return created;
    }

    public void setBtcSpec(String json) {
        this.btcSpec = json;
    }

    public void setLever(String lever) {
        this.lever = lever;
    }

    public void setMarginMode(String mgnMode, String mrgPosition) {
        this.mgnMode = mgnMode;
        this.mrgPosition = mrgPosition;
    }

    public void setAvailBal(String availBal) {
        this.availBal = availBal;
    }

    public void setEquity(String equity) {
        this.equity = equity;
    }

    public void setPositionsJson(String json) {
        this.positionsJson = json;
    }

    public void setPendingOrdersJson(String json) {
        this.pendingOrdersJson = json;
    }

    public void failInstruments(String code) {
        this.failInstruments = code;
    }

    public void failLeverage(String code) {
        this.failLeverage = code;
    }

    public void failBalances(String code) {
        this.failBalances = code;
    }

    public void failPositions(String code) {
        this.failPositions = code;
    }

    public void failPending(String code) {
        this.failPending = code;
    }

    public List<String> seenPaths() {
        return List.copyOf(seenPaths);
    }

    public List<String> seenMethods() {
        return List.copyOf(seenMethods);
    }

    /** 非 GET 请求数（Java 侧不应有任何写请求；结构守卫另测）。 */
    public long nonGetRequests() {
        return seenMethods.stream().filter(method -> !"GET".equals(method)).count();
    }

    /** 发往 /deepcoin/trade/ 的非 GET 写请求数。 */
    public long tradeWriteRequests() {
        long count = 0;
        for (int i = 0; i < seenPaths.size(); i++) {
            String path = seenPaths.get(i);
            String method = seenMethods.get(i);
            if (path.startsWith("/deepcoin/trade/") && !"GET".equals(method)) {
                count++;
            }
        }
        return count;
    }

    private MockResponse handle(RecordedRequest request) {
        String path = request.getPath();
        String method = request.getMethod();
        seenPaths.add(path);
        seenMethods.add(method);
        PauseOnPath activePause = pause;
        if (activePause != null
                && activePause.matches(path)
                && activePause.triggered.compareAndSet(false, true)) {
            activePause.reached.countDown();
            activePause.awaitRelease();
        }
        String basePath = path.contains("?") ? path.substring(0, path.indexOf('?')) : path;
        // Python 真实执行 worker 测试只允许经签名校验的 POST /deepcoin/trade/order；
        // 其余非 GET 仍按原口径 405，GET 行为保持不变。
        boolean authenticatedOrderPost = "POST".equals(method) && ORDER_PATH.equals(basePath);
        if (!"GET".equals(method) && !authenticatedOrderPost) {
            return error(405, "50115", "Invalid request type");
        }
        boolean publicPath = "/deepcoin/market/instruments".equals(basePath);
        if (!publicPath) {
            String key = request.getHeader("DC-ACCESS-KEY");
            String sign = request.getHeader("DC-ACCESS-SIGN");
            String timestamp = request.getHeader("DC-ACCESS-TIMESTAMP");
            String passphrase = request.getHeader("DC-ACCESS-PASSPHRASE");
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
        if (authenticatedOrderPost) {
            return ok("{\"sCode\":\"0\",\"sMsg\":\"\",\"ordId\":\"R26-"
                    + orderIdSeq.incrementAndGet() + "\"}");
        }
        if (path.startsWith("/deepcoin/market/instruments")) {
            if (failInstruments != null) {
                return error(500, failInstruments, "instruments unavailable");
            }
            return ok("[" + btcSpec + "," + ethSpec + "]");
        }
        if (path.startsWith("/deepcoin/account/leverage-info")) {
            if (failLeverage != null) {
                return error(500, failLeverage, "leverage unavailable");
            }
            return ok("{\"instId\":\"BTC-USDT-SWAP\",\"lever\":\"" + lever
                    + "\",\"mgnMode\":\"" + mgnMode + "\",\"mrgPosition\":\"" + mrgPosition + "\"}");
        }
        if (path.startsWith("/deepcoin/account/balances")) {
            if (failBalances != null) {
                return error(500, failBalances, "balances unavailable");
            }
            return ok("[{\"ccy\":\"USDT\",\"bal\":\"" + availBal + "\",\"frozenBal\":\"0\","
                    + "\"availBal\":\"" + availBal + "\",\"unrealizedProfit\":\"0\","
                    + "\"equity\":\"" + equity + "\"}]");
        }
        if (path.startsWith("/deepcoin/account/positions")) {
            if (failPositions != null) {
                return error(500, failPositions, "positions unavailable");
            }
            return ok(positionsJson);
        }
        if (path.startsWith("/deepcoin/trade/v2/orders-pending")) {
            if (failPending != null) {
                return error(500, failPending, "pending unavailable");
            }
            return ok(pendingOrdersJson);
        }
        if (path.startsWith("/deepcoin/account/uid")) {
            return ok("{\"uid\":\"10001\"}");
        }
        return error(404, "404", "Not found");
    }

    private static MockResponse ok(String dataJson) {
        return new MockResponse()
                .setResponseCode(200)
                .setHeader("Content-Type", "application/json")
                .setBody("{\"code\":\"0\",\"msg\":\"\",\"data\":" + dataJson + "}");
    }

    private static MockResponse error(int status, String code, String msg) {
        return new MockResponse()
                .setResponseCode(status)
                .setHeader("Content-Type", "application/json")
                .setBody("{\"code\":\"" + code + "\",\"msg\":\"" + msg + "\",\"data\":null}");
    }
}
