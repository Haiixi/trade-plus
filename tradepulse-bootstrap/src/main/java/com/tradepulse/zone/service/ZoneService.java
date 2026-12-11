package com.tradepulse.zone.service;

import java.math.BigDecimal;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.time.format.DateTimeParseException;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;
import com.tradepulse.zone.domain.Zone;
import com.tradepulse.zone.dto.request.ZoneIngestRequest;
import com.tradepulse.zone.dto.response.ZoneIngestResponse;
import com.tradepulse.zone.dto.response.ZoneViews;
import com.tradepulse.zone.repo.ZoneRepository;

import lombok.RequiredArgsConstructor;

/** 区域查询与内部落库（B06-B16）。状态机由 Python 共享纯函数计算，服务端只做校验与单调推进。 */
@Service
@RequiredArgsConstructor
public class ZoneService {

    private static final UUID NAMESPACE_URL =
            UUID.fromString("6ba7b811-9dad-11d1-80b4-00c04fd430c8");
    private static final Set<String> ZONE_TYPES =
            Set.of("ORDER_BLOCK", "FVG", "SWING", "STRUCTURE");
    private static final Set<String> DIRECTIONS = Set.of("BULL", "BEAR");
    private static final Set<String> STATUSES =
            Set.of("PROVISIONAL", "ACTIVE", "MITIGATED", "INVALIDATED", "EXPIRED");
    private static final Map<String, Integer> STATUS_RANK = Map.of(
            "PROVISIONAL", 0,
            "ACTIVE", 1,
            "MITIGATED", 2,
            "EXPIRED", 3,
            "INVALIDATED", 4);

    private final ZoneRepository zoneRepository;

    @Transactional(readOnly = true)
    public ZoneViews.ZoneList list(
            String instrumentId,
            String interval,
            String status,
            String direction,
            String zoneType,
            int page,
            int size) {
        String normalizedStatus = normalizeEnum(status, STATUSES, "status");
        String normalizedDirection = normalizeEnum(direction, DIRECTIONS, "direction");
        String normalizedType = normalizeEnum(zoneType, ZONE_TYPES, "zoneType");
        int safePage = Math.max(page, 0);
        int safeSize = Math.min(Math.max(size, 1), 200);
        Page<Zone> result = zoneRepository.search(
                blankToNull(instrumentId),
                blankToNull(interval),
                normalizedStatus,
                normalizedDirection,
                normalizedType,
                PageRequest.of(safePage, safeSize));
        return new ZoneViews.ZoneList(
                result.getContent().stream().map(ZoneService::toView).toList(),
                safePage,
                safeSize,
                result.getTotalElements());
    }

