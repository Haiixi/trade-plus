package com.tradepulse.marketdata.support;

import java.util.List;
import java.util.Locale;

import com.tradepulse.marketdata.adapter.CryptoVenue;

public final class CryptoSymbols {

    private static final List<String> QUOTE_SUFFIXES = List.of("USDT", "USDC", "BUSD", "BTC", "ETH", "BNB");

    private CryptoSymbols() {}

    public static String normalize(CryptoVenue venue, String symbol) {
        if (symbol == null || symbol.isBlank()) {
            return symbol;
        }
        return venue == CryptoVenue.OKX ? normalizeForOkx(symbol) : normalizeForBinance(symbol);
    }

    public static String normalizeForBinance(String symbol) {
        return symbol.replace("-", "").toUpperCase(Locale.ROOT);
    }

    public static String normalizeForOkx(String symbol) {
        String upper = symbol.toUpperCase(Locale.ROOT);
        if (upper.contains("-")) {
            return upper;
        }
        for (String quote : QUOTE_SUFFIXES) {
            if (upper.endsWith(quote) && upper.length() > quote.length()) {
                return upper.substring(0, upper.length() - quote.length()) + "-" + quote;
            }
        }
        return upper;
    }

    public static String[] parseBaseQuote(CryptoVenue venue, String normalizedSymbol) {
        if (venue == CryptoVenue.OKX) {
            int dash = normalizedSymbol.indexOf('-');
            if (dash > 0) {
                return new String[] {
                    normalizedSymbol.substring(0, dash), normalizedSymbol.substring(dash + 1)
                };
            }
        }
        for (String quote : QUOTE_SUFFIXES) {
            if (normalizedSymbol.endsWith(quote) && normalizedSymbol.length() > quote.length()) {
                return new String[] {
                    normalizedSymbol.substring(0, normalizedSymbol.length() - quote.length()), quote
                };
            }
        }
        return new String[] {normalizedSymbol, null};
    }

    public static String instrumentId(CryptoVenue venue, String normalizedSymbol) {
        return venue.name() + ":SPOT:" + normalizedSymbol;
    }
}
