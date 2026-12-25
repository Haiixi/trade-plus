package com.tradepulse.position.service;

import java.math.BigDecimal;
import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.position.domain.PyramidRules;
import com.tradepulse.position.domain.RiskTier;
import com.tradepulse.position.domain.Side;
import com.tradepulse.position.dto.request.PyramidCheckRequest;
import com.tradepulse.position.dto.response.PrecheckResponse.CheckView;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

/** 加仓规则检查（设计 §5.3）：只做判定，不落库。 */
@Service
public class PyramidService {

    public record Result(boolean allowed, List<CheckView> checks) {
    }

    public Result check(PyramidCheckRequest request) {
        PyramidRules.Input input;
        try {
            input = new PyramidRules.Input(
                    dec(request.equity(), "equity"),
                    Side.valueOf(required(request.side(), "side").toUpperCase()),
                    dec(request.initialEntry(), "initialEntry"),
                    dec(request.initialStop(), "initialStop"),
                    dec(request.currentPrice(), "currentPrice"),
                    dec(request.positionQty(), "positionQty"),
                    dec(request.lastAddQty(), "lastAddQty"),
                    request.additionsCount() == null ? 0 : request.additionsCount(),
                    dec(request.addQty(), "addQty"),
                    dec(request.addEntry(), "addEntry"),
                    dec(request.stopAfter(), "stopAfter"),
                    request.riskLevel() == null
                            ? RiskTier.MEDIUM
                            : RiskTier.valueOf(request.riskLevel().toUpperCase()),
                    request.leverage() == null ? 2 : request.leverage());
        } catch (IllegalArgumentException ex) {
            // 底层校验消息本身是中文（字段必填/十进制校验），中文透传
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, ex.getMessage())
                    .withMessageZh(ex.getMessage());
        }
        PyramidRules.Verdict verdict = PyramidRules.evaluate(input);
        return new Result(
                verdict.allowed(),
                verdict.checks().stream()
                        .map(c -> new CheckView(c.code(), c.pass(), c.blocking(), c.detail()))
                        .toList());
    }

    private static String required(String value, String field) {
        if (value == null || value.isBlank()) {
            throw new IllegalArgumentException(field + " 不能为空");
        }
        return value.trim();
    }

    private static BigDecimal dec(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            if ("lastAddQty".equals(field)) {
                return null;
            }
            throw new IllegalArgumentException(field + " 不能为空");
        }
        try {
            return new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw new IllegalArgumentException(field + " 不是合法十进制数");
        }
    }
}