    @Transactional(readOnly = true)
    public ZoneViews.Zone get(String publicId) {
        return toView(zoneRepository
                .findByPublicId(parseUuid(publicId, "publicId"))
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "区域不存在")));
    }

    /** 幂等 upsert：自然键相同则更新，``public_id`` 与创建时间保持不变。 */
    @Transactional
    public ZoneIngestResponse ingest(ZoneIngestRequest request) {
        if (request == null) {
            throw bad("请求不能为空");
        }
        String instrumentId = requireText(request.instrumentId(), "instrumentId");
        String interval = requireText(request.interval(), "interval");
        List<ZoneIngestRequest.Item> items = request.zones() == null ? List.of() : request.zones();
        int created = 0;
        int updated = 0;
        for (ZoneIngestRequest.Item item : items) {
            if (item == null) {
                throw bad("zones 不能包含空项");
            }
            String zoneType = requireEnum(item.zoneType(), ZONE_TYPES, "zoneType");
            String direction = requireEnum(item.direction(), DIRECTIONS, "direction");
            String status = requireEnum(item.status(), STATUSES, "status");
            BigDecimal top = positiveDecimal(item.top(), "top");
            BigDecimal bottom = positiveDecimal(item.bottom(), "bottom");
            if (top.compareTo(bottom) <= 0) {
                throw bad("区域上沿必须大于下沿");
            }
            Instant anchorTime = instant(item.anchorTime(), "anchorTime");
            Instant confirmedAt = instant(item.confirmedAt(), "confirmedAt");
            String source = blankToNull(item.source()) == null
                    ? blankToNull(request.source()) == null ? "SMC" : request.source().trim()
                    : item.source().trim();

            Zone zone = zoneRepository
                    .findByInstrumentIdAndBarIntervalAndZoneTypeAndAnchorTimeAndSource(
                            instrumentId, interval, zoneType, anchorTime, source)
                    .orElse(null);
            boolean isNew = zone == null;
            if (isNew) {
                UUID publicId = blankToNull(item.publicId()) == null
                        ? uuidV5("tradepulse:zone:" + naturalKey(
                                        instrumentId, interval, zoneType, anchorTime, source))
                        : parseUuid(item.publicId(), "publicId");
                Zone existingPublicId = zoneRepository.findByPublicId(publicId).orElse(null);
                if (existingPublicId != null) {
                    throw bad("publicId 已被其他区域占用：" + publicId);
                }
                zone = Zone.create(publicId, instrumentId, interval);
                created += 1;
            } else {
                updated += 1;
            }
            zone.setZoneType(zoneType);
            zone.setDirection(direction);
            zone.setTop(top);
            zone.setBottom(bottom);
            zone.setAnchorTime(anchorTime);
            zone.setConfirmedAt(confirmedAt);
            zone.setSource(source);
            zone.setStrength(nonNegativeDecimal(item.strength(), "strength"));
            zone.setMeta(item.meta() == null ? Map.of() : item.meta());
            zone.setAnchorIndex(nonNegativeInt(item.anchorIndex(), "anchorIndex"));
            zone.setConfirmIndex(nonNegativeInt(item.confirmIndex(), "confirmIndex"));
            zone.setExpiresAt(optionalInstant(item.expiresAt(), "expiresAt"));
            zone.setInvalidatedAt(optionalInstant(item.invalidatedAt(), "invalidatedAt"));
            // 状态只能前进：重放/重试不得把 MITIGATED 打回 ACTIVE。
            if (isNew || STATUS_RANK.get(status) >= STATUS_RANK.getOrDefault(zone.getStatus(), 0)) {
                zone.setStatus(status);
            }
            zone.touch();
            zoneRepository.save(zone);
        }
        return new ZoneIngestResponse(items.size(), created, updated);
    }

    private static ZoneViews.Zone toView(Zone zone) {
        return new ZoneViews.Zone(
                zone.getPublicId().toString(),
                zone.getInstrumentId(),
                zone.getBarInterval(),
                zone.getZoneType(),
                zone.getDirection(),
                decimal(zone.getTop()),
                decimal(zone.getBottom()),
                instantText(zone.getAnchorTime()),
                instantText(zone.getConfirmedAt()),
                zone.getStatus(),
                zone.getSource(),
                decimal(zone.getStrength()),
                zone.getMeta() == null ? Map.of() : zone.getMeta(),
                zone.getAnchorIndex(),
                zone.getConfirmIndex(),
                instantText(zone.getExpiresAt()),
                instantText(zone.getInvalidatedAt()),
                instantText(zone.getCreatedAt()),
                instantText(zone.getUpdatedAt()));
    }

    private static String naturalKey(
            String instrumentId, String interval, String zoneType, Instant anchorTime, String source) {
        return String.join("|", instrumentId, interval, zoneType, anchorTime.toString(), source);
    }

    /** RFC 4122 UUIDv5，与 Python ``uuid.uuid5(uuid.NAMESPACE_URL, ...)`` 对齐。 */
    private static UUID uuidV5(String name) {
        try {
            MessageDigest sha1 = MessageDigest.getInstance("SHA-1");
            sha1.update(uuidBytes(NAMESPACE_URL));
            byte[] hash = sha1.digest(name.getBytes(StandardCharsets.UTF_8));
            hash[6] = (byte) ((hash[6] & 0x0f) | 0x50);
            hash[8] = (byte) ((hash[8] & 0x3f) | 0x80);
            ByteBuffer buffer = ByteBuffer.wrap(hash);
            return new UUID(buffer.getLong(), buffer.getLong());
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-1 unavailable", ex);
        }
    }

    private static byte[] uuidBytes(UUID uuid) {
        return ByteBuffer.allocate(16)
                .putLong(uuid.getMostSignificantBits())
                .putLong(uuid.getLeastSignificantBits())
                .array();
    }

    private static String requireText(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw bad(field + " 不能为空");
        }
        return raw.trim();
    }

    private static String normalizeEnum(String raw, Set<String> allowed, String field) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        return requireEnum(raw, allowed, field);
    }

    private static String requireEnum(String raw, Set<String> allowed, String field) {
        String value = requireText(raw, field).toUpperCase(Locale.ROOT);
        if (!allowed.contains(value)) {
            throw bad(field + " 取值非法：" + raw);
        }
        return value;
    }

    private static BigDecimal positiveDecimal(String raw, String field) {
        BigDecimal value = decimalOrNull(raw, field);
        if (value == null || value.signum() <= 0) {
            throw bad(field + " 必须为正数");
        }
        return value;
    }

    private static BigDecimal nonNegativeDecimal(String raw, String field) {
        BigDecimal value = decimalOrNull(raw, field);
        if (value != null && value.signum() < 0) {
            throw bad(field + " 不能为负数");
        }
        return value;
    }

    private static BigDecimal decimalOrNull(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw bad(field + " 必须是十进制数");
        }
    }

    private static Integer nonNegativeInt(Integer value, String field) {
        if (value != null && value < 0) {
            throw bad(field + " 不能为负数");
        }
        return value;
    }

    private static Instant instant(String raw, String field) {
        Instant value = optionalInstant(raw, field);
        if (value == null) {
            throw bad(field + " 不能为空");
        }
        return value;
    }

    private static Instant optionalInstant(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return Instant.parse(raw.trim());
        } catch (DateTimeParseException ex) {
            throw bad(field + " 必须是 ISO-8601 时间");
        }
    }

    private static UUID parseUuid(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw bad(field + " 不能为空");
        }
        try {
            return UUID.fromString(raw.trim());
        } catch (IllegalArgumentException ex) {
            throw bad(field + " 非法");
        }
    }

    private static String instantText(Instant value) {
        return value == null ? null : value.toString();
    }

    private static String decimal(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }

    private static String blankToNull(String value) {
        return value == null || value.isBlank() ? null : value.trim();
    }

    private static ApiException bad(String message) {
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message)
                .withMessageZh(message);
    }
}
