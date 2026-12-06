package com.tradepulse.marketdata.ingest;

import java.math.BigDecimal;
import java.sql.Timestamp;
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
public class BinanceFuturesIngestService {

    private static final String INTERVAL = "5m";
    private static final int MAX_BATCH_SIZE = 500;
    private static final Map<String, ContractSpec> CONTRACTS = contracts();
    private static final String UPSERT_CANDLE_SQL =
            """
            INSERT INTO candles (
                instrument_id, venue, interval, open_time, open, high, low, close,
                volume, source, as_of
            ) VALUES (?, 'BINANCE', ?, ?, ?, ?, ?, ?, ?, ?, ?)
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

    public BinanceFuturesCheckpointResponse checkpoints() {
        return new BinanceFuturesCheckpointResponse(currentCheckpoints());
    }

    @Transactional
    public BinanceFuturesIngestResponse ingest(BinanceFuturesCandleBatchRequest request) {
        List<BinanceFuturesCandleInput> candles = request == null ? null : request.candles();
        if (candles == null || candles.isEmpty() || candles.size() > MAX_BATCH_SIZE) {
            throw validation(
                    "candles must contain between 1 and " + MAX_BATCH_SIZE + " items",
                    "candles 数量必须在 1 到 " + MAX_BATCH_SIZE + " 之间");
        }

        Instant now = Instant.now();
        Set<String> uniqueKeys = new HashSet<>();
        List<ValidatedCandle> validated = new ArrayList<>(candles.size());
        for (int index = 0; index < candles.size(); index++) {
            ValidatedCandle candle = validate(candles.get(index), now, index);
            String key = candle.contract().apiSymbol() + "|" + candle.input().openTime();
            if (!uniqueKeys.add(key)) {
                throw validation(
                        "candles contains duplicate symbol/openTime: " + key,
                        "candles 存在重复的 symbol/openTime：" + key);
            }
            validated.add(candle);
        }

        validated.stream().map(ValidatedCandle::contract).distinct().forEach(this::ensureInstrument);

        int changed = 0;
        Map<ContractSpec, List<Instant>> changedOpenTimes = new HashMap<>();
        for (ValidatedCandle candle : validated) {
            if (upsertCandle(candle, now)) {
                changed++;
                changedOpenTimes
                        .computeIfAbsent(candle.contract(), ignored -> new ArrayList<>())
                        .add(candle.input().openTime());
                candleNotifyPublisher.publishAfterCommit(
                        candle.contract().instrumentId(), INTERVAL, candle.input().openTime());
            }
        }
        changedOpenTimes.forEach(
                (contract, openTimes) -> candleRollupService.rollup(contract.instrumentId(), openTimes));

        return new BinanceFuturesIngestResponse(
                candles.size(), changed, candles.size() - changed, currentCheckpoints());
    }

    private ValidatedCandle validate(BinanceFuturesCandleInput input, Instant now, int index) {
        if (input == null) {
            throw validation("candles[" + index + "] is required", "candles[" + index + "] 不能为空");
        }
        String symbol = input.symbol() == null ? "" : input.symbol().trim().toUpperCase(Locale.ROOT);
        ContractSpec contract = CONTRACTS.get(symbol);
        if (contract == null) {
            throw validation("candles[" + index + "].symbol is not allowed", "candles[" + index + "].symbol 不在支持列表中");
        }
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
        if (input.high().compareTo(maxBody) < 0 || input.low().compareTo(minBody) > 0
                || input.high().compareTo(input.low()) < 0) {
            throw validation("candles[" + index + "] has inconsistent OHLC values", "candles[" + index + "] 的 OHLC 值不一致");
        }

        String transport = input.transport() == null
                ? ""
                : input.transport().trim().toUpperCase(Locale.ROOT);
        if (!Set.of("REST", "WS").contains(transport)) {
            throw validation("candles[" + index + "].transport must be REST or WS", "candles[" + index + "].transport 必须为 REST 或 WS");
        }
        return new ValidatedCandle(input, contract, "BINANCE_FUTURES_" + transport);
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

    private void ensureInstrument(ContractSpec contract) {
        Instrument instrument = instrumentRepository.findByInstrumentId(contract.instrumentId()).orElse(null);
        if (instrument != null) {
            if (instrument.getAssetClass() != AssetClass.CRYPTO
                    || !"BINANCE".equals(instrument.getVenue())
                    || !"SWAP".equals(instrument.getProductType())) {
                throw new ApiException(
                        ErrorCode.CONFLICT,
                        HttpStatus.CONFLICT,
                        "Existing instrument is incompatible: " + contract.instrumentId())
                        .withMessageZh("已有品种定义与之冲突：" + contract.instrumentId());
            }
            return;
        }

        Instant now = Instant.now();
        instrumentRepository.save(new Instrument(
                contract.instrumentId(),
                AssetClass.CRYPTO,
                "BINANCE",
                contract.databaseSymbol(),
                contract.name(),
                contract.baseCurrency(),
                "USDT",
                "SWAP",
                "ACTIVE",
                now,
                now));
    }

    private boolean upsertCandle(ValidatedCandle candle, Instant asOf) {
        BinanceFuturesCandleInput input = candle.input();
        Boolean changed = jdbcTemplate.query(
                UPSERT_CANDLE_SQL,
                statement -> {
                    statement.setString(1, candle.contract().instrumentId());
                    statement.setString(2, INTERVAL);
                    statement.setTimestamp(3, Timestamp.from(input.openTime()));
                    statement.setBigDecimal(4, input.open());
                    statement.setBigDecimal(5, input.high());
                    statement.setBigDecimal(6, input.low());
                    statement.setBigDecimal(7, input.close());
                    statement.setBigDecimal(8, input.volume());
                    statement.setString(9, candle.source());
                    statement.setTimestamp(10, Timestamp.from(asOf));
                },
                (ResultSetExtractor<Boolean>) resultSet -> resultSet.next());
        return Boolean.TRUE.equals(changed);
    }

    private List<BinanceFuturesCheckpoint> currentCheckpoints() {
        List<BinanceFuturesCheckpoint> result = new ArrayList<>(CONTRACTS.size());
        for (ContractSpec contract : CONTRACTS.values()) {
            Instant latest = candleRepository
                    .findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
                            contract.instrumentId(), INTERVAL)
                    .map(candle -> candle.getOpenTime())
                    .orElse(null);
            result.add(new BinanceFuturesCheckpoint(
                    contract.apiSymbol(), contract.instrumentId(), INTERVAL, latest));
        }
        return result;
    }

    private static Map<String, ContractSpec> contracts() {
        Map<String, ContractSpec> contracts = new LinkedHashMap<>();
        contracts.put(
                "BTCUSDT",
                new ContractSpec(
                        "BTCUSDT", "BINANCE:SWAP:BTC-USDT", "BTC-USDT", "Bitcoin / USDT Perpetual", "BTC"));
        contracts.put(
                "ETHUSDT",
                new ContractSpec(
                        "ETHUSDT", "BINANCE:SWAP:ETH-USDT", "ETH-USDT", "Ethereum / USDT Perpetual", "ETH"));
        return Map.copyOf(contracts);
    }

    private static ApiException validation(String message, String messageZh) {
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message)
                .withMessageZh(messageZh);
    }

    private record ContractSpec(
            String apiSymbol,
            String instrumentId,
            String databaseSymbol,
            String name,
            String baseCurrency
    ) {}

    private record ValidatedCandle(
            BinanceFuturesCandleInput input, ContractSpec contract, String source
    ) {}
}
