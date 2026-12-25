package com.tradepulse.marketdata.service;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.marketdata.adapter.EastMoneyCnTrendAdapter;
import com.tradepulse.marketdata.adapter.EastMoneyCnTrendAdapter.FetchedTrend;
import com.tradepulse.marketdata.adapter.EastMoneyCnTrendAdapter.TrendPoint;
import com.tradepulse.marketdata.adapter.SinaCnTrendAdapter;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.dto.response.CnTrendPointResponse;
import com.tradepulse.marketdata.dto.response.CnTrendResponse;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.MoneyFormats;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

@Slf4j
@Service
@RequiredArgsConstructor
public class CnTrendService {

    private static final String VENUE = "CN";
    private static final String SOURCE_EASTMONEY = "EASTMONEY_TREND";
    private static final String SOURCE_SINA = "SINA_TREND";

    private final EastMoneyCnTrendAdapter eastMoneyCnTrendAdapter;
    private final SinaCnTrendAdapter sinaCnTrendAdapter;
    private final InstrumentRepository instrumentRepository;

    public CnTrendResponse getTrend(String instrumentId, Integer ndays) {
        Instrument instrument =
                instrumentRepository
                        .findByInstrumentId(instrumentId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Instrument not found")
                                                .withMessageZh("品种不存在"));
        if (instrument.getAssetClass() != AssetClass.CN_STOCK || !VENUE.equals(instrument.getVenue())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "instrumentId must be a CN A-share instrument")
                    .withMessageZh("instrumentId 必须是 A 股品种");
        }

        int days = ndays == null ? 1 : ndays;
        String source = SOURCE_EASTMONEY;
        FetchedTrend trend;
        try {
            trend = eastMoneyCnTrendAdapter.fetchTrend(instrument.getSymbol(), days);
        } catch (ApiException ex) {
            log.warn(
                    "East Money trend failed for {}, falling back to Sina: {}",
                    instrument.getSymbol(),
                    ex.getMessage());
            source = SOURCE_SINA;
            trend = sinaCnTrendAdapter.fetchTrend(instrument.getSymbol(), days);
        }
        if (trend.points().isEmpty()) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "CN trend returned no points")
                    .withMessageZh("A股分时数据未返回任何数据点");
        }

        List<CnTrendPointResponse> points = new ArrayList<>(trend.points().size());
        for (TrendPoint p : trend.points()) {
            points.add(
                    new CnTrendPointResponse(
                            p.time().toString(),
                            MoneyFormats.toPlain(p.price()),
                            p.avgPrice() == null ? null : MoneyFormats.toPlain(p.avgPrice()),
                            MoneyFormats.toPlain(p.volume())));
        }
        return new CnTrendResponse(
                instrumentId,
                source,
                trend.preClose() == null ? null : MoneyFormats.toPlain(trend.preClose()),
                Instant.now().toString(),
                points);
    }
}
