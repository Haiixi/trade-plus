package com.tradepulse.marketdata.support;

import org.springframework.http.HttpStatus;

import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

/** Shared A-share symbol helpers for unofficial quote providers. */
public final class CnSymbolCodes {

    private CnSymbolCodes() {}

    public record Parsed(String code, String market) {}

    public static Parsed parse(String symbol) {
        if (symbol == null || symbol.length() < 8) {
            throw validation("unsupported CN symbol", "不支持的 A 股代码格式（示例：600000.SH）");
        }
        int dot = symbol.indexOf('.');
        if (dot != 6) {
            throw validation("unsupported CN symbol", "不支持的 A 股代码格式（示例：600000.SH）");
        }
        String code = symbol.substring(0, 6);
        String market = symbol.substring(dot + 1).toUpperCase();
        if (!code.chars().allMatch(Character::isDigit)) {
            throw validation("unsupported CN symbol", "不支持的 A 股代码格式（示例：600000.SH）");
        }
        if (!market.equals("SH") && !market.equals("SZ") && !market.equals("BJ")) {
            throw validation("unsupported CN market", "不支持的 A 股市场（仅支持 SH / SZ / BJ）");
        }
        return new Parsed(code, market);
    }

    /** Sina style: {@code sh600000}. */
    public static String sinaProviderCode(String symbol) {
        Parsed p = parse(symbol);
        return switch (p.market()) {
            case "SH" -> "sh" + p.code();
            case "SZ" -> "sz" + p.code();
            case "BJ" -> "bj" + p.code();
            default -> throw validation("unsupported CN market", "不支持的 A 股市场（仅支持 SH / SZ / BJ）");
        };
    }

    /** East Money {@code secid}: SH=1.XXXXXX, SZ/BJ=0.XXXXXX. */
    public static String eastMoneySecId(String symbol) {
        Parsed p = parse(symbol);
        String prefix = "SH".equals(p.market()) ? "1." : "0.";
        return prefix + p.code();
    }

    private static ApiException validation(String message, String messageZh) {
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message)
                .withMessageZh(messageZh);
    }
}
