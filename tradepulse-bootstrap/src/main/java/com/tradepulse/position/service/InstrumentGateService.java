package com.tradepulse.position.service;

import java.time.Instant;
import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.position.domain.GateEvaluator;
import com.tradepulse.position.domain.InstrumentGate;
import com.tradepulse.position.repo.InstrumentGateRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/** 时段/流动性闸门：读取配置并判定当前是否允许开新仓（设计 §6）。 */
@Service
@RequiredArgsConstructor
public class InstrumentGateService {

    private final InstrumentGateRepository repository;

    @Transactional(readOnly = true)
    public GateEvaluator.Result evaluate(String instrumentId) {
        return repository.findById(instrumentId.trim())
                .map(gate -> GateEvaluator.evaluate(gate.toDomain(), Instant.now()))
                .orElseGet(() -> new GateEvaluator.Result(true, "未配置闸门，按放行处理"));
    }

    @Transactional(readOnly = true)
    public InstrumentGate get(String instrumentId) {
        return repository.findById(instrumentId.trim()).orElse(null);
    }

    @Transactional
    public InstrumentGate upsert(
            String instrumentId, String tradingWindows, Boolean liquidityEnforced) {
        List<String> windows;
        try {
            windows = GateEvaluator.parseWindows(tradingWindows);
        } catch (IllegalArgumentException ex) {
            // 底层消息本身是中文，中文透传
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, ex.getMessage())
                    .withMessageZh(ex.getMessage());
        }
        InstrumentGate gate = repository.findById(instrumentId.trim())
                .orElseGet(() -> InstrumentGate.of(instrumentId.trim()));
        gate.setTradingWindows(String.join(",", windows));
        if (liquidityEnforced != null) {
            gate.setLiquidityEnforced(liquidityEnforced);
        }
        gate.setUpdatedAt(Instant.now());
        return repository.save(gate);
    }
}
