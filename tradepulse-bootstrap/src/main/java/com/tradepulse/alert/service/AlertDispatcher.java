package com.tradepulse.alert.service;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import com.tradepulse.alert.domain.AlertChannel;
import com.tradepulse.alert.domain.AlertEvent;
import com.tradepulse.alert.support.AlertChannelKinds;

import lombok.extern.slf4j.Slf4j;

/** 出站分发：限流、重试与结果汇总（设计 §8）。 */
@Service
@Slf4j
public class AlertDispatcher {

    /** 单渠道最多尝试次数（需求 §3.4 A7）；退避 1s / 3s / 9s，之后维持 9s 上限。 */
    private static final int MAX_ATTEMPTS = 5;

    /** 外发总开关关闭时的站内结果说明（R30 F-72：测试配置默认关闭，零外网）。 */
    public static final String OUTBOUND_DISABLED_NOTE =
            "告警外发已禁用（tradepulse.alerts.outbound-enabled=false），仅站内信";

    private final FeishuWebhookClient feishuClient;
    private final FeishuAppClient feishuAppClient;
    private final ChartSnapshotService chartSnapshotService;
    private final OutboundRateLimiter rateLimiter;
    private final AlertChannelCrypto channelCrypto;
    private final boolean outboundEnabled;

    public AlertDispatcher(
            FeishuWebhookClient feishuClient,
            FeishuAppClient feishuAppClient,
            ChartSnapshotService chartSnapshotService,
            OutboundRateLimiter rateLimiter,
            AlertChannelCrypto channelCrypto,
            @Value("${tradepulse.alerts.outbound-enabled:true}") boolean outboundEnabled) {
        this.feishuClient = feishuClient;
        this.feishuAppClient = feishuAppClient;
        this.chartSnapshotService = chartSnapshotService;
        this.rateLimiter = rateLimiter;
        this.channelCrypto = channelCrypto;
        this.outboundEnabled = outboundEnabled;
    }

    public record Result(String status, int attempts, String note) {
    }

    public Result dispatch(AlertEvent event, List<AlertChannel> channels) {
        if (!outboundEnabled) {
            // 外发总开关关闭：不进入渠道循环、不重试、不 sleep、不解密配置。
            return new Result("INBOX_ONLY", 0, OUTBOUND_DISABLED_NOTE);
        }
        if (channels == null || channels.isEmpty()) {
            return new Result("INBOX_ONLY", 0, "无外部渠道，仅站内信");
        }
        String text = "【" + event.getLevel() + "】" + event.getTitle() + "\n" + event.getBody();
        List<String> failures = new ArrayList<>();
        List<String> skippedRetired = new ArrayList<>();
        int attempts = 0;
        boolean anyOk = false;
        boolean anyAttempt = false;

        for (AlertChannel channel : channels) {
            if (!channel.isEnabled()) {
                continue;
            }
            String kind = channel.getKind();
            // 已下线渠道（企业微信）：安全忽略，不计失败、不消耗 attempts，避免存量行把事件拖成 FAILED / PARTIAL
            if (AlertChannelKinds.isRetired(kind)) {
                skippedRetired.add(channel.getName());
                continue;
            }
            // 兜底：EMAIL / SMS 等存量行仍可能被规则选中或被测试发送，这里明确失败而不是抛错
            if (!AlertChannelKinds.isSupported(kind)) {
                failures.add(channel.getName() + ": 渠道类型 " + kind + " "
                        + AlertChannelKinds.DELIVERY_UNSUPPORTED_MESSAGE);
                continue;
            }
            boolean feishuApp = "FEISHU_APP".equals(kind);
            anyAttempt = true;
            // 库里存的是密文（或兼容期的存量明文），投递前解密；解密失败按渠道失败处理
            String config;
            try {
                config = channelCrypto.openForUse(channel.getConfig());
            } catch (RuntimeException ex) {
                failures.add(channel.getName() + ": 渠道配置无法解密");
                continue;
            }
            boolean sent = false;
            for (int attempt = 1; attempt <= MAX_ATTEMPTS && !sent; attempt++) {
                attempts++;
                waitForPermit();
                String error;
                if (feishuApp) {
                    String imageKey = snapshotKey(config, event.getPayload());
                    error = feishuAppClient.sendCard(config, text, imageKey);
                } else {
                    error = feishuClient.sendText(config, text);
                }
                if (error == null) {
                    sent = true;
                    anyOk = true;
                } else if (attempt < MAX_ATTEMPTS) {
                    sleep(FeishuWebhookClient.backoff(attempt));
                } else {
                    failures.add(channel.getName() + ": " + error);
                }
            }
        }

        String retiredNote = retiredNote(skippedRetired);
        if (!anyAttempt && failures.isEmpty()) {
            return new Result("INBOX_ONLY", 0, retiredNote.isEmpty()
                    ? "无启用的外部渠道"
                    : "无启用的外部渠道；" + retiredNote);
        }
        if (anyOk && failures.isEmpty()) {
            return new Result("SENT", attempts, retiredNote.isEmpty()
                    ? "已送达"
                    : "已送达；" + retiredNote);
        }
        if (anyOk) {
            return new Result("PARTIAL", attempts, String.join("; ", failures));
        }
        return new Result("FAILED", attempts, String.join("; ", failures));
    }

    /** 被忽略的已下线渠道汇总（仅 INBOX_ONLY / SENT 的 note 使用；超长截断，避免超出 delivery_note 500 上限）。 */
    private static String retiredNote(List<String> skippedRetired) {
        if (skippedRetired.isEmpty()) {
            return "";
        }
        String joined = "已忽略已下线渠道：" + String.join("、", skippedRetired);
        return joined.length() <= 200 ? joined : joined.substring(0, 200) + "…";
    }

    /** 从事件载荷里找 instrumentId，渲染并上传快照；失败返回 null（退化为纯文本卡片）。 */
    private String snapshotKey(String config, String payload) {
        String instrument = extract(payload, "\"instrumentId\"\\s*:\\s*\"([^\"]+)\"");
        String interval = extract(payload, "\"interval\"\\s*:\\s*\"([^\"]+)\"");
        if (instrument == null) {
            return null;
        }
        try {
            byte[] png = chartSnapshotService.render(
                    instrument, interval == null ? "1h" : interval, 120, null, null, null);
            return feishuAppClient.uploadImage(config, png, "snapshot.png");
        } catch (RuntimeException ex) {
            log.warn("快照渲染/上传失败，退化为纯文本卡片：{}", ex.getMessage());
            return null;
        }
    }

    private static String extract(String raw, String regex) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        java.util.regex.Matcher matcher = java.util.regex.Pattern.compile(regex).matcher(raw);
        return matcher.find() ? matcher.group(1) : null;
    }

    private void waitForPermit() {
        long now = System.currentTimeMillis();
        long wait = rateLimiter.acquire(now);
        if (wait > 0) {
            sleep(java.time.Duration.ofMillis(Math.min(wait, 3_000)));
            rateLimiter.record(System.currentTimeMillis());
        }
    }

    private void sleep(java.time.Duration duration) {
        try {
            TimeUnit.MILLISECONDS.sleep(duration.toMillis());
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            log.warn("提醒发送等待被中断");
        }
    }
}
