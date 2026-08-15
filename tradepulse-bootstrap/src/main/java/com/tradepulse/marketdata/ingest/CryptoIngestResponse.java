package com.tradepulse.marketdata.ingest;

import java.util.List;

public record CryptoIngestResponse(
        int received, int changed, int unchanged, List<CryptoCheckpoint> checkpoints
) {}
