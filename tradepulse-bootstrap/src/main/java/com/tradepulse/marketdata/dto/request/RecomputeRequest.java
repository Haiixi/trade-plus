package com.tradepulse.marketdata.dto.request;

import java.util.List;

import com.tradepulse.marketdata.domain.AssetClass;

public record RecomputeRequest(
        AssetClass assetClass,
        List<String> instrumentIds,
        List<String> intervals,
        List<String> indicators
) {}
