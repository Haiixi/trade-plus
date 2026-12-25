package com.tradepulse.exchange.deepcoin;

import java.net.URI;
import java.time.Duration;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.function.Consumer;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.ResponseEntity;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;

import com.tradepulse.config.DeepcoinProperties;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ArrayNode;
import tools.jackson.databind.node.JsonNodeFactory;

/**
 * Deepcoin 只读客户端（R20，AC-5）：只实现签名私有只读接口与公开合约规格查询，
 * 刻意不实现任何下单/撤单/改设置方法，从结构上保证 Java 侧不会向交易所发出写请求。
 *
 * <p>统一信封解析：{@code code} 归一为字符串；可解析且不等于 {@code "0"} 抛
 * {@link DeepcoinException}(code, msg, httpStatus)；超时、连接失败、5xx 或非 JSON 抛
 * {@link DeepcoinUnavailableException}。日志/异常消息不包含凭据、请求头或签名原文。
 */
@Component
public class DeepcoinClient {

    static final String UID_PATH = "/deepcoin/account/uid";
    static final String BALANCES_PATH = "/deepcoin/account/balances";
    static final String POSITIONS_PATH = "/deepcoin/account/positions";
    static final String LEVERAGE_INFO_PATH = "/deepcoin/account/leverage-info";
    static final String INSTRUMENTS_PATH = "/deepcoin/market/instruments";
    static final String PENDING_ORDERS_PATH = "/deepcoin/trade/v2/orders-pending";
    static final int PENDING_PAGE_LIMIT = 100;
    static final int PENDING_MAX_PAGES = 20;

    private static final JsonMapper MAPPER = JsonMapper.builder().build();

    private final String baseUrl;
    private final int readTimeoutMs;
    private final RestClient restClient;

    @Autowired
    public DeepcoinClient(DeepcoinProperties properties) {
        this(properties.baseUrl(), properties.readTimeoutMs());
    }

    /** 测试与显式构造用：baseUrl 指向回环替身，readTimeoutMs 为连接/读取超时。 */
    public DeepcoinClient(String baseUrl, int readTimeoutMs) {
        this.baseUrl = trimSlash(baseUrl);
        this.readTimeoutMs = readTimeoutMs <= 0 ? 5000 : readTimeoutMs;
        SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(Duration.ofMillis(this.readTimeoutMs));
        factory.setReadTimeout(Duration.ofMillis(this.readTimeoutMs));
        this.restClient = RestClient.builder().requestFactory(factory).build();
    }

    /** 签名私有只读：身份校验，返回 data 节点（对象 {uid}）。 */
    public JsonNode getUid(DeepcoinCredentials creds) {
        return signedGet(creds, UID_PATH, Map.of());
    }

    /** 签名私有只读：永续账户余额；instType 必填（SWAP），ccy 可选。 */
    public JsonNode getBalances(DeepcoinCredentials creds, String instType, String ccy) {
        Map<String, String> params = new LinkedHashMap<>();
        params.put("instType", required(instType, "instType"));
        putOptional(params, "ccy", ccy);
        return signedGet(creds, BALANCES_PATH, params);
    }

    /** 签名私有只读：持仓；instType 必填（SWAP），instId 可选。 */
    public JsonNode getPositions(DeepcoinCredentials creds, String instType, String instId) {
        Map<String, String> params = new LinkedHashMap<>();
        params.put("instType", required(instType, "instType"));
        putOptional(params, "instId", instId);
        return signedGet(creds, POSITIONS_PATH, params);
    }

    /** 签名私有只读：杠杆信息；instId、mgnMode、mrgPosition 全必填。 */
    public JsonNode getLeverageInfo(
            DeepcoinCredentials creds, String instId, String mgnMode, String mrgPosition) {
        Map<String, String> params = new LinkedHashMap<>();
        params.put("instId", required(instId, "instId"));
        params.put("mgnMode", required(mgnMode, "mgnMode"));
        params.put("mrgPosition", required(mrgPosition, "mrgPosition"));
        return signedGet(creds, LEVERAGE_INFO_PATH, params);
    }

    /**
     * 签名私有只读：未成交订单列表（index 从 1，limit ≤ 100）；返回订单对象数组（含 clOrdId）。
     *
     * <p>F-25：按官方 index 分页完整拉取（index=1..N，limit=100）；页长 &lt; 100 即停止，
     * 页数很少时只发一次请求。instId 可选，为空时查询全部品种。达到安全页数上限仍满页时
     * 抛 {@link DeepcoinUnavailableException}（调用方按 fail-closed 处理，不返回截断结果）。
     */
    public JsonNode listPendingOrders(DeepcoinCredentials creds, String instId) {
        ArrayNode all = JsonNodeFactory.instance.arrayNode();
        for (int index = 1; index <= PENDING_MAX_PAGES; index++) {
            Map<String, String> params = new LinkedHashMap<>();
            putOptional(params, "instId", instId);
            params.put("index", String.valueOf(index));
            params.put("limit", String.valueOf(PENDING_PAGE_LIMIT));
            JsonNode page = signedGet(creds, PENDING_ORDERS_PATH, params);
            if (page == null || !page.isArray()) {
                throw new DeepcoinUnavailableException(
                        "Deepcoin pending orders response is not an array (index " + index + ")");
            }
            int size = page.size();
            for (JsonNode row : page) {
                all.add(row);
            }
            if (size < PENDING_PAGE_LIMIT) {
                return all;
            }
        }
        throw new DeepcoinUnavailableException(
                "Deepcoin pending orders exceeded max pages " + PENDING_MAX_PAGES);
    }

