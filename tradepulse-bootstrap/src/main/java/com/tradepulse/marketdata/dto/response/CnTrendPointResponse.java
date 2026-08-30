package com.tradepulse.marketdata.dto.response;

public record CnTrendPointResponse(
        String time, String price, String avgPrice, String volume) {}
