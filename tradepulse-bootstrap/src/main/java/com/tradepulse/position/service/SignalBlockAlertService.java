package com.tradepulse.position.service;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.HexFormat;
import java.util.List;
import java.util.concurrent.ConcurrentHashMap;

import org.springframework.stereotype.Service;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.support.OrderRiskEvaluation;
import com.tradepulse.position.dto.request.InternalRiskEvaluateRequest;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 信号订单被风控拦截时的告警事件（需求 §3.3）。
 *
 * <p>仅内部评估接口（source = SIGNAL）调用：直接下单 / 计划单被拒时调用方当场拿到 422，不发事件。
 * 失败项里含 {@code LIQUIDITY_GATE} → {@code LIQUIDITY_GATE_TRIGGERED}（WARN），
 * 其余 → {@code RISK_LIMIT_BREACH}（WARN）。同一 eventKey（账户 + clientOrderId + 失败指纹）
 * 60 分钟内只发一次，避免同一信号每小时重复告警；告警发送失败不影响评估结果。
 */
@Service
@RequiredArgsConstructor
@Slf4j
public class SignalBlockAlertService {

    public static final String TYPE_LIQUIDITY_GATE = "LIQUIDITY_GATE_TRIGGERED";
    public static final String TYPE_RISK_LIMIT_BREACH = "RISK_LIMIT_BREACH";

    private static final Duration THROTTLE_WINDOW = Duration.ofMinutes(60);
    private static final int MAX_CACHE_ENTRIES = 10_000;
    private static final int FINGERPRINT_LENGTH = 16;
    private static final DateTimeFormatter MINUTE_FORMAT =
            DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmm").withZone(ZoneOffset.UTC);

    private final AlertEventService alertEventService;

    /** 进程内节流缓存：eventKey → 最近一次发送时间。 */
    private final ConcurrentHashMap<String, Instant> recentSends = new ConcurrentHashMap<>();

    /** 评估被拒时发布告警（内部按 eventKey 节流）；任何失败都只记日志，不影响调用方。 */
    public void publishIfBlocked(Account account, InternalRiskEvaluateRequest request, OrderRiskEvaluation evaluation) {
        if (evaluation.allowed()) {
            return;
        }
        try {
            List<OrderRiskEvaluation.Check> failed = evaluation.checks().stream()
                    .filter(check -> !check.pass() && check.blocking())
                    .toList();
            if (failed.isEmpty()) {
                return;
            }
            String eventKey = buildEventKey(account.getId(), request, failed);
            Instant now = Instant.now();
            if (isThrottled(eventKey, now)) {
                return;
            }
            boolean liquidity = failed.stream().anyMatch(check -> "LIQUIDITY_GATE".equals(check.code()));
            String eventType = liquidity ? TYPE_LIQUIDITY_GATE : TYPE_RISK_LIMIT_BREACH;
            String side = request.side() == null ? "" : request.side();
            String title = "信号订单被风控拦截：" + request.instrumentId() + " " + side + " " + request.qty();
            String joined = failed.stream()
                    .map(check -> check.code() + " " + check.detail())
                    .reduce((a, b) -> a + "; " + b)
                    .orElse("风控校验未通过");
            String body = joined + "；不会生成订单；调整限额或下单数量后下一轮自动重试";
            alertEventService.publish(
                    account.getUserId(),
                    eventType,
                    AlertLevel.WARN,
                    title,
                    body,
                    buildPayload(account.getId(), request, failed),
                    eventKey);
            // 发送成功（落库）后才标记节流：publish 抛错时下次请求可重试
            recentSends.put(eventKey, now);
        } catch (RuntimeException ex) {
            // 告警失败不影响评估结果的返回
            log.warn("信号拦截告警发送失败：{}", ex.getMessage());
        }
    }

    /** 同一 eventKey 60 分钟内只发一次；缓存超过 1 万条时清理过期项。只读判断，写入在发送成功后。 */
    private boolean isThrottled(String eventKey, Instant now) {
        if (recentSends.size() > MAX_CACHE_ENTRIES) {
            recentSends.values().removeIf(at -> at.isBefore(now.minus(THROTTLE_WINDOW)));
        }
        Instant last = recentSends.get(eventKey);
        return last != null && last.isAfter(now.minus(THROTTLE_WINDOW));
    }

    /**
     * {@code risk-block:{accountId}:{clientOrderId；为空时用 instrumentId + 当前分钟}:{失败项指纹}}
     * ——clientOrderId 相同的重复信号共用一个 key（节流）；没有 clientOrderId 时按分钟退化，
     * 失败项变化（指纹不同）时视为新告警。
     */
    private static String buildEventKey(
            Long accountId, InternalRiskEvaluateRequest request, List<OrderRiskEvaluation.Check> failed) {
        String clientOrderId = normalize(request.clientOrderId());
        String scope = clientOrderId != null
                ? clientOrderId
                : request.instrumentId() + "@" + MINUTE_FORMAT.format(Instant.now());
        return "risk-block:" + accountId + ":" + scope + ":" + fingerprint(failed);
    }

    /** 失败项 {@code code:detail} 拼接后取 SHA-256 前 16 个十六进制字符。 */
    private static String fingerprint(List<OrderRiskEvaluation.Check> failed) {
        String joined = failed.stream()
                .map(check -> check.code() + ":" + check.detail())
                .reduce((a, b) -> a + ";" + b)
                .orElse("");
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest(joined.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(hash, 0, FINGERPRINT_LENGTH / 2);
        } catch (Exception ex) {
            // SHA-256 在标准库必然存在；兜底用哈希码，保证 eventKey 仍可生成
            return Integer.toHexString(joined.hashCode());
        }
    }

    private static String buildPayload(
            Long accountId, InternalRiskEvaluateRequest request, List<OrderRiskEvaluation.Check> failed) {
        StringBuilder json = new StringBuilder();
        json.append("{\"accountId\":").append(accountId);
        json.append(",\"instrumentId\":\"").append(escape(request.instrumentId())).append('"');
        String interval = request.interval();
        if (interval != null && !interval.isBlank()) {
            json.append(",\"interval\":\"").append(escape(interval.trim())).append('"');
        }
        json.append(",\"side\":\"").append(escape(request.side())).append('"');
        json.append(",\"qty\":\"").append(escape(request.qty())).append('"');
        json.append(",\"price\":\"").append(escape(request.price())).append('"');
        json.append(",\"failedChecks\":[");
        for (int i = 0; i < failed.size(); i++) {
            OrderRiskEvaluation.Check check = failed.get(i);
            if (i > 0) {
                json.append(',');
            }
            json.append("{\"code\":\"").append(escape(check.code()))
                    .append("\",\"detail\":\"").append(escape(check.detail()))
                    .append("\"}");
        }
        json.append("]}");
        return json.toString();
    }

    private static String normalize(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String trimmed = raw.trim();
        return trimmed.length() > 64 ? trimmed.substring(0, 64) : trimmed;
    }

    private static String escape(String value) {
        if (value == null) {
            return "";
        }
        StringBuilder sb = new StringBuilder(value.length() + 8);
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            switch (c) {
                case '"' -> sb.append("\\\"");
                case '\\' -> sb.append("\\\\");
                case '\n' -> sb.append("\\n");
                case '\r' -> sb.append("\\r");
                case '\t' -> sb.append("\\t");
                default -> {
                    if (c < 0x20) {
                        sb.append(String.format("\\u%04x", (int) c));
                    } else {
                        sb.append(c);
                    }
                }
            }
        }
        return sb.toString();
    }
}
