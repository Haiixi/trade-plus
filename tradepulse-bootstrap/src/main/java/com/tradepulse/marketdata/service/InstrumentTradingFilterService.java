package com.tradepulse.marketdata.service;

import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.function.Function;
import java.util.stream.Collectors;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.marketdata.adapter.CryptoExchangeInfoClient;
import com.tradepulse.marketdata.adapter.CryptoExchangeInfoClient.FetchedTradingFilter;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.repo.InstrumentTradingFilterRepository;

import lombok.extern.slf4j.Slf4j;

/**
 * 标的交易规则元数据刷新（需求 A08）。
 *
 * <p>数据源：Binance 现货 {@code /api/v3/exchangeInfo}、OKX 现货
 * {@code /api/v5/public/instruments?instType=SPOT}；解析由 {@link CryptoExchangeInfoClient}
 * 完成，本服务负责与库里「加密货币 + 现货」标的匹配后 upsert。
 *
 * <p>触发点：
 * <ol>
 *   <li>行情同步（{@code CryptoSyncService}）在标的 upsert 事务提交后调用
 *       {@link #ensureForInstrumentAfterCommit}：该标的还没有规则行时兜底刷新所在交易所；</li>
 *   <li>每天定时全量刷新一次（{@link #refreshDaily()}，UTC 03:20，可配置）。</li>
 * </ol>
 *
 * <p>安全口径：任何网络 / 超时 / 解析 / 落库失败都只记日志并跳过，绝不向调用方抛出；
 * 同一交易所 10 分钟内最多兜底刷新一次（成功失败都计数，避免故障时反复打交易所）。
 * 规则行写入在独立事务（REQUIRES_NEW）里执行：即使失败也不会污染调用方的行情同步事务。
 */
@Slf4j
@Service
public class InstrumentTradingFilterService {

    static final String SOURCE_BINANCE = "BINANCE_EXCHANGE_INFO";
    static final String SOURCE_OKX = "OKX_INSTRUMENTS";
    private static final Duration REFRESH_COOLDOWN = Duration.ofMinutes(10);
    private static final String PRODUCT_TYPE_SPOT = "SPOT";

    private final InstrumentRepository instrumentRepository;
    private final InstrumentTradingFilterRepository filterRepository;
    private final CryptoExchangeInfoClient exchangeInfoClient;
    private final TransactionTemplate requiresNewTx;

    /** 每个交易所最近一次兜底刷新尝试时间（单实例内存态；失败也记录，用于节流）。 */
    private final Map<String, Instant> lastAttemptAt = new java.util.concurrent.ConcurrentHashMap<>();
    private final Map<String, Object> venueLocks = new java.util.concurrent.ConcurrentHashMap<>();

    /** 每日全量刷新开关（测试上下文关闭，避免测试时访问外网）。 */
    @Value("${tradepulse.marketdata.trading-filter-refresh-enabled:true}")
    private boolean dailyRefreshEnabled = true;

    public InstrumentTradingFilterService(
            InstrumentRepository instrumentRepository,
            InstrumentTradingFilterRepository filterRepository,
            CryptoExchangeInfoClient exchangeInfoClient,
            PlatformTransactionManager transactionManager) {
        this.instrumentRepository = instrumentRepository;
        this.filterRepository = filterRepository;
        this.exchangeInfoClient = exchangeInfoClient;
        this.requiresNewTx = new TransactionTemplate(transactionManager);
        this.requiresNewTx.setPropagationBehavior(TransactionDefinition.PROPAGATION_REQUIRES_NEW);
    }

