package com.tradepulse.permission.service;

import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.permission.domain.PermissionPayload;
import com.tradepulse.permission.domain.PermissionState;
import com.tradepulse.permission.dto.response.PermissionStateView;
import com.tradepulse.permission.repo.PermissionStateRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.json.JsonMapper;

/**
 * 权限状态机 + 可观测（B30）与权限变化提醒（B33）。
 *
 * <p>状态行按「归属键 + 标的 + 周期」唯一：策略信号归属 strategy，融合组合信号归属 book。
 * 只有状态 / allowLong / allowShort / sizeMultiplier 变化才推进迁移并提醒；同一状态的重复信号
 * 只更新 lastSignalId / updatedAt，避免提醒风暴。
 */
@Service
@RequiredArgsConstructor
@Slf4j
public class PermissionStateService {

    private final PermissionStateRepository repository;
    private final StrategyRepository strategyRepository;
    private final AlertEventService alertEventService;
    private final JsonMapper jsonMapper;

    @Transactional
    public PermissionState observe(Long userId, Signal signal, PermissionPayload payload) {
        if (payload == null || signal == null) {
            return null;
        }
        Instant now = Instant.now();
        String ownerKey = ownerKey(signal);
        PermissionState row = repository
                .findByOwnerKeyAndInstrumentIdAndBarInterval(
                        ownerKey, signal.getInstrumentId(), signal.getBarInterval())
                .orElse(null);
        if (row == null) {
            PermissionState created = PermissionState.create(
                    ownerKey,
                    signal.getStrategyId(),
                    signal.getBookId(),
                    signal.getInstrumentId(),
                    signal.getBarInterval(),
                    payload,
                    signal.getId(),
                    now);
            return repository.save(created);
        }
        boolean wasLongOnly = row.isAllowLong() && !row.isAllowShort();
        boolean wasShortOnly = !row.isAllowLong() && row.isAllowShort();
        String previous = row.getState();
        boolean changed = row.apply(payload, signal.getId(), now);
        repository.save(row);
        if (!changed) {
            return row;
        }
        boolean nowLongOnly = payload.allowLong() && !payload.allowShort();
        boolean nowShortOnly = !payload.allowLong() && payload.allowShort();
        boolean flipped = (wasLongOnly && nowShortOnly) || (wasShortOnly && nowLongOnly);
        boolean lostDirection = (wasLongOnly || wasShortOnly) && !payload.allowLong() && !payload.allowShort();
        publishChanged(userId, signal, row, previous, now);
        if (flipped || lostDirection) {
            publishReversal(userId, signal, row, previous, flipped ? "方向反转" : "方向权限撤销", now);
        }
        return row;
    }

    /** 计划执行前复核：取当前归属键的最新权限；没有记录返回 null（按旧信号放行）。 */
    @Transactional(readOnly = true)
    public PermissionPayload latest(Signal signal) {
        if (signal == null) {
            return null;
        }
        return repository
                .findByOwnerKeyAndInstrumentIdAndBarInterval(
                        ownerKey(signal), signal.getInstrumentId(), signal.getBarInterval())
                .map(PermissionState::payload)
                .orElse(null);
    }

    @Transactional(readOnly = true)
    public List<PermissionStateView> list(Long userId, String instrumentId, String interval) {
        List<Strategy> strategies =
                strategyRepository.findByUserIdOrPlatformTrueOrderByPlatformAscUpdatedAtDesc(userId);
        if (strategies.isEmpty()) {
            return List.of();
        }
        Map<Long, Strategy> byId = strategies.stream()
                .collect(Collectors.toMap(Strategy::getId, strategy -> strategy));
        List<PermissionState> rows;
        if (notBlank(instrumentId) && notBlank(interval)) {
            rows = repository.findByStrategyIdInAndInstrumentIdAndBarIntervalOrderByUpdatedAtDesc(
                    byId.keySet(), instrumentId.trim(), interval.trim());
        } else if (notBlank(instrumentId)) {
            rows = repository.findByStrategyIdInAndInstrumentIdOrderByUpdatedAtDesc(
                    byId.keySet(), instrumentId.trim());
        } else {
            rows = repository.findByStrategyIdInOrderByUpdatedAtDesc(byId.keySet());
        }
        return rows.stream()
                .map(row -> toView(row, byId.get(row.getStrategyId())))
                .toList();
    }

