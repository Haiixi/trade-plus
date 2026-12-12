package com.tradepulse.marketdata;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

import com.tradepulse.marketdata.adapter.CryptoExchangeInfoClient;
import com.tradepulse.marketdata.adapter.CryptoExchangeInfoClient.FetchedTradingFilter;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.domain.InstrumentTradingFilter;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.repo.InstrumentTradingFilterRepository;
import com.tradepulse.marketdata.service.InstrumentTradingFilterService;

/**
 * 交易规则落库（A08，Testcontainers）：按交易所刷新后规则行正确 upsert、只处理加密现货、
 * 拉取失败不抛异常不影响调用方。交易所客户端 mock，不联网。
 */
@SpringBootTest
class InstrumentTradingFilterServiceIntegrationTest {

    @Autowired
    private InstrumentTradingFilterService service;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private InstrumentTradingFilterRepository filterRepository;

    @MockitoBean
    private CryptoExchangeInfoClient exchangeInfoClient;

    private String newInstrument(String venue, String productType) {
        String suffix = UUID.randomUUID().toString().substring(0, 8).toUpperCase();
        String symbol = "TFT" + suffix;
        String instrumentId = venue + ":" + productType + ":" + symbol;
        Instant now = Instant.now();
        instrumentRepository.save(new Instrument(
                instrumentId, AssetClass.CRYPTO, venue, symbol, "规则测试", null, "USDT",
                productType, "ACTIVE", now, now));
        return instrumentId;
    }

    @Test
    void refreshBinance_upsertsRulesAfterInsertAndUpdate() {
        String spotId = newInstrument("BINANCE", "SPOT");
        String swapId = newInstrument("BINANCE", "SWAP");

        when(exchangeInfoClient.fetchBinanceSpotFilters()).thenReturn(List.of(
                new FetchedTradingFilter(spotId,
                        new BigDecimal("0.00001"), new BigDecimal("0.00001"), new BigDecimal("5"))));
        // B14：永续规则来自单独的接口，SWAP 标的同样写行并回填 tick_size
        when(exchangeInfoClient.fetchBinanceFuturesFilters()).thenReturn(List.of(
                new FetchedTradingFilter(swapId,
                        BigDecimal.ONE, BigDecimal.ONE, null, new BigDecimal("0.1"))));

        int written = service.refreshVenue("BINANCE");

        assertThat(written).isGreaterThanOrEqualTo(2);
        InstrumentTradingFilter saved = filterRepository.findByInstrumentId(spotId).orElseThrow();
        assertThat(saved.getMinQty()).isEqualByComparingTo("0.00001");
        assertThat(saved.getQtyStep()).isEqualByComparingTo("0.00001");
        assertThat(saved.getMinNotional()).isEqualByComparingTo("5");
        assertThat(saved.getSource()).isEqualTo("BINANCE_EXCHANGE_INFO");
        // SWAP 标的也写行；其 tick_size 由同一份交易所元数据回填
        InstrumentTradingFilter swapSaved = filterRepository.findByInstrumentId(swapId).orElseThrow();
        assertThat(swapSaved.getMinQty()).isEqualByComparingTo("1");
        assertThat(swapSaved.getQtyStep()).isEqualByComparingTo("1");
        assertThat(swapSaved.getMinNotional()).isNull();
        assertThat(swapSaved.getSource()).isEqualTo("BINANCE_EXCHANGE_INFO");
        Instrument swapInstrument = instrumentRepository.findByInstrumentId(swapId).orElseThrow();
        assertThat(swapInstrument.getTickSize()).isEqualByComparingTo("0.1");

        // 再次刷新：upsert 更新同一行（不重复插入）
        when(exchangeInfoClient.fetchBinanceSpotFilters()).thenReturn(List.of(
                new FetchedTradingFilter(spotId,
                        new BigDecimal("0.001"), new BigDecimal("0.001"), null)));
        service.refreshVenue("BINANCE");

        InstrumentTradingFilter updated = filterRepository.findByInstrumentId(spotId).orElseThrow();
        assertThat(updated.getId()).isEqualTo(saved.getId());
        assertThat(updated.getMinQty()).isEqualByComparingTo("0.001");
        assertThat(updated.getMinNotional()).isNull();
    }

    @Test
    void refreshOkx_upsertsSpotWithoutMinNotional() {
        String spotId = newInstrument("OKX", "SPOT");

        when(exchangeInfoClient.fetchOkxSpotFilters()).thenReturn(List.of(
                new FetchedTradingFilter(spotId,
                        new BigDecimal("0.00001"), new BigDecimal("0.00000001"), null)));

        service.refreshVenue("OKX");

        InstrumentTradingFilter saved = filterRepository.findByInstrumentId(spotId).orElseThrow();
        assertThat(saved.getSource()).isEqualTo("OKX_INSTRUMENTS");
        assertThat(saved.getMinNotional()).isNull();
    }

    @Test
    void refreshFailure_doesNotThrow() {
        when(exchangeInfoClient.fetchBinanceSpotFilters())
                .thenThrow(new IllegalStateException("network down"));

        int written = service.refreshVenue("BINANCE");

        assertThat(written).isZero();
    }
}
