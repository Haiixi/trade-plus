package com.tradepulse.marketdata.ingest;

import java.util.List;

public record BinanceFuturesCandleBatchRequest(List<BinanceFuturesCandleInput> candles) {}
