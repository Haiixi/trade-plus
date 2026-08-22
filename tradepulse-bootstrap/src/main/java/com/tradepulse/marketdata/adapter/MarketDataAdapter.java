package com.tradepulse.marketdata.adapter;

import java.util.List;

public interface MarketDataAdapter {

    CryptoVenue venue();

    /**
     * Fetch closed candles for {@code symbol}.
     *
     * @param productType SPOT or SWAP; Binance resolves it to the spot/futures kline endpoint
     */
    List<FetchedCandle> fetchCandles(String symbol, String interval, int limit, String productType);
}
