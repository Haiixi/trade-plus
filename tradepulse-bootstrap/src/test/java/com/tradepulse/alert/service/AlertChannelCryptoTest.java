package com.tradepulse.alert.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.util.List;
import java.util.Optional;

import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import com.tradepulse.alert.domain.AlertChannel;
import com.tradepulse.alert.dto.request.ChannelRequest;
import com.tradepulse.alert.repo.AlertChannelRepository;
import com.tradepulse.alert.repo.AlertRuleRepository;
import com.tradepulse.exchange.crypto.SecretCrypto;
import com.tradepulse.exchange.crypto.SecretCrypto.CryptoException;

/** 渠道配置加密：入库即密文、读取解密、存量明文兼容与启动迁移幂等（设计 §8）。 */
class AlertChannelCryptoTest {

    private static final String TEST_KEY = "tradepulse-dev-aes-key-32bytes!!";
    private static final String PLAIN_CONFIG =
            "{\"webhookUrl\":\"https://open.feishu.cn/open-apis/bot/v2/hook/abc123\",\"secret\":\"app-secret-xyz\"}";

    private final SecretCrypto secretCrypto = new SecretCrypto(TEST_KEY);
    private final AlertChannelCrypto crypto = new AlertChannelCrypto(secretCrypto);

    @Test
    void seal_addsPrefixAndHidesPlaintext_roundtrip() {
        String sealed = crypto.seal(PLAIN_CONFIG);

        assertThat(sealed).startsWith(AlertChannelCrypto.PREFIX);
        assertThat(sealed).doesNotContain("hook/abc123").doesNotContain("app-secret-xyz");
        assertThat(crypto.isSealed(sealed)).isTrue();
        assertThat(crypto.openForUse(sealed)).isEqualTo(PLAIN_CONFIG);
    }

    @Test
    void isSealed_recognizesPrefixOnly() {
        assertThat(crypto.isSealed(AlertChannelCrypto.PREFIX + "whatever")).isTrue();
        assertThat(crypto.isSealed(PLAIN_CONFIG)).isFalse();
        assertThat(crypto.isSealed(null)).isFalse();
        assertThat(crypto.isSealed("")).isFalse();
    }

    @Test
    void openForUse_returnsLegacyPlaintextAsIs() {
        assertThat(crypto.openForUse(PLAIN_CONFIG)).isEqualTo(PLAIN_CONFIG);
        assertThat(crypto.openForUse(null)).isNull();
    }

    @Test
    void openForUse_tamperedSealed_throws() {
        String sealed = crypto.seal("secret-value");
        String tampered = AlertChannelCrypto.PREFIX
                + sealed.substring(AlertChannelCrypto.PREFIX.length(), sealed.length() - 2) + "AA";

        assertThatThrownBy(() -> crypto.openForUse(tampered)).isInstanceOf(CryptoException.class);
    }

    /** 新建渠道：实体里的 config 带标记且不含明文，解密后与原始 JSON 完全一致。 */
    @Test
    void createChannel_storesSealedConfig() {
        AlertChannelRepository channelRepository = mock(AlertChannelRepository.class);
        AlertConfigService service =
                new AlertConfigService(channelRepository, mock(AlertRuleRepository.class), crypto);
        when(channelRepository.save(any(AlertChannel.class)))
                .thenAnswer(invocation -> invocation.getArgument(0));

        service.createChannel(1L, new ChannelRequest("FEISHU_WEBHOOK", "飞书群", PLAIN_CONFIG, null));

        ArgumentCaptor<AlertChannel> captor = ArgumentCaptor.forClass(AlertChannel.class);
        verify(channelRepository).save(captor.capture());
        String stored = captor.getValue().getConfig();
        assertThat(stored).startsWith(AlertChannelCrypto.PREFIX);
        assertThat(stored).doesNotContain("hook/abc123").doesNotContain("app-secret-xyz");
        assertThat(crypto.openForUse(stored)).isEqualTo(PLAIN_CONFIG);
    }

