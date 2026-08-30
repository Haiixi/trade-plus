package com.tradepulse.marketdata.service;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.marketdata.adapter.EastMoneyCnTrendAdapter;
import com.tradepulse.marketdata.adapter.EastMoneyCnTrendAdapter.FetchedTrend;
import com.tradepulse.marketdata.adapter.EastMoneyCnTrendAdapter.TrendPoint;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.dto.response.CnTrendPointResponse;
import com.tradepulse.marketdata.dto.response.CnTrendResponse;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.MoneyFormats;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class CnTrendService {

    private static final String VENUE = "CN";
    private static final String SOURCE = "EASTMONEY_TREND";

    private final EastMoneyCnTrendAdapter eastMoneyCnTrendAdapter;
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
                                                "Instrument not found"));
        if (instrument.getAssetClass() != AssetClass.CN_STOCK || !VENUE.equals(instrument.getVenue())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "instrumentId must be a CN A-share instrument");
        }

        int days = ndays == null ? 1 : ndays;
        FetchedTrend trend = eastMoneyCnTrendAdapter.fetchTrend(instrument.getSymbol(), days);
        if (trend.points().isEmpty()) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "CN trend returned no points");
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
                SOURCE,
                trend.preClose() == null ? null : MoneyFormats.toPlain(trend.preClose()),
                Instant.now().toString(),
                points);
    }
}
