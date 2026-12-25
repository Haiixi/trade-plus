package com.tradepulse.chart.api;

import java.util.Map;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.chart.dto.request.CompileChartStudyRequest;
import com.tradepulse.chart.service.ChartStudyService;

import lombok.RequiredArgsConstructor;

/**
 * 图表研究 HTTP 接口（schemaVersion=2，本轮实现范围见 API 文档
 * 「第 1 轮实现范围（HTTP 部分）」一节）。
 *
 * <p>本轮未实现：Pine/strategy 编译（AC-06）、绘图对象（AC-08/09）。
 */
@RestController
@RequestMapping("/api/v1/chart-studies")
@RequiredArgsConstructor
public class ChartStudyController {

    private final ChartStudyService service;

    /** 编译图表产物：校验通过后保存用户私有的不可变产物（201）；命中编译缓存返回 200。 */
    @PostMapping("/compile")
    public ResponseEntity<Map<String, Object>> compile(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody CompileChartStudyRequest request) {
        ChartStudyService.CompileResult result = service.compile(principal.getUserId(), request);
        return ResponseEntity.status(result.cacheHit() ? HttpStatus.OK : HttpStatus.CREATED)
                .body(result.body());
    }

    /**
     * 未收盘 bar 预览（AC-10）：返回预览层（事件/点/对象，`committed=false`），
     * 不写回会话状态、不涨 revision、不广播；客户端用它整体替换上一次预览层。
     */
    @PostMapping("/sessions/{sessionId}/preview")
    public ResponseEntity<Map<String, Object>> preview(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String sessionId,
            @RequestBody tools.jackson.databind.JsonNode body) {
        return ResponseEntity.ok(service.previewSession(principal.getUserId(), sessionId, body.path("bar")));
    }
    /** 当前用户的图表产物列表（最新在前）。 */
    @GetMapping("/artifacts")
    public ResponseEntity<Map<String, Object>> artifacts(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(service.listArtifacts(principal.getUserId()));
    }

    /**
     * 删除私有产物（AC-05）：先终止引用它的会话（订阅者收到 {@code chart.reset ARTIFACT_REVOKED}），
     * 再删产物；响应带被终止的会话列表。未知或他人产物统一 404。
     */
    @DeleteMapping("/artifacts/{artifactId}")
    public ResponseEntity<Map<String, Object>> deleteArtifact(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String artifactId) {
        ChartStudyService.ArtifactDeletion result =
                service.deleteArtifact(principal.getUserId(), artifactId);
        return ResponseEntity.ok(Map.of(
                "artifactId", result.artifactId(),
                "revokedSessions", result.revokedSessions()));
    }

    /** 创建图表会话：全部校验与计算成功后返回 201 快照；幂等键重放返回 200 同一会话。 */
    @PostMapping("/sessions")
    public ResponseEntity<Map<String, Object>> createSession(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestHeader(name = "Idempotency-Key", required = false) String idempotencyKey,
            @RequestBody(required = false) byte[] rawBody) {
        ChartStudyService.CreationResult result =
                service.createSession(principal.getUserId(), rawBody, idempotencyKey);
        return ResponseEntity.status(result.replayed() ? HttpStatus.OK : HttpStatus.CREATED)
                .body(result.snapshot());
    }

    /** 当前会话快照（由 materialised 状态重建，重复读取字节一致）。 */
    @GetMapping("/sessions/{sessionId}/snapshot")
    public ResponseEntity<Map<String, Object>> snapshot(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String sessionId) {
        return ResponseEntity.ok(service.snapshot(principal.getUserId(), sessionId));
    }

    /**
     * 历史翻页（AC-07）：返回 {@code [fromInclusive, toExclusive)} 内的 bar、点与事件。
     * 首次用 {@code snapshotToken + beforeExclusive}，后续用 {@code cursor}；到达历史起点时
     * {@code nextCursor = null}。token 过期 → 410（客户端重新拉快照）。
     */
    @PostMapping("/sessions/{sessionId}/history")
    public ResponseEntity<Map<String, Object>> history(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String sessionId,
            @RequestBody(required = false) byte[] rawBody) {
        return ResponseEntity.ok(service.history(principal.getUserId(), sessionId, rawBody));
    }

    /** 释放会话（幂等：同一属主重复删除仍 204）。 */
    @DeleteMapping("/sessions/{sessionId}")
    public ResponseEntity<Void> deleteSession(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String sessionId) {
        service.deleteSession(principal.getUserId(), sessionId);
        return ResponseEntity.noContent().build();
    }
}
