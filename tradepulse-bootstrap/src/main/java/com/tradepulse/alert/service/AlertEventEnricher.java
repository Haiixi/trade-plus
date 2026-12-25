package com.tradepulse.alert.service;

import java.util.Map;

import org.springframework.stereotype.Component;

import com.tradepulse.alert.domain.AlertEvent;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.json.JsonMapper;

/**
 * 事件落库前补全 {@code instrument_id} / {@code asset_class}（需求 §16.7）。
 *
 * <p>所有生产者最终都经 {@link AlertEventService#publish} 落库，补全集中在这一个入口，
 * 不改任何生产者。规则：payload 带 {@code instrumentId} 直接取；只有 {@code orderId}
 * 的订单类事件查 {@code orders.instrument_id}；{@code asset_class} 优先按标的查
 * {@code instruments}，取不到再经 payload 的 {@code accountId} 取 {@code accounts.asset_class}。
 * payload 非法或关联数据缺失都不能影响事件写入。
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class AlertEventEnricher {

    private static final int INSTRUMENT_ID_MAX = 64;
    private static final int ASSET_CLASS_MAX = 32;

    private final OrderRepository orderRepository;
    private final AccountRepository accountRepository;
    private final InstrumentRepository instrumentRepository;
    private final JsonMapper jsonMapper;

    /** 就地补全事件的标的与资产类别；任何失败只记 debug，不影响事件写入。 */
    public void enrich(AlertEvent event) {
        try {
            Map<String, Object> payload = parsePayload(event.getPayload());
            if (payload == null) {
                return;
            }
            if (isBlank(event.getInstrumentId())) {
                event.setInstrumentId(truncate(resolveInstrumentId(payload), INSTRUMENT_ID_MAX));
            }
            if (isBlank(event.getAssetClass())) {
                event.setAssetClass(truncate(resolveAssetClass(event.getInstrumentId(), payload), ASSET_CLASS_MAX));
            }
        } catch (RuntimeException ex) {
            log.debug("提醒事件补全标的 / 市场失败（忽略，不影响写入）：{}", ex.getMessage());
        }
    }

    private String resolveInstrumentId(Map<String, Object> payload) {
        Object instrumentId = payload.get("instrumentId");
        if (instrumentId != null && !String.valueOf(instrumentId).isBlank()) {
            return String.valueOf(instrumentId).trim();
        }
        Long orderId = longOf(payload.get("orderId"));
        if (orderId != null) {
            return orderRepository.findById(orderId).map(Order::getInstrumentId).orElse(null);
        }
        return null;
    }

    private String resolveAssetClass(String instrumentId, Map<String, Object> payload) {
        if (!isBlank(instrumentId)) {
            String fromInstrument = instrumentRepository.findByInstrumentId(instrumentId)
                    .map(Instrument::getAssetClass)
                    .map(Enum::name)
                    .orElse(null);
            if (fromInstrument != null) {
                return fromInstrument;
            }
        }
        Long accountId = longOf(payload.get("accountId"));
        if (accountId != null) {
            return accountRepository.findById(accountId).map(Account::getAssetClass).orElse(null);
        }
        return null;
    }

    /** payload 是 JSON 对象时返回 Map；空 / 非法 / 非对象返回 null。 */
    private Map<String, Object> parsePayload(String payload) {
        if (payload == null || payload.isBlank()) {
            return null;
        }
        try {
            Map<String, Object> map = jsonMapper.readValue(payload, Map.class);
            return map == null || map.isEmpty() ? null : map;
        } catch (RuntimeException ex) {
            return null;
        }
    }

    private static Long longOf(Object raw) {
        if (raw == null) {
            return null;
        }
        try {
            return Long.valueOf(String.valueOf(raw).trim());
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    private static boolean isBlank(String value) {
        return value == null || value.isBlank();
    }

    private static String truncate(String value, int maxLength) {
        if (value == null) {
            return null;
        }
        return value.length() <= maxLength ? value : value.substring(0, maxLength);
    }
}
