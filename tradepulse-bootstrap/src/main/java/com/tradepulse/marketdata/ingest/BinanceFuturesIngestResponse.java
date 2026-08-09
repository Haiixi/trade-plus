package com.tradepulse.marketdata.ingest;

import java.util.List;

public record BinanceFuturesIngestResponse(
        int received, int changed, int unchanged, List<BinanceFuturesCheckpoint> checkpoints
) {}
