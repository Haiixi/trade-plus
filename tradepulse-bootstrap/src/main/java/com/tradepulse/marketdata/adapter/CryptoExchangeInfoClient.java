package com.tradepulse.marketdata.adapter;

import java.math.BigDecimal;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 交易所交易规则客户端（需求 A08）：拉取 Binance 现货 exchangeInfo 与 OKX 现货
 * public instruments，解析为最小下单量 / 数量步长 / 最小名义。
 *
 * <p>只负责「请求 + 解析」，异常（网络、超时、解析）原样上抛，由调用方
 * {@code InstrumentTradingFilterService} 统一记日志并跳过——行情同步不能被它阻断。
 * 请求走独立超时配置的 RestClient（5s 连接 / 10s 读取）。
 */
@Component
public class CryptoExchangeInfoClient {

    /** 单条规则（instrument_id 为落库形态：BINANCE:SPOT:BTCUSDT / OKX:SPOT:BTC-USDT）。 */
    public record FetchedTradingFilter(
            String instrumentId,
            BigDecimal minQty,
            BigDecimal qtyStep,
            BigDecimal minNotional,
            /** 最小价格变动单位（Binance PRICE_FILTER.tickSize / OKX tickSz）。 */
            BigDecimal priceTick) {

        public FetchedTradingFilter(
                String instrumentId, BigDecimal minQty, BigDecimal qtyStep, BigDecimal minNotional) {
            this(instrumentId, minQty, qtyStep, minNotional, null);
        }
    }

    private final RestClient binanceRestClient;
    private final RestClient binanceFuturesRestClient;
    private final RestClient okxRestClient;
    private final JsonMapper jsonMapper;

    @Autowired
    public CryptoExchangeInfoClient(
            @Qualifier("binanceRestClient") RestClient binanceRestClient,
            @Qualifier("binanceFuturesRestClient") RestClient binanceFuturesRestClient,
            @Qualifier("okxRestClient") RestClient okxRestClient,
            JsonMapper jsonMapper) {
        this.binanceRestClient = withTimeout(binanceRestClient);
        this.binanceFuturesRestClient = withTimeout(binanceFuturesRestClient);
        this.okxRestClient = withTimeout(okxRestClient);
        this.jsonMapper = jsonMapper;
    }

    /** 兼容旧调用方（单测只测解析时不需要 futures client）。 */
    public CryptoExchangeInfoClient(
            RestClient binanceRestClient, RestClient okxRestClient, JsonMapper jsonMapper) {
        this(binanceRestClient, binanceRestClient, okxRestClient, jsonMapper);
    }

    /** 拉取 Binance 全部现货交易规则（一次 exchangeInfo）。 */
    public List<FetchedTradingFilter> fetchBinanceSpotFilters() {
        String body = binanceRestClient
                .get()
                .uri(uriBuilder -> uriBuilder.path("/api/v3/exchangeInfo").build())
                .retrieve()
                .body(String.class);
        return parseBinanceExchangeInfo(body);
    }

    /** 拉取 Binance 全部永续合约交易规则（一次 fapi exchangeInfo）。 */
    public List<FetchedTradingFilter> fetchBinanceFuturesFilters() {
        String body = binanceFuturesRestClient
                .get()
                .uri(uriBuilder -> uriBuilder.path("/fapi/v1/exchangeInfo").build())
                .retrieve()
                .body(String.class);
        return parseBinanceExchangeInfo(body, "BINANCE:SWAP:", true);
    }

    /** 拉取 OKX 全部永续合约规则（public/instruments?instType=SWAP）。 */
    public List<FetchedTradingFilter> fetchOkxSwapFilters() {
        String body = okxRestClient
                .get()
                .uri(uriBuilder -> uriBuilder
                        .path("/api/v5/public/instruments")
                        .queryParam("instType", "SWAP")
                        .build())
                .retrieve()
                .body(String.class);
        return parseOkxInstruments(body, "OKX:SWAP:");
    }

    /** 拉取 OKX 全部现货交易规则（一次 public/instruments?instType=SPOT）。 */
    public List<FetchedTradingFilter> fetchOkxSpotFilters() {
        String body = okxRestClient
                .get()
                .uri(uriBuilder -> uriBuilder
                        .path("/api/v5/public/instruments")
                        .queryParam("instType", "SPOT")
                        .build())
                .retrieve()
                .body(String.class);
        return parseOkxInstruments(body);
    }

    /**
     * 解析 Binance exchangeInfo：取 {@code LOT_SIZE} 的 minQty / stepSize；
     * 名义下限兼容 {@code NOTIONAL}（applyMinToMarket=true）与较旧的
     * {@code MIN_NOTIONAL}（applyToMarket=true），两者都没有时留空。
     * 缺 LOT_SIZE 或 minQty / stepSize 非正数的标的不产出规则行。
     */
    public List<FetchedTradingFilter> parseBinanceExchangeInfo(String payload) {
        return parseBinanceExchangeInfo(payload, "BINANCE:SPOT:", false);
    }

