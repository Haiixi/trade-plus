package com.tradepulse.marketdata.ws.dto;

public record WsClientMessage(String action, String instrumentId, String interval) {
}
