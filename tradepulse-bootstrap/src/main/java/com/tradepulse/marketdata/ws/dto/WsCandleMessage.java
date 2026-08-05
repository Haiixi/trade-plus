package com.tradepulse.marketdata.ws.dto;

import com.tradepulse.marketdata.dto.response.CandleResponse;

public record WsCandleMessage(String type, CandleResponse payload) {
    public static WsCandleMessage candle(CandleResponse payload) {
        return new WsCandleMessage("candle", payload);
    }
}
