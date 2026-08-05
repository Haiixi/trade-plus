package com.tradepulse.marketdata.adapter;

import java.util.List;

public interface MarketDataAdapter {

    CryptoVenue venue();

    List<FetchedCandle> fetchCandles(String symbol, String interval, int limit);
}
