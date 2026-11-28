package com.tradepulse.chart.ws;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import tools.jackson.databind.json.JsonMapper;

/**
 * 图表 WS 帧装配（服务端 → 客户端）。字段顺序与 API 草案一致：
 *
 * <ul>
 *   <li>{@code chart.subscribed}：{sessionId, epoch, afterRevision, headRevision}</li>
 *   <li>{@code chart.unsubscribed}：{sessionId}</li>
 *   <li>{@code chart.patch}：{schemaVersion, sessionId, epoch, baseRevision, revision, asOf, ops[]}</li>
 *   <li>{@code chart.reset}：{sessionId, epoch, reason, action}；reason ∈
 *       REPLAY_EXPIRED | SOURCE_REVISED | WINDOW_EXPIRED | SESSION_EXPIRED | SESSION_CLOSED，
 *       action ∈ snapshot（重新拉快照再订阅）| session（重新创建会话）</li>
 *   <li>{@code chart.error}：{sessionId, code, message}；code ∈
 *       NOT_FOUND | SESSION_EXPIRED | HISTORICAL_SESSION | VALIDATION_ERROR | UPSTREAM_ERROR</li>
 * </ul>
 *
 * <p>ops 支持 candle.upsert/delete、series.point.upsert/delete、event.upsert/delete、
 * study.status（study 的 ready/warmingUp 状态变化时随帧携带）。
 */
public final class ChartWsFrames {

    public static final String RESET_REPLAY_EXPIRED = "REPLAY_EXPIRED";
    public static final String RESET_SOURCE_REVISED = "SOURCE_REVISED";
    public static final String RESET_WINDOW_EXPIRED = "WINDOW_EXPIRED";
    public static final String RESET_SESSION_EXPIRED = "SESSION_EXPIRED";
    public static final String RESET_SESSION_CLOSED = "SESSION_CLOSED";

    public static final String ACTION_SNAPSHOT = "snapshot";
    public static final String ACTION_SESSION = "session";

    private ChartWsFrames() {}

    public static String subscribed(JsonMapper mapper, String sessionId, String epoch, long afterRevision, long headRevision) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("type", "chart.subscribed");
        out.put("sessionId", sessionId);
        out.put("epoch", epoch);
        out.put("afterRevision", afterRevision);
        out.put("headRevision", headRevision);
        return mapper.writeValueAsString(out);
    }

    public static String unsubscribed(JsonMapper mapper, String sessionId) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("type", "chart.unsubscribed");
        out.put("sessionId", sessionId);
        return mapper.writeValueAsString(out);
    }

    public static String reset(JsonMapper mapper, String sessionId, String epoch, String reason, String action) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("type", "chart.reset");
        out.put("sessionId", sessionId);
        out.put("epoch", epoch);
        out.put("reason", reason);
        out.put("action", action);
        return mapper.writeValueAsString(out);
    }

    public static String error(JsonMapper mapper, String sessionId, String code, String message) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("type", "chart.error");
        out.put("sessionId", sessionId);
        out.put("code", code);
        out.put("message", message);
        return mapper.writeValueAsString(out);
    }

    public static String patch(
            JsonMapper mapper,
            String sessionId,
            String epoch,
            long baseRevision,
            long revision,
            String asOf,
            List<Map<String, Object>> ops) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("type", "chart.patch");
        out.put("schemaVersion", 2);
        out.put("sessionId", sessionId);
        out.put("epoch", epoch);
        out.put("baseRevision", baseRevision);
        out.put("revision", revision);
        out.put("asOf", asOf);
        out.put("ops", new ArrayList<>(ops));
        return mapper.writeValueAsString(out);
    }

    // ------------------------------------------------------------------
    // Ops 装配

    public static Map<String, Object> candleUpsert(Map<String, Object> row) {
        Map<String, Object> op = new LinkedHashMap<>();
        op.put("op", "candle.upsert");
        op.put("row", row);
        return op;
    }

    public static Map<String, Object> candleDelete(String openTime) {
        Map<String, Object> op = new LinkedHashMap<>();
        op.put("op", "candle.delete");
        op.put("openTime", openTime);
        return op;
    }

    public static Map<String, Object> seriesPointUpsert(String instanceId, String seriesId, Map<String, Object> row) {
        Map<String, Object> op = new LinkedHashMap<>();
        op.put("op", "series.point.upsert");
        op.put("instanceId", instanceId);
        op.put("seriesId", seriesId);
        op.put("row", row);
        return op;
    }

    public static Map<String, Object> seriesPointDelete(String instanceId, String seriesId, String t) {
        Map<String, Object> op = new LinkedHashMap<>();
        op.put("op", "series.point.delete");
        op.put("instanceId", instanceId);
        op.put("seriesId", seriesId);
        op.put("t", t);
        return op;
    }

    public static Map<String, Object> eventUpsert(String instanceId, Map<String, Object> row) {
        Map<String, Object> op = new LinkedHashMap<>();
        op.put("op", "event.upsert");
        op.put("instanceId", instanceId);
        op.put("row", row);
        return op;
    }

    /** 对象 upsert：客户端按 id 整体替换该对象（AC-08 实时增量）。 */
    public static Map<String, Object> objectUpsert(String instanceId, Map<String, Object> row) {
        Map<String, Object> op = new LinkedHashMap<>();
        op.put("op", "object.upsert");
        op.put("instanceId", instanceId);
        op.put("row", row);
        return op;
    }

    public static Map<String, Object> objectDelete(String instanceId, String id) {
        Map<String, Object> op = new LinkedHashMap<>();
        op.put("op", "object.delete");
        op.put("instanceId", instanceId);
        op.put("id", id);
        return op;
    }

    public static Map<String, Object> eventDelete(String instanceId, String id) {
        Map<String, Object> op = new LinkedHashMap<>();
        op.put("op", "event.delete");
        op.put("instanceId", instanceId);
        op.put("id", id);
        return op;
    }

    /** study 状态变化（ready/warmingUp）；仅在本帧内状态确实发生变化时由折叠路径发出。 */
    public static Map<String, Object> studyStatus(String instanceId, String status) {
        Map<String, Object> op = new LinkedHashMap<>();
        op.put("op", "study.status");
        op.put("instanceId", instanceId);
        op.put("status", status);
        return op;
    }
}
