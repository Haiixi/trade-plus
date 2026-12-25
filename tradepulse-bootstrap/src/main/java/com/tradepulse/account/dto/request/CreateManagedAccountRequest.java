package com.tradepulse.account.dto.request;

import jakarta.validation.constraints.Size;

/**
 * 新建账户请求（需求 §4.1 三步流程：类别 → 模式 → 信息）。
 *
 * <ul>
 *   <li>category：OWN / CRYPTO / A_SHARE，必填；A_SHARE 暂未开放</li>
 *   <li>mode：PAPER / LIVE，缺省 PAPER；自有账户固定模拟</li>
 *   <li>assetClass：OWN 必填（CN_STOCK / CRYPTO）；CRYPTO 固定为 CRYPTO</li>
 *   <li>venue：CRYPTO 必填（BINANCE / OKX / OKX_DEMO / DEEPCOIN）；其它类别必须为空</li>
 *   <li>network：仅实盘，缺省 MAINNET</li>
 *   <li>authorization / connectionPublicId：实盘必填其一（新录密钥或复用已有连接）</li>
 *   <li>feeRate：可选，账户每边手续费率（十进制字符串，0 ≤ feeRate &lt; 1，最多 8 位小数）</li>
 * </ul>
 */
public record CreateManagedAccountRequest(
        String category,
        String mode,
        String assetClass,
        @Size(max = 64) String name,
        String cash,
        String venue,
        @Size(max = 500) String notes,
        String network,
        AuthorizationKeys authorization,
        String connectionPublicId,
        String feeRate) {

    /** 交易所授权三项（AES-GCM 加密存储，永不回显）。 */
    public record AuthorizationKeys(String apiKey, String apiSecret, String passphrase) {}
}
