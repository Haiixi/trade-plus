package com.tradepulse.alert.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.util.Optional;

import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.mockito.Mockito;

import com.tradepulse.alert.domain.AlertChannel;
import com.tradepulse.alert.dto.request.ChannelRequest;
import com.tradepulse.alert.repo.AlertChannelRepository;
import com.tradepulse.alert.repo.AlertRuleRepository;
import com.tradepulse.alert.support.AlertChannelKinds;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

/** 渠道类型校验：仅两类飞书可新增/携带；WECOM_GROUP 提示已下线；EMAIL / SMS / 未知类型一律 400；大小写与空格归一化。 */
class AlertConfigServiceKindTest {

    private final AlertChannelRepository channelRepository = mock(AlertChannelRepository.class);
    private final AlertConfigService service = new AlertConfigService(
            channelRepository, mock(AlertRuleRepository.class), mock(AlertChannelCrypto.class));

    @Test
    void createChannel_acceptsFeishuKinds_andNormalizes() {
        when(channelRepository.save(any(AlertChannel.class)))
                .thenAnswer(invocation -> invocation.getArgument(0));

        for (String raw : new String[] {"FEISHU_WEBHOOK", " feishu_app "}) {
            AlertChannel saved = service.createChannel(1L, new ChannelRequest(raw, "渠道", "{}", null));
            assertThat(saved.getKind()).isEqualTo(raw.trim().toUpperCase());
        }
    }

    /** 企业微信已下线：新增（含大小写/空格变体）直接 400 且文案含「企业微信已下线」。 */
    @Test
    void createChannel_rejectsRetiredWecomKinds() {
        for (String raw : new String[] {"WECOM_GROUP", " wecom_group ", " Wecom_Group"}) {
            assertThatThrownBy(() ->
                    service.createChannel(1L, new ChannelRequest(raw, "渠道", "{}", null)))
                    .isInstanceOfSatisfying(ApiException.class, ex -> {
                        assertThat(ex.getCode()).isEqualTo(ErrorCode.VALIDATION_ERROR);
                        assertThat(ex.getHttpStatus().value()).isEqualTo(400);
                        assertThat(ex.getMessage()).isEqualTo(AlertChannelKinds.WECOM_RETIRED_MESSAGE);
                        assertThat(ex.getMessage()).contains("企业微信已下线");
                    });
        }
    }

    @Test
    void createChannel_rejectsLegacyAndUnknownKinds() {
        for (String kind : new String[] {"EMAIL", "SMS", "WECHAT_MP"}) {
            assertThatThrownBy(() ->
                    service.createChannel(1L, new ChannelRequest(kind, "渠道", "{}", null)))
                    .isInstanceOfSatisfying(ApiException.class, ex -> {
                        assertThat(ex.getCode()).isEqualTo(ErrorCode.VALIDATION_ERROR);
                        assertThat(ex.getHttpStatus().value()).isEqualTo(400);
                        assertThat(ex.getMessage())
                                .isEqualTo(AlertChannelKinds.UNSUPPORTED_KIND_MESSAGE);
                    });
        }
    }

    /** PATCH 带已下线的 kind（企业微信）直接 400，渠道不被改动。 */
    @Test
    void updateChannel_withRetiredKind_rejected() {
        AlertChannel existing =
                AlertChannel.of(1L, "FEISHU_WEBHOOK", "原名称", "config");
        when(channelRepository.findByPublicIdAndUserId(existing.getPublicId(), 1L))
                .thenReturn(Optional.of(existing));

        assertThatThrownBy(() -> service.updateChannel(1L, existing.getPublicId().toString(),
                new ChannelRequest("WECOM_GROUP", "新名称", null, null)))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.VALIDATION_ERROR);
                    assertThat(ex.getMessage()).isEqualTo(AlertChannelKinds.WECOM_RETIRED_MESSAGE);
                });
        assertThat(existing.getName()).isEqualTo("原名称");
        Mockito.verify(channelRepository, Mockito.never()).save(any(AlertChannel.class));
    }

    /** PATCH 带不支持的 kind 直接 400，渠道不被改动。 */
    @Test
    void updateChannel_withLegacyKind_rejected() {
        AlertChannel existing =
                AlertChannel.of(1L, "FEISHU_WEBHOOK", "原名称", "config");
        when(channelRepository.findByPublicIdAndUserId(existing.getPublicId(), 1L))
                .thenReturn(Optional.of(existing));

        assertThatThrownBy(() -> service.updateChannel(1L, existing.getPublicId().toString(),
                new ChannelRequest("SMS", "新名称", null, null)))
                .isInstanceOfSatisfying(ApiException.class, ex -> {
                    assertThat(ex.getCode()).isEqualTo(ErrorCode.VALIDATION_ERROR);
                    assertThat(ex.getMessage()).isEqualTo(AlertChannelKinds.UNSUPPORTED_KIND_MESSAGE);
                });
        assertThat(existing.getName()).isEqualTo("原名称");
        Mockito.verify(channelRepository, Mockito.never()).save(any(AlertChannel.class));
    }

    /** PATCH 带支持的 kind 不报错、也不修改渠道 kind（kind 本就不可改）。 */
    @Test
    void updateChannel_withSupportedKind_keepsExistingKind() {
        AlertChannel existing =
                AlertChannel.of(1L, "FEISHU_WEBHOOK", "原名称", "config");
        when(channelRepository.findByPublicIdAndUserId(existing.getPublicId(), 1L))
                .thenReturn(Optional.of(existing));
        when(channelRepository.save(any(AlertChannel.class)))
                .thenAnswer(invocation -> invocation.getArgument(0));

        service.updateChannel(1L, existing.getPublicId().toString(),
                new ChannelRequest("FEISHU_APP", "新名称", null, null));

        ArgumentCaptor<AlertChannel> captor = ArgumentCaptor.forClass(AlertChannel.class);
        Mockito.verify(channelRepository).save(captor.capture());
        assertThat(captor.getValue().getKind()).isEqualTo("FEISHU_WEBHOOK");
        assertThat(captor.getValue().getName()).isEqualTo("新名称");
    }

    /** PATCH 不带 kind 时现有行为不变：改名与启停仍可用。 */
    @Test
    void updateChannel_withoutKind_stillWorks() {
        AlertChannel existing =
                AlertChannel.of(1L, "FEISHU_WEBHOOK", "原名称", "config");
        when(channelRepository.findByPublicIdAndUserId(existing.getPublicId(), 1L))
                .thenReturn(Optional.of(existing));
        when(channelRepository.save(any(AlertChannel.class)))
                .thenAnswer(invocation -> invocation.getArgument(0));

        service.updateChannel(1L, existing.getPublicId().toString(),
                new ChannelRequest(null, "新名称", null, false));

        ArgumentCaptor<AlertChannel> captor = ArgumentCaptor.forClass(AlertChannel.class);
        Mockito.verify(channelRepository).save(captor.capture());
        assertThat(captor.getValue().getKind()).isEqualTo("FEISHU_WEBHOOK");
        assertThat(captor.getValue().getName()).isEqualTo("新名称");
        assertThat(captor.getValue().isEnabled()).isFalse();
    }
}
