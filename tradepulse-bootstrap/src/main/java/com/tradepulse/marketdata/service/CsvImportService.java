package com.tradepulse.marketdata.service;

import java.io.IOException;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.multipart.MultipartFile;

import com.tradepulse.marketdata.adapter.CsvImportAdapter;
import com.tradepulse.marketdata.adapter.CsvImportAdapter.CsvRow;
import com.tradepulse.marketdata.adapter.CsvImportAdapter.ParsedCsv;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Category;
import com.tradepulse.marketdata.domain.CategoryScope;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.domain.InstrumentCategory;
import com.tradepulse.marketdata.dto.response.CsvImportResponse;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.CategoryRepository;
import com.tradepulse.marketdata.repo.InstrumentCategoryRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.CandleNotifyPublisher;
import com.tradepulse.marketdata.support.Intervals;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class CsvImportService {

    private static final List<String> INSTRUMENT_HEADERS =
            List.of(
                    "instrument_id",
                    "asset_class",
                    "venue",
                    "symbol",
                    "name",
                    "base_currency",
                    "quote_currency",
                    "product_type",
                    "status");

    private static final List<String> CANDLE_HEADERS =
            List.of(
                    "instrument_id",
                    "venue",
                    "interval",
                    "open_time",
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                    "source",
                    "as_of");

    private static final List<String> CATEGORY_HEADERS =
            List.of(
                    "category_id",
                    "scope",
                    "asset_class",
                    "name",
                    "slug",
                    "description",
                    "sort_order");

    private static final List<String> MEMBERSHIP_HEADERS =
            List.of("category_id", "instrument_id", "source");

    private final CsvImportAdapter csvImportAdapter;
    private final InstrumentRepository instrumentRepository;
    private final CandleRepository candleRepository;
    private final CandleNotifyPublisher candleNotifyPublisher;
    private final CategoryRepository categoryRepository;
    private final InstrumentCategoryRepository instrumentCategoryRepository;

    @Transactional
    public CsvImportResponse importCsv(
            MultipartFile instruments,
            MultipartFile candles,
            MultipartFile categories,
            MultipartFile memberships) {
        boolean hasInstruments = present(instruments);
        boolean hasCandles = present(candles);
        boolean hasCategories = present(categories);
        boolean hasMemberships = present(memberships);

        if (!hasInstruments && !hasCandles && !hasCategories && !hasMemberships) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "at least one of instruments, candles, categories, memberships is required")
                    .withMessageZh("至少上传 instruments、candles、categories、memberships 中的一个文件");
        }

        int instrumentsUpserted = 0;
        int candlesUpserted = 0;
        int categoriesUpserted = 0;
        int membershipsUpserted = 0;

        if (hasInstruments) {
            instrumentsUpserted = importInstruments(parse(instruments, "instruments", INSTRUMENT_HEADERS));
        }
        if (hasCategories) {
            categoriesUpserted = importCategories(parse(categories, "categories", CATEGORY_HEADERS));
        }
        if (hasCandles) {
            candlesUpserted = importCandles(parse(candles, "candles", CANDLE_HEADERS));
        }
        if (hasMemberships) {
            membershipsUpserted =
                    importMemberships(parse(memberships, "memberships", MEMBERSHIP_HEADERS));
        }

        return new CsvImportResponse(
                instrumentsUpserted, candlesUpserted, categoriesUpserted, membershipsUpserted);
    }

    private ParsedCsv parse(MultipartFile file, String label, List<String> headers) {
        try {
            return csvImportAdapter.parse(file.getInputStream(), label, headers);
        } catch (IOException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    label + ": failed to read CSV (" + ex.getMessage() + ")")
                    .withMessageZh(label + "：CSV 读取失败（" + ex.getMessage() + "）");
        }
    }

    private int importInstruments(ParsedCsv csv) {
        Instant now = Instant.now();
        int count = 0;
        for (CsvRow row : csv.rows()) {
            String instrumentId = row.require("instrument_id", csv.fileLabel());
            AssetClass assetClass = parseAssetClass(row, csv.fileLabel());
            String venue = row.require("venue", csv.fileLabel());
            String symbol = row.require("symbol", csv.fileLabel());
            String name = row.require("name", csv.fileLabel());
            String baseCurrency = blankToNull(row.get("base_currency"));
            String quoteCurrency = blankToNull(row.get("quote_currency"));
            String productType = row.require("product_type", csv.fileLabel());
            String status = row.require("status", csv.fileLabel());

            Instrument instrument =
                    instrumentRepository
                            .findByInstrumentId(instrumentId)
                            .orElseGet(
                                    () ->
                                            new Instrument(
                                                    instrumentId,
                                                    assetClass,
                                                    venue,
                                                    symbol,
                                                    name,
                                                    baseCurrency,
                                                    quoteCurrency,
                                                    productType,
                                                    status,
                                                    now,
                                                    now));
            instrument.setAssetClass(assetClass);
            instrument.setVenue(venue);
            instrument.setSymbol(symbol);
            instrument.setName(name);
            instrument.setBaseCurrency(baseCurrency);
            instrument.setQuoteCurrency(quoteCurrency);
            instrument.setProductType(productType);
            instrument.setStatus(status);
            instrument.setUpdatedAt(now);
            instrumentRepository.save(instrument);
            count++;
        }
        return count;
    }

    private int importCandles(ParsedCsv csv) {
        Instant now = Instant.now();
        int count = 0;
        for (CsvRow row : csv.rows()) {
            String instrumentId = row.require("instrument_id", csv.fileLabel());
            String venue = row.require("venue", csv.fileLabel());
            String interval = row.require("interval", csv.fileLabel());
            try {
                Intervals.requireSupported(interval);
            } catch (ApiException ex) {
                throw validation(
                        csv.fileLabel(),
                        row.lineNumber(),
                        ex.getMessage(),
                        ex.getMessageZh() != null ? ex.getMessageZh() : ex.getMessage());
            }

            Instant openTime = parseInstant(row, "open_time", csv.fileLabel());
            BigDecimal open = parseDecimal(row, "open", csv.fileLabel());
            BigDecimal high = parseDecimal(row, "high", csv.fileLabel());
            BigDecimal low = parseDecimal(row, "low", csv.fileLabel());
            BigDecimal close = parseDecimal(row, "close", csv.fileLabel());
            BigDecimal volume = parseDecimal(row, "volume", csv.fileLabel());
            String source = row.require("source", csv.fileLabel());
            Instant asOf = parseInstant(row, "as_of", csv.fileLabel());

            if (!instrumentRepository.existsByInstrumentId(instrumentId)) {
                throw validation(
                        csv.fileLabel(),
                        row.lineNumber(),
                        "instrument not found: " + instrumentId,
                        "品种不存在：" + instrumentId);
            }

            Candle candle =
                    candleRepository
                            .findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
                                    instrumentId, venue, interval, openTime)
                            .orElseGet(
                                    () ->
                                            new Candle(
                                                    instrumentId,
                                                    venue,
                                                    interval,
                                                    openTime,
                                                    open,
                                                    high,
                                                    low,
                                                    close,
                                                    volume,
                                                    source,
                                                    asOf,
                                                    now));
            candle.setOpen(open);
            candle.setHigh(high);
            candle.setLow(low);
            candle.setClose(close);
            candle.setVolume(volume);
            candle.setSource(source);
            candle.setAsOf(asOf);
            candleRepository.save(candle);
            candleNotifyPublisher.publishAfterCommit(instrumentId, interval, openTime);
            count++;
        }
        return count;
    }

    private int importCategories(ParsedCsv csv) {
        Instant now = Instant.now();
        int count = 0;
        for (CsvRow row : csv.rows()) {
            String categoryId = row.require("category_id", csv.fileLabel());
            CategoryScope scope = parseScope(row, csv.fileLabel());
            if (scope != CategoryScope.SYSTEM) {
                throw validation(
                        csv.fileLabel(),
                        row.lineNumber(),
                        "P1 CSV import only supports SYSTEM categories",
                        "CSV 导入暂只支持 SYSTEM 类别");
            }
            AssetClass assetClass = parseAssetClass(row, csv.fileLabel());
            String name = row.require("name", csv.fileLabel());
            String slug = row.require("slug", csv.fileLabel());
            final String description = row.get("description") == null ? "" : row.get("description");
            int sortOrder = parseInt(row, "sort_order", csv.fileLabel(), 0);

            Category category =
                    categoryRepository
                            .findByCategoryId(categoryId)
                            .orElseGet(
                                    () ->
                                            new Category(
                                                    categoryId,
                                                    CategoryScope.SYSTEM,
                                                    assetClass,
                                                    null,
                                                    name,
                                                    slug,
                                                    description,
                                                    sortOrder,
                                                    now,
                                                    now));
            category.setScope(CategoryScope.SYSTEM);
            category.setAssetClass(assetClass);
            category.setOwnerUserId(null);
            category.setName(name);
            category.setSlug(slug);
            category.setDescription(description);
            category.setSortOrder(sortOrder);
            category.setUpdatedAt(now);
            categoryRepository.save(category);
            count++;
        }
        return count;
    }

    private int importMemberships(ParsedCsv csv) {
        Instant now = Instant.now();
        int count = 0;
        for (CsvRow row : csv.rows()) {
            String categoryId = row.require("category_id", csv.fileLabel());
            String instrumentId = row.require("instrument_id", csv.fileLabel());
            String source = row.require("source", csv.fileLabel());

            Category category =
                    categoryRepository
                            .findByCategoryId(categoryId)
                            .orElseThrow(
                                    () ->
                                            validation(
                                                    csv.fileLabel(),
                                                    row.lineNumber(),
                                                    "category not found: " + categoryId,
                                                    "类别不存在：" + categoryId));
            Instrument instrument =
                    instrumentRepository
                            .findByInstrumentId(instrumentId)
                            .orElseThrow(
                                    () ->
                                            validation(
                                                    csv.fileLabel(),
                                                    row.lineNumber(),
                                                    "instrument not found: " + instrumentId,
                                                    "品种不存在：" + instrumentId));
            if (category.getAssetClass() != instrument.getAssetClass()) {
                throw validation(
                        csv.fileLabel(),
                        row.lineNumber(),
                        "assetClass mismatch between category and instrument",
                        "类别与品种的资产类别不一致");
            }

            InstrumentCategory membership =
                    instrumentCategoryRepository
                            .findByCategoryIdAndInstrumentId(categoryId, instrumentId)
                            .orElseGet(
                                    () ->
                                            new InstrumentCategory(
                                                    categoryId, instrumentId, source, now));
            membership.setSource(source);
            instrumentCategoryRepository.save(membership);
            count++;
        }
        return count;
    }

    private static boolean present(MultipartFile file) {
        return file != null && !file.isEmpty();
    }

    private static String blankToNull(String value) {
        return value == null || value.isBlank() ? null : value;
    }

    private static AssetClass parseAssetClass(CsvRow row, String fileLabel) {
        String raw = row.require("asset_class", fileLabel);
        try {
            return AssetClass.valueOf(raw);
        } catch (IllegalArgumentException ex) {
            throw validation(fileLabel, row.lineNumber(), "invalid asset_class: " + raw, "asset_class 取值非法：" + raw);
        }
    }

    private static CategoryScope parseScope(CsvRow row, String fileLabel) {
        String raw = row.require("scope", fileLabel);
        try {
            return CategoryScope.valueOf(raw);
        } catch (IllegalArgumentException ex) {
            throw validation(fileLabel, row.lineNumber(), "invalid scope: " + raw, "scope 取值非法：" + raw);
        }
    }

    private static Instant parseInstant(CsvRow row, String column, String fileLabel) {
        String raw = row.require(column, fileLabel);
        try {
            return Instant.parse(raw);
        } catch (Exception ex) {
            throw validation(fileLabel, row.lineNumber(), "invalid " + column + ": " + raw, column + " 取值非法：" + raw);
        }
    }

    private static BigDecimal parseDecimal(CsvRow row, String column, String fileLabel) {
        String raw = row.require(column, fileLabel);
        try {
            return new BigDecimal(raw);
        } catch (NumberFormatException ex) {
            throw validation(fileLabel, row.lineNumber(), "invalid " + column + ": " + raw, column + " 取值非法：" + raw);
        }
    }

    private static int parseInt(CsvRow row, String column, String fileLabel, int defaultValue) {
        String raw = row.get(column);
        if (raw == null || raw.isBlank()) {
            return defaultValue;
        }
        try {
            return Integer.parseInt(raw);
        } catch (NumberFormatException ex) {
            throw validation(fileLabel, row.lineNumber(), "invalid " + column + ": " + raw, column + " 取值非法：" + raw);
        }
    }

    private static ApiException validation(
            String fileLabel, int lineNumber, String reason, String reasonZh) {
        return new ApiException(
                ErrorCode.VALIDATION_ERROR,
                HttpStatus.BAD_REQUEST,
                fileLabel + " line " + lineNumber + ": " + reason)
                .withMessageZh(fileLabel + " 第 " + lineNumber + " 行：" + reasonZh);
    }
}
