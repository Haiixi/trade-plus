package com.tradepulse.marketdata.dto.response;

public record CsvImportResponse(
        int instrumentsUpserted,
        int candlesUpserted,
        int categoriesUpserted,
        int membershipsUpserted) {}
