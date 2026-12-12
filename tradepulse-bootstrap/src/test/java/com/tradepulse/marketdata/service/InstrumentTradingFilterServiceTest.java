package com.tradepulse.marketdata.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.util.List;
import java.util.Optional;

import org.junit.jupiter.api.Test;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionStatus;

import com.tradepulse.marketdata.adapter.CryptoExchangeInfoClient;
import com.tradepulse.marketdata.adapter.CryptoExchangeInfoClient.FetchedTradingFilter;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.repo.InstrumentTradingFilterRepository;

/**
 * 交易规则刷新服务（A08）：按交易所批量 upsert 只处理加密现货、失败不抛异常、
 * 10 分钟内不重复兜底刷新。仓储与交易所客户端均为 mock，不起 Spring、不联网。
 */
class InstrumentTradingFilterServiceTest {

    private final InstrumentRepository instrumentRepository = mock(InstrumentRepository.class);
    private final InstrumentTradingFilterRepository filterRepository =
            mock(InstrumentTradingFilterRepository.class);
    private final CryptoExchangeInfoClient client = mock(CryptoExchangeInfoClient.class);
    private final PlatformTransactionManager transactionManager = transactionManager();
    private final InstrumentTradingFilterService service = new InstrumentTradingFilterService(
            instrumentRepository, filterRepository, client, transactionManager);

    private static PlatformTransactionManager transactionManager() {
        PlatformTransactionManager manager = mock(PlatformTransactionManager.class);
        when(manager.getTransaction(any())).thenReturn(mock(TransactionStatus.class));
        return manager;
    }

    private static Instrument instrument(String instrumentId, String venue, String productType) {
        return new Instrument(
                instrumentId,
                AssetClass.CRYPTO,
                venue,
                instrumentId.substring(instrumentId.lastIndexOf(':') + 1),
                "测试标的",
                null,
                "USDT",
                productType,
                "ACTIVE",
                java.time.Instant.now(),
                java.time.Instant.now());
    }

    @Test
    void refreshVenueUpsertsCryptoSpotAndSwapOfThatVenue() {
        when(client.fetchBinanceSpotFilters()).thenReturn(List.of(
                new FetchedTradingFilter("BINANCE:SPOT:BTCUSDT",
                        new BigDecimal("0.00001"), new BigDecimal("0.00001"), new BigDecimal("5")),
                new FetchedTradingFilter("BINANCE:SPOT:ETHUSDT",
                        new BigDecimal("0.0001"), new BigDecimal("0.0001"), null),
                // 交易所返回了库里没有的标的：不写行
                new FetchedTradingFilter("BINANCE:SPOT:UNKNOWNUSDT",
                        BigDecimal.ONE, BigDecimal.ONE, null)));
        // B14：永续规则来自单独的接口，与现货一起写行
        when(client.fetchBinanceFuturesFilters()).thenReturn(List.of(
                new FetchedTradingFilter("BINANCE:SWAP:BTC-USDT",
                        BigDecimal.ONE, BigDecimal.ONE, null)));
        when(instrumentRepository.findByAssetClassOrderBySymbolAsc(AssetClass.CRYPTO))
                .thenReturn(List.of(
                        instrument("BINANCE:SPOT:BTCUSDT", "BINANCE", "SPOT"),
                        instrument("BINANCE:SPOT:ETHUSDT", "BINANCE", "SPOT"),
                        instrument("BINANCE:SWAP:BTC-USDT", "BINANCE", "SWAP"),
                        instrument("OKX:SPOT:BTC-USDT", "OKX", "SPOT")));

        int written = service.refreshVenue("BINANCE");

        assertThat(written).isEqualTo(3);
        verify(filterRepository).upsert(
                org.mockito.ArgumentMatchers.eq("BINANCE:SPOT:BTCUSDT"),
                org.mockito.ArgumentMatchers.eq(new BigDecimal("0.00001")),
                org.mockito.ArgumentMatchers.eq(new BigDecimal("0.00001")),
                org.mockito.ArgumentMatchers.eq(new BigDecimal("5")),
                org.mockito.ArgumentMatchers.eq(InstrumentTradingFilterService.SOURCE_BINANCE),
                any());
        verify(filterRepository).upsert(
                org.mockito.ArgumentMatchers.eq("BINANCE:SPOT:ETHUSDT"),
                org.mockito.ArgumentMatchers.eq(new BigDecimal("0.0001")),
                org.mockito.ArgumentMatchers.eq(new BigDecimal("0.0001")),
                org.mockito.ArgumentMatchers.isNull(),
                org.mockito.ArgumentMatchers.eq(InstrumentTradingFilterService.SOURCE_BINANCE),
                any());
        verify(filterRepository).upsert(
                org.mockito.ArgumentMatchers.eq("BINANCE:SWAP:BTC-USDT"),
                org.mockito.ArgumentMatchers.eq(BigDecimal.ONE),
                org.mockito.ArgumentMatchers.eq(BigDecimal.ONE),
                org.mockito.ArgumentMatchers.isNull(),
                org.mockito.ArgumentMatchers.eq(InstrumentTradingFilterService.SOURCE_BINANCE),
                any());
        verify(filterRepository, never()).upsert(
                org.mockito.ArgumentMatchers.eq("BINANCE:SPOT:UNKNOWNUSDT"),
                any(), any(), any(), anyString(), any());
        verify(filterRepository, never()).upsert(
                org.mockito.ArgumentMatchers.eq("OKX:SPOT:BTC-USDT"),
                any(), any(), any(), anyString(), any());
    }

