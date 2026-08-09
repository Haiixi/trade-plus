package com.tradepulse.marketdata.ingest;

import java.util.List;

public record BinanceFuturesCheckpointResponse(List<BinanceFuturesCheckpoint> items) {}