    /** 公开接口（不签名）：合约规格；instType 必填（SWAP），instId 可选。 */
    public JsonNode getInstruments(String instType, String instId) {
        Map<String, String> params = new LinkedHashMap<>();
        params.put("instType", required(instType, "instType"));
        putOptional(params, "instId", instId);
        String query = DeepcoinSigner.canonicalQuery(params);
        String pathWithQuery = query.isEmpty() ? INSTRUMENTS_PATH : INSTRUMENTS_PATH + "?" + query;
        return executeGet(pathWithQuery, null);
    }

    private JsonNode signedGet(
            DeepcoinCredentials creds, String path, Map<String, String> params) {
        if (creds == null
                || creds.apiKey() == null
                || creds.apiKey().isBlank()
                || creds.apiSecret() == null
                || creds.apiSecret().isBlank()
                || creds.passphrase() == null
                || creds.passphrase().isBlank()) {
            throw new IllegalArgumentException("Deepcoin credentials are incomplete");
        }
        String query = DeepcoinSigner.canonicalQuery(params);
        String pathWithQuery = query.isEmpty() ? path : path + "?" + query;
        String timestamp = DeepcoinSigner.timestamp(Instant.now());
        String sign = DeepcoinSigner.sign(creds.apiSecret(), timestamp, "GET", pathWithQuery, "");
        Consumer<RestClient.RequestHeadersSpec<?>> headers = spec -> spec
                .header("DC-ACCESS-KEY", creds.apiKey())
                .header("DC-ACCESS-SIGN", sign)
                .header("DC-ACCESS-TIMESTAMP", timestamp)
                .header("DC-ACCESS-PASSPHRASE", creds.passphrase());
        return executeGet(pathWithQuery, headers);
    }

    private JsonNode executeGet(
            String pathWithQuery, Consumer<RestClient.RequestHeadersSpec<?>> headers) {
        try {
            RestClient.RequestHeadersSpec<?> spec = restClient
                    .get()
                    .uri(URI.create(baseUrl + pathWithQuery));
            if (headers != null) {
                headers.accept(spec);
            }
            ResponseEntity<String> entity = spec.retrieve().toEntity(String.class);
            return parseEnvelope(entity.getBody(), entity.getStatusCode().value());
        } catch (RestClientResponseException ex) {
            int status = ex.getStatusCode().value();
            if (status >= 500) {
                throw new DeepcoinUnavailableException("Deepcoin HTTP " + status + " server error");
            }
            return parseEnvelope(ex.getResponseBodyAsString(), status);
        } catch (ResourceAccessException ex) {
            throw new DeepcoinUnavailableException("Deepcoin request failed: network error", ex);
        } catch (RestClientException ex) {
            throw new DeepcoinUnavailableException("Deepcoin request failed", ex);
        }
    }

    private static JsonNode parseEnvelope(String body, int httpStatus) {
        if (body == null || body.isBlank()) {
            throw new DeepcoinUnavailableException(
                    "Deepcoin returned empty response (HTTP " + httpStatus + ")");
        }
        JsonNode root;
        try {
            root = MAPPER.readTree(body);
        } catch (Exception ex) {
            throw new DeepcoinUnavailableException(
                    "Deepcoin response is not JSON (HTTP " + httpStatus + ")");
        }
        if (root == null || !root.isObject()) {
            throw new DeepcoinUnavailableException(
                    "Deepcoin response envelope is invalid (HTTP " + httpStatus + ")");
        }
        JsonNode codeNode = root.path("code");
        if (codeNode.isMissingNode() || codeNode.isNull() || !codeNode.isValueNode()) {
            throw new DeepcoinUnavailableException(
                    "Deepcoin response envelope has no code (HTTP " + httpStatus + ")");
        }
        String code = codeNode.asString("").trim();
        if (!"0".equals(code)) {
            String msg = root.path("msg").asString("");
            throw new DeepcoinException(code, msg, httpStatus);
        }
        return root.path("data");
    }

    private static void putOptional(Map<String, String> params, String key, String value) {
        if (value != null && !value.isBlank()) {
            params.put(key, value);
        }
    }

    private static String required(String value, String name) {
        if (value == null || value.isBlank()) {
            throw new IllegalArgumentException(name + " is required");
        }
        return value;
    }

    private static String trimSlash(String raw) {
        if (raw == null || raw.isBlank()) {
            return "https://api.deepcoin.com";
        }
        String trimmed = raw.trim();
        return trimmed.endsWith("/") ? trimmed.substring(0, trimmed.length() - 1) : trimmed;
    }
}