    // —— B14：交易所元数据带回 priceTick 时顺手回填 instruments.tick_size ——

    @Test
    void refreshVenueBackfillsTickSizeWhenPriceTickPresent() {
        Instrument btc = instrument("BINANCE:SPOT:BTCUSDT", "BINANCE", "SPOT");
        when(client.fetchBinanceSpotFilters()).thenReturn(List.of(
                new FetchedTradingFilter("BINANCE:SPOT:BTCUSDT",
                        new BigDecimal("0.00001"), new BigDecimal("0.00001"),
                        new BigDecimal("5"), new BigDecimal("0.01"))));
        when(client.fetchBinanceFuturesFilters()).thenReturn(List.of());
        when(instrumentRepository.findByAssetClassOrderBySymbolAsc(AssetClass.CRYPTO))
                .thenReturn(List.of(btc));

        service.refreshVenue("BINANCE");

        assertThat(btc.getTickSize()).isEqualByComparingTo("0.01");
        verify(instrumentRepository).save(btc);
    }

    // —— B14：priceTick 缺失时不回填 tick_size ——

    @Test
    void refreshVenueLeavesTickSizeUntouchedWithoutPriceTick() {
        Instrument btc = instrument("BINANCE:SPOT:BTCUSDT", "BINANCE", "SPOT");
        when(client.fetchBinanceSpotFilters()).thenReturn(List.of(
                new FetchedTradingFilter("BINANCE:SPOT:BTCUSDT",
                        new BigDecimal("0.00001"), new BigDecimal("0.00001"), new BigDecimal("5"))));
        when(client.fetchBinanceFuturesFilters()).thenReturn(List.of());
        when(instrumentRepository.findByAssetClassOrderBySymbolAsc(AssetClass.CRYPTO))
                .thenReturn(List.of(btc));

        service.refreshVenue("BINANCE");

        assertThat(btc.getTickSize()).isNull();
        verify(instrumentRepository, never()).save(any());
    }

    @Test
    void refreshVenueSwallowsNetworkFailure() {
        when(client.fetchBinanceSpotFilters())
                .thenThrow(new org.springframework.web.client.ResourceAccessException("timeout"));

        int written = service.refreshVenue("BINANCE");

        assertThat(written).isZero();
        verify(instrumentRepository, never()).findByAssetClassOrderBySymbolAsc(any());
    }

    @Test
    void refreshVenueSwallowsDatabaseFailure() {
        when(client.fetchBinanceSpotFilters()).thenReturn(List.of(
                new FetchedTradingFilter("BINANCE:SPOT:BTCUSDT", BigDecimal.ONE, BigDecimal.ONE, null)));
        when(instrumentRepository.findByAssetClassOrderBySymbolAsc(AssetClass.CRYPTO))
                .thenReturn(List.of(instrument("BINANCE:SPOT:BTCUSDT", "BINANCE", "SPOT")));
        org.mockito.Mockito.doThrow(new org.springframework.dao.DataIntegrityViolationException("boom"))
                .when(filterRepository).upsert(any(), any(), any(), any(), any(), any());

        int written = service.refreshVenue("BINANCE");

        assertThat(written).isZero();
    }

    @Test
    void ensureForInstrument_runsOnceAndRespectsCooldown() {
        when(filterRepository.findByInstrumentId("BINANCE:SPOT:BTCUSDT")).thenReturn(Optional.empty());
        when(client.fetchBinanceSpotFilters()).thenReturn(List.of(
                new FetchedTradingFilter("BINANCE:SPOT:BTCUSDT", BigDecimal.ONE, BigDecimal.ONE, null)));
        when(instrumentRepository.findByAssetClassOrderBySymbolAsc(AssetClass.CRYPTO))
                .thenReturn(List.of(instrument("BINANCE:SPOT:BTCUSDT", "BINANCE", "SPOT")));

        service.ensureForInstrument("BINANCE:SPOT:BTCUSDT", "BINANCE");
        service.ensureForInstrument("BINANCE:SPOT:NEWUSDT", "BINANCE");

        // 第一次兜底刷新；第二次在 10 分钟冷却内：不再请求交易所
        verify(client, times(1)).fetchBinanceSpotFilters();
    }

    @Test
    void ensureForInstrument_skipsWhenRuleAlreadyExists() {
        when(filterRepository.findByInstrumentId("BINANCE:SPOT:BTCUSDT"))
                .thenReturn(Optional.of(new com.tradepulse.marketdata.domain.InstrumentTradingFilter(
                        "BINANCE:SPOT:BTCUSDT", BigDecimal.ONE, BigDecimal.ONE, null, "X",
                        java.time.Instant.now())));

        service.ensureForInstrument("BINANCE:SPOT:BTCUSDT", "BINANCE");

        verify(client, never()).fetchBinanceSpotFilters();
    }

    @Test
    void ensureForInstrument_neverThrowsWhenRefreshFails() {
        when(filterRepository.findByInstrumentId("BINANCE:SPOT:BTCUSDT")).thenReturn(Optional.empty());
        when(client.fetchBinanceSpotFilters()).thenThrow(new IllegalStateException("parse boom"));

        // 不抛异常（行情同步不能被兜底刷新阻断）
        service.ensureForInstrument("BINANCE:SPOT:BTCUSDT", "BINANCE");
    }
}