    public List<FetchedTradingFilter> parseBinanceExchangeInfo(
            String payload, String instrumentPrefix, boolean perpetualOnly) {
        if (payload == null || payload.isBlank()) {
            return List.of();
        }
        JsonNode root = jsonMapper.readTree(payload);
        JsonNode symbols = root.path("symbols");
        if (!symbols.isArray()) {
            return List.of();
        }
        List<FetchedTradingFilter> rules = new ArrayList<>();
        for (JsonNode symbolNode : symbols) {
            String symbol = symbolNode.path("symbol").asString("").trim();
            if (symbol.isEmpty()) {
                continue;
            }
            if (perpetualOnly) {
                String contractType = symbolNode.path("contractType").asString("").trim();
                if (!"PERPETUAL".equalsIgnoreCase(contractType)) {
                    continue;
                }
            }
            BigDecimal minQty = null;
            BigDecimal qtyStep = null;
            BigDecimal minNotional = null;
            BigDecimal priceTick = null;
            JsonNode filters = symbolNode.path("filters");
            if (filters.isArray()) {
                for (JsonNode filter : filters) {
                    String type = filter.path("filterType").asString("").trim().toUpperCase();
                    if ("LOT_SIZE".equals(type)) {
                        minQty = decimalOrNull(filter.path("minQty"));
                        qtyStep = decimalOrNull(filter.path("stepSize"));
                    } else if ("PRICE_FILTER".equals(type)) {
                        priceTick = decimalOrNull(filter.path("tickSize"));
                    } else if ("NOTIONAL".equals(type)) {
                        if (filter.path("applyMinToMarket").asBoolean(false)) {
                            BigDecimal value = decimalOrNull(filter.path("minNotional"));
                            if (value != null) {
                                minNotional = value;
                            }
                        }
                    } else if ("MIN_NOTIONAL".equals(type) && minNotional == null) {
                        boolean applies = filter.path("applyToMarket").asBoolean(false)
                                || filter.path("applyMinToMarket").asBoolean(false);
                        if (applies) {
                            minNotional = decimalOrNull(filter.path("minNotional"));
                        }
                    }
                }
            }
            if (minQty == null || qtyStep == null || minQty.signum() <= 0 || qtyStep.signum() <= 0) {
                continue;
            }
            String upper = symbol.toUpperCase(java.util.Locale.ROOT);
            String instrumentId = perpetualOnly
                    ? instrumentPrefix + hyphenateFuturesSymbol(upper)
                    : instrumentPrefix + upper;
            rules.add(new FetchedTradingFilter(
                    instrumentId,
                    minQty,
                    qtyStep,
                    minNotional,
                    priceTick));
        }
        return rules;
    }

    /**
     * 解析 OKX public/instruments：{@code lotSz} = 步长，{@code minSz} = 最小数量；
     * 该接口不提供最小名义，minNotional 恒为 null（对应检查自动跳过）。
     */
    public List<FetchedTradingFilter> parseOkxInstruments(String payload) {
        return parseOkxInstruments(payload, "OKX:SPOT:");
    }

    public List<FetchedTradingFilter> parseOkxInstruments(String payload, String instrumentPrefix) {
        if (payload == null || payload.isBlank()) {
            return List.of();
        }
        JsonNode root = jsonMapper.readTree(payload);
        if (!"0".equals(root.path("code").asString(""))) {
            throw new IllegalStateException("OKX instruments 返回错误码 code=" + root.path("code").asString(""));
        }
        JsonNode data = root.path("data");
        if (!data.isArray()) {
            return List.of();
        }
        List<FetchedTradingFilter> rules = new ArrayList<>();
        for (JsonNode instrument : data) {
            String instId = instrument.path("instId").asString("").trim();
            if (instId.isEmpty()) {
                continue;
            }
            BigDecimal minQty = decimalOrNull(instrument.path("minSz"));
            BigDecimal qtyStep = decimalOrNull(instrument.path("lotSz"));
            BigDecimal priceTick = decimalOrNull(instrument.path("tickSz"));
            if (minQty == null || qtyStep == null || minQty.signum() <= 0 || qtyStep.signum() <= 0) {
                continue;
            }
            rules.add(new FetchedTradingFilter(
                    instrumentPrefix + instId.toUpperCase(java.util.Locale.ROOT),
                    minQty, qtyStep, null, priceTick));
        }
        return rules;
    }

    /** Binance 永续 symbol（BTCUSDT）→ 平台 instrument_id 口径（BTC-USDT）。 */
    private static String hyphenateFuturesSymbol(String symbol) {
        for (String quote : new String[] {"USDT", "USDC", "BUSD"}) {
            if (symbol.endsWith(quote) && symbol.length() > quote.length()) {
                return symbol.substring(0, symbol.length() - quote.length()) + "-" + quote;
            }
        }
        return symbol;
    }

    private static BigDecimal decimalOrNull(JsonNode node) {
        if (node == null || node.isNull() || node.isMissingNode()) {
            return null;
        }
        String raw = node.asString("").trim();
        if (raw.isEmpty()) {
            return null;
        }
        try {
            return new BigDecimal(raw);
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    private static RestClient withTimeout(RestClient base) {
        SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(Duration.ofSeconds(5));
        factory.setReadTimeout(Duration.ofSeconds(10));
        return base.mutate().requestFactory(factory).build();
    }
}