    /**
     * 单标的兜底（A08，供行情同步调用）：库里没有该标的规则行时，触发一次所在交易所的批量刷新。
     *
     * <p>调用方在行情同步事务里：这里注册 afterCommit，保证新标的已提交、批量刷新能查到它，
     * 同时刷新失败不影响同步事务。无活动事务时直接执行。
     */
    public void ensureForInstrumentAfterCommit(String instrumentId, String venue) {
        if (instrumentId == null || instrumentId.isBlank()) {
            return;
        }
        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
                @Override
                public void afterCommit() {
                    ensureForInstrument(instrumentId, venue);
                }
            });
        } else {
            ensureForInstrument(instrumentId, venue);
        }
    }

    /** 单标的兜底（同步口径，可独立调用）：已有规则行或 10 分钟内已尝试过则直接返回。 */
    public void ensureForInstrument(String instrumentId, String venue) {
        String normalizedVenue = normalizeVenue(venue);
        if (instrumentId == null || instrumentId.isBlank() || normalizedVenue == null) {
            return;
        }
        try {
            synchronized (lockFor(normalizedVenue)) {
                boolean exists = Boolean.TRUE.equals(
                        requiresNewTx.execute(status -> filterRepository.findByInstrumentId(instrumentId).isPresent()));
                if (exists) {
                    return;
                }
                if (withinCooldown(normalizedVenue)) {
                    return;
                }
                markAttempt(normalizedVenue);
                refreshVenueInternal(normalizedVenue);
            }
        } catch (RuntimeException ex) {
            // 兜底刷新永远不能影响调用方（行情同步）：只记日志
            log.warn("交易规则兜底刷新失败（已跳过）：instrumentId={}, venue={}, error={}",
                    instrumentId, venue, ex.getMessage());
        }
    }

    /**
     * 按交易所批量刷新：一次请求拿全量规则，与库里该交易所的加密现货标的匹配后 upsert。
     * 缺规则的标的不写行；失败只记日志并返回 0，不抛异常。
     */
    public int refreshVenue(String venue) {
        String normalizedVenue = normalizeVenue(venue);
        if (normalizedVenue == null) {
            return 0;
        }
        try {
            synchronized (lockFor(normalizedVenue)) {
                markAttempt(normalizedVenue);
                return refreshVenueInternal(normalizedVenue);
            }
        } catch (RuntimeException ex) {
            log.warn("交易规则批量刷新失败（已跳过）：venue={}, error={}", venue, ex.getMessage());
            return 0;
        }
    }

    /** 每日全量刷新（UTC 03:20）：两个交易所各自独立，任一失败不影响另一个。 */
    @Scheduled(
            cron = "${tradepulse.marketdata.trading-filter-refresh-cron:0 20 3 * * *}",
            zone = "UTC")
    public void refreshDaily() {
        if (!dailyRefreshEnabled) {
            return;
        }
        refreshVenue("BINANCE");
        refreshVenue("OKX");
    }

    // ---- 内部 ----

    private int refreshVenueInternal(String venue) {
        List<FetchedTradingFilter> fetched = new ArrayList<>();
        switch (venue) {
            case "BINANCE" -> {
                fetched.addAll(exchangeInfoClient.fetchBinanceSpotFilters());
                fetched.addAll(exchangeInfoClient.fetchBinanceFuturesFilters());
            }
            case "OKX" -> {
                fetched.addAll(exchangeInfoClient.fetchOkxSpotFilters());
                fetched.addAll(exchangeInfoClient.fetchOkxSwapFilters());
            }
            default -> {
                return 0;
            }
        }
        if (fetched.isEmpty()) {
            return 0;
        }
        Map<String, FetchedTradingFilter> byInstrumentId = fetched.stream()
                .collect(Collectors.toMap(
                        FetchedTradingFilter::instrumentId, Function.identity(), (left, right) -> right));
        String source = "BINANCE".equals(venue) ? SOURCE_BINANCE : SOURCE_OKX;

        Integer count = requiresNewTx.execute(status -> {
            // 只处理库里「加密货币 + 该交易所」且交易所返回了规则的标的（现货与永续都写）：缺规则的标的不写行
            List<Instrument> matched = instrumentRepository.findByAssetClassOrderBySymbolAsc(AssetClass.CRYPTO)
                    .stream()
                    .filter(instrument -> venue.equalsIgnoreCase(instrument.getVenue()))
                    .filter(instrument -> byInstrumentId.containsKey(instrument.getInstrumentId()))
                    .toList();
            Instant now = Instant.now();
            int written = 0;
            for (Instrument instrument : matched) {
                FetchedTradingFilter rule = byInstrumentId.get(instrument.getInstrumentId());
                filterRepository.upsert(
                        instrument.getInstrumentId(),
                        rule.minQty(),
                        rule.qtyStep(),
                        rule.minNotional(),
                        source,
                        now);
                // B14：同一份交易所元数据顺手回填 tick_size，区域缓冲/计划取价可用。
                if (rule.priceTick() != null && rule.priceTick().signum() > 0) {
                    instrument.setTickSize(rule.priceTick());
                    instrument.setUpdatedAt(now);
                    instrumentRepository.save(instrument);
                }
                written++;
            }
            return written;
        });
        int written = count == null ? 0 : count;
        log.info("交易规则刷新完成：venue={}, matched={}", venue, written);
        return written;
    }

    private boolean withinCooldown(String venue) {
        Instant last = lastAttemptAt.get(venue);
        return last != null && last.plus(REFRESH_COOLDOWN).isAfter(Instant.now());
    }

    private void markAttempt(String venue) {
        lastAttemptAt.put(venue, Instant.now());
    }

    private Object lockFor(String venue) {
        return venueLocks.computeIfAbsent(venue, ignored -> new Object());
    }

    private static String normalizeVenue(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String value = raw.trim().toUpperCase(Locale.ROOT);
        if ("BINANCE".equals(value) || "OKX".equals(value)) {
            return value;
        }
        return null;
    }
}
