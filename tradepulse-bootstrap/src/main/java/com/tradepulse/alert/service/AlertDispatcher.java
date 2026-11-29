package com.tradepulse.alert.service;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;

import org.springframework.stereotype.Service;

import com.tradepulse.alert.domain.AlertChannel;
import com.tradepulse.alert.domain.AlertEvent;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/** 出站分发：限流、重试与结果汇总（设计 §8）。 */
@Service
@RequiredArgsConstructor
@Slf4j
public class AlertDispatcher {

    private static final int MAX_ATTEMPTS = 3;

    private final FeishuWebhookClient feishuClient;
    private final WecomWebhookClient wecomClient;
    private final FeishuAppClient feishuAppClient;
    private final ChartSnapshotService chartSnapshotService;
    private final OutboundRateLimiter rateLimiter;

    public record Result(String status, int attempts, String note) {
    }

    public Result dispatch(AlertEvent event, List<AlertChannel> channels) {
        if (channels == null || channels.isEmpty()) {
            return new Result("INBOX_ONLY", 0, "无外部渠道，仅站内信");
        }
        String text = "【" + event.getLevel() + "】" + event.getTitle() + "\n" + event.getBody();
        List<String> failures = new ArrayList<>();
        int attempts = 0;
        boolean anyOk = false;
        boolean anyAttempt = false;

        for (AlertChannel channel : channels) {
            if (!channel.isEnabled()) {
                continue;
            }
            String kind = channel.getKind();
            boolean wecom = "WECOM_GROUP".equals(kind);
            boolean feishuApp = "FEISHU_APP".equals(kind);
            if (!"FEISHU_WEBHOOK".equals(kind) && !wecom && !feishuApp) {
                failures.add(channel.getName() + ": 渠道类型未实现");
                continue;
            }
            anyAttempt = true;
            boolean sent = false;
            for (int attempt = 1; attempt <= MAX_ATTEMPTS && !sent; attempt++) {
                attempts++;
                waitForPermit();
                String error;
                if (feishuApp) {
                    String imageKey = snapshotKey(channel.getConfig(), event.getPayload());
                    error = feishuAppClient.sendCard(channel.getConfig(), text, imageKey);
                } else if (wecom) {
                    error = wecomClient.sendText(channel.getConfig(), text);
                } else {
                    error = feishuClient.sendText(channel.getConfig(), text);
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

        if (!anyAttempt && failures.isEmpty()) {
            return new Result("INBOX_ONLY", 0, "无启用的外部渠道");
        }
        if (anyOk && failures.isEmpty()) {
            return new Result("SENT", attempts, "已送达");
        }
        if (anyOk) {
            return new Result("PARTIAL", attempts, String.join("; ", failures));
        }
        return new Result("FAILED", attempts, String.join("; ", failures));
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