    /** 更新渠道配置：同样落密文。 */
    @Test
    void updateChannel_storesSealedConfig() {
        AlertChannelRepository channelRepository = mock(AlertChannelRepository.class);
        AlertConfigService service =
                new AlertConfigService(channelRepository, mock(AlertRuleRepository.class), crypto);
        AlertChannel existing =
                AlertChannel.of(1L, "FEISHU_WEBHOOK", "飞书群", crypto.seal(PLAIN_CONFIG));
        when(channelRepository.findByPublicIdAndUserId(existing.getPublicId(), 1L))
                .thenReturn(Optional.of(existing));
        when(channelRepository.save(any(AlertChannel.class)))
                .thenAnswer(invocation -> invocation.getArgument(0));

        String newConfig = "{\"webhookUrl\":\"https://open.feishu.cn/open-apis/bot/v2/hook/new456\"}";
        service.updateChannel(1L, existing.getPublicId().toString(),
                new ChannelRequest(null, null, newConfig, null));

        assertThat(existing.getConfig()).startsWith(AlertChannelCrypto.PREFIX);
        assertThat(existing.getConfig()).doesNotContain("hook/new456");
        assertThat(crypto.openForUse(existing.getConfig())).isEqualTo(newConfig);
    }

    /** 启动迁移：只有存量明文行被加密；已加密行不动；再跑一次不再改动（幂等）。 */
    @Test
    void migrator_encryptsPlaintextOnce_only() {
        AlertChannelRepository channelRepository = mock(AlertChannelRepository.class);
        AlertChannelConfigMigrator migrator = new AlertChannelConfigMigrator(channelRepository, crypto);
        AlertChannel legacy = AlertChannel.of(1L, "FEISHU_WEBHOOK", "存量明文", PLAIN_CONFIG);
        String sealedValue = crypto.seal(PLAIN_CONFIG);
        AlertChannel alreadySealed =
                AlertChannel.of(1L, "FEISHU_WEBHOOK", "已加密", sealedValue);
        when(channelRepository.findAll()).thenReturn(List.of(legacy, alreadySealed));

        migrator.encryptPlaintextConfigs();
        migrator.encryptPlaintextConfigs();

        assertThat(crypto.isSealed(legacy.getConfig())).isTrue();
        assertThat(legacy.getConfig()).doesNotContain("hook/abc123");
        assertThat(crypto.openForUse(legacy.getConfig())).isEqualTo(PLAIN_CONFIG);
        assertThat(alreadySealed.getConfig()).isEqualTo(sealedValue);
        // 只在第一轮保存过一次，第二轮无新增写入
        verify(channelRepository, times(1)).save(any(AlertChannel.class));
    }

    /** 迁移单条失败不中断：继续处理其余渠道。 */
    @Test
    void migrator_continuesWhenSingleRowFails() {
        AlertChannelRepository channelRepository = mock(AlertChannelRepository.class);
        String goodConfig = "{\"webhookUrl\":\"https://open.feishu.cn/open-apis/bot/v2/hook/good789\"}";
        AlertChannelCrypto partialCrypto = mock(AlertChannelCrypto.class);
        when(partialCrypto.isSealed(any())).thenReturn(false);
        when(partialCrypto.seal(PLAIN_CONFIG)).thenThrow(new CryptoException("boom", null));
        when(partialCrypto.seal(goodConfig)).thenReturn(AlertChannelCrypto.PREFIX + "sealed-good");
        AlertChannelConfigMigrator migrator = new AlertChannelConfigMigrator(channelRepository, partialCrypto);
        AlertChannel failing = AlertChannel.of(1L, "FEISHU_WEBHOOK", "坏的", PLAIN_CONFIG);
        AlertChannel good = AlertChannel.of(2L, "FEISHU_WEBHOOK", "好的", goodConfig);
        when(channelRepository.findAll()).thenReturn(List.of(failing, good));

        migrator.encryptPlaintextConfigs();

        // 失败行保持明文原样，其余行正常加密
        assertThat(failing.getConfig()).isEqualTo(PLAIN_CONFIG);
        assertThat(good.getConfig()).isEqualTo(AlertChannelCrypto.PREFIX + "sealed-good");
    }
}
