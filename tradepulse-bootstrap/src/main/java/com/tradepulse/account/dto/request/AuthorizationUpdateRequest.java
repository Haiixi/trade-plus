package com.tradepulse.account.dto.request;

/**
 * 更新 / 录入交易所授权请求（需求 §3.6）：apiKey / apiSecret 必填，
 * passphrase 按交易所（DEEPCOIN、OKX、OKX_DEMO 必填，BINANCE 不需要）。
 */
public record AuthorizationUpdateRequest(String apiKey, String apiSecret, String passphrase, String network) {}
