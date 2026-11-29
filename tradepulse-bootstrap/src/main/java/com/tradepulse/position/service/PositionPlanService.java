package com.tradepulse.position.service;

import java.math.BigDecimal;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.position.domain.Calculation;
import com.tradepulse.position.domain.Decimals;
import com.tradepulse.position.domain.Period;
import com.tradepulse.position.domain.PositionCalculator;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.domain.Side;
import com.tradepulse.position.domain.SizingInput;
import com.tradepulse.position.domain.StopMode;
import com.tradepulse.position.dto.request.CalculatePositionPlanRequest;
import com.tradepulse.position.dto.response.PositionPlanCalculationResponse;
import com.tradepulse.position.dto.response.PositionPlanCalculationResponse.CheckView;
import com.tradepulse.position.dto.response.PositionPlanCalculationResponse.Computed;
import com.tradepulse.position.dto.response.PositionPlanCalculationResponse.InputEcho;
import com.tradepulse.position.dto.response.PositionPlanCalculationResponse.VerdictView;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

/** 仓位计算的服务层：请求 → 领域输入 → 计算 → 响应。 */
@Service
public class PositionPlanService {

    public PositionPlanCalculationResponse calculate(CalculatePositionPlanRequest request) {
        SizingInput input = toInput(request);
        Calculation calculation;
        try {
            calculation = PositionCalculator.calculate(input);
        } catch (IllegalArgumentException ex) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, ex.getMessage());
        }
        return toResponse(calculation);
    }

    private SizingInput toInput(CalculatePositionPlanRequest r) {
        StopMode stopMode = parseEnum(StopMode.class, r.stopMode(), StopMode.ZONE, "stopMode");
        Side side = parseEnum(Side.class, r.side(), null, "side");
        Period period = parseEnum(Period.class, r.period(), Period.INTRADAY, "period");
        RiskTier tier = r.riskLevel() == null || r.riskLevel().isBlank()
                ? null
                : parseEnum(RiskTier.class, r.riskLevel(), null, "riskLevel");

        if (stopMode == StopMode.PRICE && isBlank(r.stop())) {
            throw badRequest("stopMode=PRICE 时必须提供 stop");
        }
        if (stopMode == StopMode.ZONE && (isBlank(r.zoneTop()) || isBlank(r.zoneBottom()))) {
            throw badRequest("stopMode=ZONE 时必须提供 zoneTop 与 zoneBottom");
        }
        if (stopMode == StopMode.NO_STOP) {
            throw badRequest("NO_STOP 接针请在 M1.5 使用专用接口（需保证金口径与 watchdog）");
        }

        return SizingInput.builder()
                .instrumentId(r.instrumentId())
                .equity(dec(r.equity(), "equity"))
                .leverage(r.leverage() == null ? 2 : r.leverage())
                .side(side)
                .stopMode(stopMode)
                .entry(dec(r.entry(), "entry"))
                .stop(dec(r.stop(), "stop"))
                .zone(dec(r.zoneTop(), "zoneTop"), dec(r.zoneBottom(), "zoneBottom"))
                .atr(dec(r.atr(), "atr"))
                .tickSize(dec(r.tickSize(), "tickSize"))
                .target(dec(r.target(), "target"))
                .period(period)
                .riskTier(tier)
                .feeRate(dec(r.feeRate(), "feeRate"))
                .minQty(dec(r.minQty(), "minQty"))
                .qtyStep(dec(r.qtyStep(), "qtyStep"))
                .minNotional(dec(r.minNotional(), "minNotional"))
                .existingInstrumentNotional(dec(r.existingInstrumentNotional(), "existingInstrumentNotional"))
                .correlatedNotional(dec(r.correlatedNotional(), "correlatedNotional"))
                .build();
    }

    private PositionPlanCalculationResponse toResponse(Calculation c) {
        var in = c.input();
        var stop = c.stop();
        var res = c.result();
        var verdict = c.verdict();

        InputEcho echo = new InputEcho(
                in.instrumentId(),
                Decimals.money(in.equity()),
                in.leverage(),
                in.riskTier() == null ? null : in.riskTier().name(),
                in.period() == null ? null : in.period().name(),
                in.side().name(),
                in.stopMode().name(),
                Decimals.price(in.entry()),
                stop.stop() == null ? null : Decimals.price(stop.stop()),
                in.target() == null ? null : Decimals.price(in.target()),
                in.zoneTop() == null ? null : Decimals.price(in.zoneTop()),
                in.zoneBottom() == null ? null : Decimals.price(in.zoneBottom()),
                Decimals.price(stop.buffer()));

        Computed computed = new Computed(
                Decimals.money(res.riskBudget()),
                Decimals.pct(res.riskPct()),
                Decimals.price(res.stopDistance()),
                Decimals.pct(res.stopPct()),
                Decimals.qty(res.theoreticalQty()),
                Decimals.qty(res.qty()),
                Decimals.money(res.notional()),
                Decimals.money(res.margin()),
                Decimals.pct(res.marginUsagePct()),
                Decimals.multiple(res.exposureMultiple()),
                Decimals.pct(res.uCapPct()),
                Decimals.multiple(res.xCap()),
                res.rr() == null ? null : Decimals.multiple(res.rr()),
                Decimals.money(res.fees()),
                res.expectedProfit() == null ? null : Decimals.money(res.expectedProfit()),
                Decimals.money(res.expectedLoss()),
                res.converged(),
                res.convergeReason());

        VerdictView view = new VerdictView(
                verdict.allowed(),
                verdict.checks().stream()
                        .map(ch -> new CheckView(ch.code(), ch.pass(), ch.blocking(), ch.detail()))
                        .toList(),
                verdict.suggestions());

        return new PositionPlanCalculationResponse(echo, computed, view);
    }

    private static <E extends Enum<E>> E parseEnum(Class<E> type, String raw, E defaultValue, String field) {
        if (raw == null || raw.isBlank()) {
            if (defaultValue == null) {
                throw badRequest(field + " 不能为空");
            }
            return defaultValue;
        }
        try {
            return Enum.valueOf(type, raw.trim().toUpperCase());
        } catch (IllegalArgumentException ex) {
            throw badRequest(field + " 取值非法：" + raw);
        }
    }

    private static BigDecimal dec(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw badRequest(field + " 不是合法十进制数：" + raw);
        }
    }

    private static boolean isBlank(String value) {
        return value == null || value.isBlank();
    }

    private static ApiException badRequest(String message) {
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message);
    }
}
