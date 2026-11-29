package com.tradepulse.position.api;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.position.dto.request.CalculatePositionPlanRequest;
import com.tradepulse.position.dto.request.ExecutePlanRequest;
import com.tradepulse.position.dto.request.SavePlanRequest;
import com.tradepulse.position.dto.response.PlanViews;
import com.tradepulse.position.dto.response.PositionPlanCalculationResponse;
import com.tradepulse.position.service.PositionPlanService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/position-plans")
@RequiredArgsConstructor
public class PositionPlanController {

    private final PositionPlanService service;

    /** 仓位计算（纯函数，不落库）。 */
    @PostMapping("/calculate")
    public ResponseEntity<PositionPlanCalculationResponse> calculate(
            @Valid @RequestBody CalculatePositionPlanRequest request) {
        return ResponseEntity.ok(service.calculate(request));
    }

    /** 保存为 DRAFT（计算并快照）。 */
    @PostMapping
    public ResponseEntity<PlanViews.Plan> save(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody SavePlanRequest request) {
        return ResponseEntity.ok(service.save(principal.getUserId(), request));
    }

    @GetMapping
    public ResponseEntity<PlanViews.PlanList> list(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam(required = false) String status,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "20") int size) {
        return ResponseEntity.ok(service.list(principal.getUserId(), status, page, size));
    }

    @GetMapping("/{publicId}")
    public ResponseEntity<PlanViews.Plan> get(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(service.get(principal.getUserId(), publicId));
    }

    @PostMapping("/{publicId}/approve")
    public ResponseEntity<PlanViews.Plan> approve(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(service.approve(principal.getUserId(), publicId));
    }

    @PostMapping("/{publicId}/reject")
    public ResponseEntity<PlanViews.Plan> reject(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody(required = false) java.util.Map<String, String> body) {
        String reason = body == null ? null : body.get("reason");
        return ResponseEntity.ok(service.reject(principal.getUserId(), publicId, reason));
    }

    /** 执行：消费预检 orderToken 并下 PAPER 单。 */
    @PostMapping("/{publicId}/execute")
    public ResponseEntity<PlanViews.Plan> execute(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody ExecutePlanRequest request) {
        return ResponseEntity.ok(service.execute(principal, publicId, request.orderToken()));
    }

    /** 自动执行：按执行模式判定（MANUAL 会被拒绝）。 */
    @PostMapping("/{publicId}/auto-execute")
    public ResponseEntity<PlanViews.Plan> autoExecute(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(service.autoExecute(principal, publicId));
    }

    @DeleteMapping("/{publicId}")
    public ResponseEntity<Void> delete(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        service.delete(principal.getUserId(), publicId);
        return ResponseEntity.noContent().build();
    }
}
