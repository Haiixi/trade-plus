package com.tradepulse.alert.service;

import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.alert.domain.AlertChannel;
import com.tradepulse.alert.repo.AlertChannelRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 存量渠道配置迁移（设计 §8）：应用启动后一次性把不带密文标记的明文配置加密入库。
 *
 * <p>幂等：已带 {@code enc:v1:} 标记的行跳过，重复执行无副作用。
 * 日志只记录条数，不输出任何配置内容；单条失败记录错误并继续处理其余渠道。
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class AlertChannelConfigMigrator {

    private final AlertChannelRepository channelRepository;
    private final AlertChannelCrypto channelCrypto;

    @EventListener(ApplicationReadyEvent.class)
    @Transactional
    public void encryptPlaintextConfigs() {
        int migrated = 0;
        int failed = 0;
        for (AlertChannel channel : channelRepository.findAll()) {
            String stored = channel.getConfig();
            if (stored == null || stored.isBlank() || channelCrypto.isSealed(stored)) {
                continue;
            }
            try {
                channel.setConfig(channelCrypto.seal(stored));
                channelRepository.save(channel);
                migrated++;
            } catch (RuntimeException ex) {
                failed++;
                log.warn("存量渠道配置加密失败：publicId={}，kind={}（跳过该渠道，日志不包含配置内容）",
                        channel.getPublicId(), channel.getKind());
            }
        }
        if (migrated > 0 || failed > 0) {
            log.info("存量渠道配置加密完成：加密 {} 条，失败 {} 条", migrated, failed);
        }
    }
}
