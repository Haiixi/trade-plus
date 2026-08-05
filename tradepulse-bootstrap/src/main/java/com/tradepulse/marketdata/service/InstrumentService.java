package com.tradepulse.marketdata.service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.List;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.domain.InstrumentCategory;
import com.tradepulse.marketdata.dto.response.CategorySummaryResponse;
import com.tradepulse.marketdata.dto.response.InstrumentResponse;
import com.tradepulse.marketdata.dto.response.PageResponse;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.CategoryRepository;
import com.tradepulse.marketdata.repo.InstrumentCategoryRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.MoneyFormats;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class InstrumentService {

    private final InstrumentRepository instrumentRepository;
    private final CandleRepository candleRepository;
    private final InstrumentCategoryRepository instrumentCategoryRepository;
    private final CategoryRepository categoryRepository;

    @Transactional(readOnly = true)
    public PageResponse<InstrumentResponse> list(
            AssetClass assetClass, String q, String categoryId, int page, int size) {
        int safePage = Math.max(page, 0);
        int safeSize = Math.min(Math.max(size, 1), 200);
        Page<Instrument> result =
                instrumentRepository.search(
                        assetClass, blankToNull(q), blankToNull(categoryId), PageRequest.of(safePage, safeSize));
        List<InstrumentResponse> items =
                result.getContent().stream().map(this::toListItem).toList();
        return new PageResponse<>(items, safePage, safeSize, result.getTotalElements());
    }

    @Transactional(readOnly = true)
    public InstrumentResponse get(String instrumentId) {
        Instrument instrument =
                instrumentRepository
                        .findByInstrumentId(instrumentId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Instrument not found"));
        return toDetail(instrument);
    }

    private InstrumentResponse toListItem(Instrument instrument) {
        return toResponse(instrument, List.of());
    }

    private InstrumentResponse toDetail(Instrument instrument) {
        List<CategorySummaryResponse> categories =
                instrumentCategoryRepository.findByInstrumentId(instrument.getInstrumentId()).stream()
                        .map(InstrumentCategory::getCategoryId)
                        .map(categoryRepository::findByCategoryId)
                        .flatMap(java.util.Optional::stream)
                        .map(CategorySummaryResponse::from)
                        .toList();
        return toResponse(instrument, categories);
    }

    private InstrumentResponse toResponse(Instrument instrument, List<CategorySummaryResponse> categories) {
        Candle latest =
                candleRepository
                        .findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
                                instrument.getInstrumentId(), "1d")
                        .orElse(null);
        String lastPrice = null;
        String changePct = null;
        String volume = null;
        if (latest != null) {
            lastPrice = MoneyFormats.toPlain(latest.getClose());
            volume = MoneyFormats.toPlain(latest.getVolume());
            changePct = computeChangePct(latest);
        }
        return InstrumentResponse.of(
                instrument,
                lastPrice,
                changePct,
                volume,
                latest != null ? latest.getAsOf() : null,
                categories);
    }

    private static String computeChangePct(Candle latest) {
        if (latest.getOpen() == null || latest.getOpen().signum() == 0) {
            return null;
        }
        BigDecimal pct =
                latest.getClose()
                        .subtract(latest.getOpen())
                        .multiply(BigDecimal.valueOf(100))
                        .divide(latest.getOpen(), 4, RoundingMode.HALF_UP);
        return MoneyFormats.toPlain(pct);
    }

    private static String blankToNull(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        return value.trim();
    }
}