    /** 结构化拒单提醒（B33）：信号被权限闸门拦下时调用，按信号去重。 */
    public void publishDirectionVetoed(Long userId, Signal signal, String reason) {
        if (userId == null || signal == null) {
            return;
        }
        Map<String, Object> payload = basePayload(signal);
        payload.put("reason", reason);
        publish(
                userId,
                "DIRECTION_VETOED",
                AlertLevel.WARN,
                "方向被权限拦截",
                "信号 #" + signal.getId() + " " + signal.getSide() + " 未通过入场权限：" + reason,
                payload,
                "direction-vetoed:" + signal.getId());
    }

    private void publishChanged(
            Long userId, Signal signal, PermissionState row, String previous, Instant now) {
        if (userId == null) {
            return;
        }
        Map<String, Object> payload = basePayload(signal);
        payload.put("previousState", previous);
        payload.put("state", row.getState());
        payload.put("allowLong", row.isAllowLong());
        payload.put("allowShort", row.isAllowShort());
        payload.put("sizeMultiplier", plain(row.getSizeMultiplier()));
        payload.put("reason", row.getReason());
        publish(
                userId,
                "PERMISSION_CHANGED",
                AlertLevel.INFO,
                "入场权限变化",
                "权限 " + previous + " → " + row.getState()
                        + "，多 " + (row.isAllowLong() ? "允许" : "禁止")
                        + " / 空 " + (row.isAllowShort() ? "允许" : "禁止")
                        + "，仓位 x" + plain(row.getSizeMultiplier()),
                payload,
                "permission-changed:" + row.getOwnerKey() + ":"
                        + row.getInstrumentId() + ":" + row.getBarInterval() + ":"
                        + now.toEpochMilli());
    }

    private void publishReversal(
            Long userId, Signal signal, PermissionState row, String previous, String reason, Instant now) {
        if (userId == null) {
            return;
        }
        Map<String, Object> payload = basePayload(signal);
        payload.put("previousState", previous);
        payload.put("state", row.getState());
        payload.put("reason", reason);
        publish(
                userId,
                "REVERSAL_WATCH",
                AlertLevel.WARN,
                "权限转向观察",
                "权限 " + previous + " → " + row.getState() + "：" + reason + "，请关注反向机会",
                payload,
                "reversal-watch:" + row.getOwnerKey() + ":"
                        + row.getInstrumentId() + ":" + row.getBarInterval() + ":"
                        + now.toEpochMilli());
    }

    private void publish(
            Long userId,
            String type,
            AlertLevel level,
            String title,
            String body,
            Map<String, Object> payload,
            String key) {
        try {
            alertEventService.publish(
                    userId, type, level, title, body,
                    jsonMapper.writeValueAsString(payload), key);
        } catch (RuntimeException ex) {
            log.warn("权限提醒 {} 发布失败：{}", type, ex.getMessage());
        }
    }

    private static Map<String, Object> basePayload(Signal signal) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("signalId", signal.getId());
        payload.put("strategyId", signal.getStrategyId());
        payload.put("bookId", signal.getBookId());
        payload.put("instrumentId", signal.getInstrumentId());
        payload.put("interval", signal.getBarInterval());
        payload.put("side", signal.getSide());
        return payload;
    }

    private static PermissionStateView toView(PermissionState row, Strategy strategy) {
        return new PermissionStateView(
                row.getOwnerKey(),
                row.getStrategyId(),
                strategy == null ? null : strategy.getPublicId(),
                strategy == null ? null : strategy.getName(),
                row.getBookId(),
                row.getInstrumentId(),
                row.getBarInterval(),
                row.getState(),
                row.isAllowLong(),
                row.isAllowShort(),
                plain(row.getSizeMultiplier()),
                row.getReason(),
                row.getChecks() == null ? List.of() : row.getChecks(),
                row.getPreviousState(),
                row.getTransitionCount(),
                row.getChangedAt(),
                row.getUpdatedAt());
    }

    private static String ownerKey(Signal signal) {
        if (signal.getStrategyId() != null) {
            return "strategy:" + signal.getStrategyId();
        }
        if (signal.getBookId() != null) {
            return "book:" + signal.getBookId();
        }
        return "anonymous";
    }

    private static String plain(java.math.BigDecimal value) {
        return value == null ? "1" : value.stripTrailingZeros().toPlainString();
    }

    private static boolean notBlank(String value) {
        return value != null && !value.isBlank();
    }
}
