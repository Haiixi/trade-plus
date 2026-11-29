package com.tradepulse.position.api;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.position.dto.request.CalculatePositionPlanRequest;
import com.tradepulse.position.dto.response.PositionPlanCalculationResponse;
import com.tradepulse.position.service.PositionPlanService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/position-plans")
@RequiredArgsConstructor
public class PositionPlanController {

    private final PositionPlanService service;

    /** 仓位计算（纯函数，不落库）：区域/价格止损 → 手数、保证金、敞口、R:R 与逐条校验。 */
    @PostMapping("/calculate")
    public ResponseEntity<PositionPlanCalculationResponse> calculate(
            @Valid @RequestBody CalculatePositionPlanRequest request) {
        return ResponseEntity.ok(service.calculate(request));
    }
}
