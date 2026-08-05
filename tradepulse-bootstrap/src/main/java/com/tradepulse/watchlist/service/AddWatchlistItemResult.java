package com.tradepulse.watchlist.service;

import com.tradepulse.watchlist.dto.response.WatchlistItemResponse;

public record AddWatchlistItemResult(boolean created, WatchlistItemResponse item) {}
