package com.tradepulse.marketdata.ingest;

import java.util.List;

public record CryptoCheckpointRequest(String venue, String productType, List<String> symbols) {}
