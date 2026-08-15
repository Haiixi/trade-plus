package com.tradepulse.marketdata.ingest;

import java.util.List;

public record CryptoCandleBatchRequest(
        String venue, String productType, List<CryptoCandleInput> candles
) {}
