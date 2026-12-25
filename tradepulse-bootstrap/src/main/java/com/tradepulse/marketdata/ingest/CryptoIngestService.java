package com.tradepulse.marketdata.ingest;

import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.ResultSetExtractor;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.CandleNotifyPublisher;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class CryptoIngestService {

    private static final String INTERVAL = "5m";
    private static final int MAX_BATCH_SIZE = 500;
    private static final int MAX_SYMBOLS = 100;
    private static final int GAP_LOOKBACK_HOURS = 72;
    private static final Pattern BINANCE_SYMBOL = Pattern.compile("^[A-Z0-9]{2,32}$");
    private static final Pattern OKX_SYMBOL = Pattern.compile("^[A-Z0-9]+-[A-Z0-9]+(?:-SWAP)?$");
    private static final List<String> QUOTES = List.of("USDT", "USDC", "BUSD", "FDUSD", "BTC", "ETH", "BNB");
    private static final String UPSERT_CANDLE_SQL =
            """
            INSERT INTO candles (
                instrument_id, venue, interval, open_time, open, high, low, close,
                volume, source, as_of
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (instrument_id, venue, interval, open_time) DO UPDATE SET
                open = EXCLUDED.open,
                high = EXCLUDED.high,
                low = EXCLUDED.low,
                close = EXCLUDED.close,
                volume = EXCLUDED.volume,
                source = EXCLUDED.source,
                as_of = EXCLUDED.as_of
            WHERE candles.open IS DISTINCT FROM EXCLUDED.open
               OR candles.high IS DISTINCT FROM EXCLUDED.high
               OR candles.low IS DISTINCT FROM EXCLUDED.low
               OR candles.close IS DISTINCT FROM EXCLUDED.close
               OR candles.volume IS DISTINCT FROM EXCLUDED.volume
            RETURNING id
            """;

    private final InstrumentRepository instrumentRepository;
    private final CandleRepository candleRepository;
    private final JdbcTemplate jdbcTemplate;
    private final CandleNotifyPublisher candleNotifyPublisher;
    private final BinanceFuturesCandleRollupService candleRollupService;

    public CryptoCheckpointResponse checkpoints(CryptoCheckpointRequest request) {
        Feed feed = requireFeed(request == null ? null : request.venue(), request == null ? null : request.productType());
        List<String> symbols = request == null ? null : request.symbols();
        if (symbols == null || symbols.isEmpty() || symbols.size() > MAX_SYMBOLS) {
            throw validation(
                    "symbols must contain between 1 and " + MAX_SYMBOLS + " items",
                    "symbols 数量必须在 1 到 " + MAX_SYMBOLS + " 之间");
        }
        Map<String, InstrumentSpec> specs = new LinkedHashMap<>();
        for (String symbol : symbols) {
            InstrumentSpec spec = requireInstrumentSpec(feed, symbol);
            if (specs.putIfAbsent(spec.apiSymbol(), spec) != null) {
                throw validation("symbols contains duplicate: " + spec.apiSymbol(), "symbols 存在重复项：" + spec.apiSymbol());
            }
        }
        return new CryptoCheckpointResponse(currentCheckpoints(feed, specs.values()));
    }

    @Transactional
    public CryptoIngestResponse ingest(CryptoCandleBatchRequest request) {
        Feed feed = requireFeed(request == null ? null : request.venue(), request == null ? null : request.productType());
        List<CryptoCandleInput> candles = request == null ? null : request.candles();
        if (candles == null || candles.isEmpty() || candles.size() > MAX_BATCH_SIZE) {
            throw validation(
                    "candles must contain between 1 and " + MAX_BATCH_SIZE + " items",
                    "candles 数量必须在 1 到 " + MAX_BATCH_SIZE + " 之间");
        }

        Instant now = Instant.now();
        Set<String> uniqueKeys = new HashSet<>();
        List<ValidatedCandle> validated = new ArrayList<>(candles.size());
        Map<String, InstrumentSpec> specs = new LinkedHashMap<>();
        for (int index = 0; index < candles.size(); index++) {
            ValidatedCandle candle = validate(feed, candles.get(index), now, index);
            String key = candle.spec().apiSymbol() + "|" + candle.input().openTime();
            if (!uniqueKeys.add(key)) {
                throw validation(
                        "candles contains duplicate symbol/openTime: " + key,
                        "candles 存在重复的 symbol/openTime：" + key);
            }
            specs.put(candle.spec().apiSymbol(), candle.spec());
            validated.add(candle);
        }
        specs.values().forEach(spec -> ensureInstrument(feed, spec));

        int changed = 0;
        Map<InstrumentSpec, List<Instant>> changedOpenTimes = new HashMap<>();
        for (ValidatedCandle candle : validated) {
            if (upsertCandle(feed, candle, now)) {
                changed++;
                changedOpenTimes.computeIfAbsent(candle.spec(), ignored -> new ArrayList<>())
                        .add(candle.input().openTime());
                candleNotifyPublisher.publishAfterCommit(
                        candle.spec().instrumentId(), INTERVAL, candle.input().openTime());
            }
        }
        changedOpenTimes.forEach((spec, openTimes) ->
                candleRollupService.rollup(spec.instrumentId(), feed.venue(), openTimes));

        return new CryptoIngestResponse(
                candles.size(),
                changed,
                candles.size() - changed,
                currentCheckpoints(feed, specs.values()));
    }

    private ValidatedCandle validate(Feed feed, CryptoCandleInput input, Instant now, int index) {
        if (input == null) {
            throw validation("candles[" + index + "] is required", "candles[" + index + "] 不能为空");
        }
        InstrumentSpec spec = requireInstrumentSpec(feed, input.symbol());
        if (!INTERVAL.equals(input.interval())) {
            throw validation("candles[" + index + "].interval must be 5m", "candles[" + index + "].interval 必须为 5m");
        }
        if (input.openTime() == null || input.openTime().getEpochSecond() % 300 != 0) {
            throw validation(
                    "candles[" + index + "].openTime must be aligned to a UTC 5-minute boundary",
                    "candles[" + index + "].openTime 必须对齐 UTC 5 分钟边界");
        }
        if (input.openTime().plus(5, ChronoUnit.MINUTES).isAfter(now.plusSeconds(5))) {
            throw validation("candles[" + index + "] is not a closed 5m candle", "candles[" + index + "] 不是已收盘的 5m K 线");
        }
        requireDecimal(input.open(), "open", index, true);
        requireDecimal(input.high(), "high", index, true);
        requireDecimal(input.low(), "low", index, true);
        requireDecimal(input.close(), "close", index, true);
        requireDecimal(input.volume(), "volume", index, false);
        BigDecimal maxBody = input.open().max(input.close());
        BigDecimal minBody = input.open().min(input.close());
        if (input.high().compareTo(maxBody) < 0
                || input.low().compareTo(minBody) > 0
                || input.high().compareTo(input.low()) < 0) {
            throw validation("candles[" + index + "] has inconsistent OHLC values", "candles[" + index + "] 的 OHLC 值不一致");
        }
        String transport = input.transport() == null ? "" : input.transport().trim().toUpperCase(Locale.ROOT);
        if (!Set.of("REST", "WS").contains(transport)) {
            throw validation("candles[" + index + "].transport must be REST or WS", "candles[" + index + "].transport 必须为 REST 或 WS");
        }
        return new ValidatedCandle(input, spec, feed.venue() + "_" + feed.productType() + "_" + transport);
    }

    private void ensureInstrument(Feed feed, InstrumentSpec spec) {
        Instrument instrument = instrumentRepository.findByInstrumentId(spec.instrumentId()).orElse(null);
        if (instrument != null) {
            if (instrument.getAssetClass() != AssetClass.CRYPTO
                    || !feed.venue().equals(instrument.getVenue())
                    || !feed.productType().equals(instrument.getProductType())) {
                throw new ApiException(
                        ErrorCode.CONFLICT,
                        HttpStatus.CONFLICT,
                        "Existing instrument is incompatible: " + spec.instrumentId())
                        .withMessageZh("已有品种定义与之冲突：" + spec.instrumentId());
            }
            return;
        }
        Instant now = Instant.now();
        instrumentRepository.save(new Instrument(
                spec.instrumentId(),
                AssetClass.CRYPTO,
                feed.venue(),
                spec.databaseSymbol(),
                spec.databaseSymbol(),
                spec.baseCurrency(),
                spec.quoteCurrency(),
                feed.productType(),
                "ACTIVE",
                now,
                now));
    }

    private boolean upsertCandle(Feed feed, ValidatedCandle candle, Instant asOf) {
        CryptoCandleInput input = candle.input();
        Boolean changed = jdbcTemplate.query(
                UPSERT_CANDLE_SQL,
                statement -> {
                    statement.setString(1, candle.spec().instrumentId());
                    statement.setString(2, feed.venue());
                    statement.setString(3, INTERVAL);
                    statement.setTimestamp(4, Timestamp.from(input.openTime()));
                    statement.setBigDecimal(5, input.open());
                    statement.setBigDecimal(6, input.high());
                    statement.setBigDecimal(7, input.low());
                    statement.setBigDecimal(8, input.close());
                    statement.setBigDecimal(9, input.volume());
                    statement.setString(10, candle.source());
                    statement.setTimestamp(11, Timestamp.from(asOf));
                },
                (ResultSetExtractor<Boolean>) resultSet -> resultSet.next());
        return Boolean.TRUE.equals(changed);
    }

    private List<CryptoCheckpoint> currentCheckpoints(Feed feed, Iterable<InstrumentSpec> specs) {
        List<CryptoCheckpoint> result = new ArrayList<>();
        Instant now = Instant.now();
        Instant latestExpectedOpenTime = Instant.ofEpochSecond(
                        now.getEpochSecond() - Math.floorMod(now.getEpochSecond(), 300))
                .minus(5, ChronoUnit.MINUTES);
        Instant windowStart = latestExpectedOpenTime
                .minus(GAP_LOOKBACK_HOURS, ChronoUnit.HOURS)
                .plus(5, ChronoUnit.MINUTES);
        int expected = GAP_LOOKBACK_HOURS * 12;
        for (InstrumentSpec spec : specs) {
            Instant latest = candleRepository
                    .findFirstByInstrumentIdAndVenueAndBarIntervalOrderByOpenTimeDesc(
                            spec.instrumentId(), feed.venue(), INTERVAL)
                    .map(candle -> candle.getOpenTime())
                    .orElse(null);
            Integer actual = jdbcTemplate.queryForObject(
                    """
                    SELECT COUNT(*) FROM candles
                    WHERE instrument_id = ? AND venue = ? AND interval = ?
                      AND open_time >= ? AND open_time <= ?
                    """,
                    Integer.class,
                    spec.instrumentId(),
                    feed.venue(),
                    INTERVAL,
                    Timestamp.from(windowStart),
                    Timestamp.from(latestExpectedOpenTime));
            int missingBars = Math.max(0, expected - (actual == null ? 0 : actual));
            long lagSeconds = -1;
            if (latest != null) {
                lagSeconds = Math.max(
                        0,
                        Duration.between(latest.plus(5, ChronoUnit.MINUTES), now).toSeconds());
            }
            result.add(new CryptoCheckpoint(
                    spec.apiSymbol(),
                    spec.instrumentId(),
                    INTERVAL,
                    latest,
                    missingBars,
                    lagSeconds));
        }
        return result;
    }

    private static Feed requireFeed(String rawVenue, String rawProductType) {
        String venue = normalize(rawVenue);
        String productType = normalize(rawProductType);
        if (!Set.of("BINANCE", "OKX").contains(venue)) {
            throw validation("venue must be BINANCE or OKX", "venue 仅支持 BINANCE 或 OKX");
        }
        if (!Set.of("SPOT", "SWAP").contains(productType)) {
            throw validation("productType must be SPOT or SWAP", "productType 仅支持 SPOT 或 SWAP");
        }
        return new Feed(venue, productType);
    }

    private static InstrumentSpec requireInstrumentSpec(Feed feed, String rawSymbol) {
        String symbol = normalize(rawSymbol);
        if (feed.venue().equals("BINANCE")) {
            if (!BINANCE_SYMBOL.matcher(symbol).matches()) {
                throw validation("invalid BINANCE symbol: " + symbol, "BINANCE 交易对格式不合法：" + symbol);
            }
            String quote = QUOTES.stream().filter(symbol::endsWith).findFirst()
                    .filter(value -> symbol.length() > value.length())
                    .orElseThrow(() -> validation(
                            "unsupported BINANCE quote currency: " + symbol,
                            "不支持的 BINANCE 计价币种：" + symbol));
            String base = symbol.substring(0, symbol.length() - quote.length());
            String databaseSymbol = feed.productType().equals("SWAP") ? base + "-" + quote : symbol;
            return new InstrumentSpec(
                    symbol,
                    feed.venue() + ":" + feed.productType() + ":" + databaseSymbol,
                    databaseSymbol,
                    base,
                    quote);
        }
        if (!OKX_SYMBOL.matcher(symbol).matches()) {
            throw validation("invalid OKX symbol: " + symbol, "OKX 交易对格式不合法：" + symbol);
        }
        String[] parts = symbol.split("-");
        boolean swap = parts.length == 3 && "SWAP".equals(parts[2]);
        if ((feed.productType().equals("SWAP") && !swap)
                || (feed.productType().equals("SPOT") && (parts.length != 2 || swap))) {
            throw validation(
                    "OKX symbol does not match productType: " + symbol,
                    "OKX 交易对与 productType 不匹配：" + symbol);
        }
        return new InstrumentSpec(
                symbol,
                feed.venue() + ":" + feed.productType() + ":" + symbol,
                symbol,
                parts[0],
                parts[1]);
    }

    private static void requireDecimal(
            BigDecimal value, String field, int index, boolean strictlyPositive) {
        if (value == null
                || (strictlyPositive ? value.signum() <= 0 : value.signum() < 0)
                || value.scale() > 18
                || value.precision() - value.scale() > 18) {
            throw validation(
                    "candles[" + index + "]." + field + " is invalid",
                    "candles[" + index + "]." + field + " 取值非法");
        }
    }

    private static String normalize(String value) {
        return value == null ? "" : value.trim().toUpperCase(Locale.ROOT);
    }

    private static ApiException validation(String message, String messageZh) {
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message)
                .withMessageZh(messageZh);
    }

    private record Feed(String venue, String productType) {}

    private record InstrumentSpec(
            String apiSymbol,
            String instrumentId,
            String databaseSymbol,
            String baseCurrency,
            String quoteCurrency
    ) {}

    private record ValidatedCandle(CryptoCandleInput input, InstrumentSpec spec, String source) {}
}
