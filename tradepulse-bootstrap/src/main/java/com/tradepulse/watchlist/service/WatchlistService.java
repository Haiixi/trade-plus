package com.tradepulse.watchlist.service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;

import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.LatestCandleLookup;
import com.tradepulse.marketdata.support.MoneyFormats;
import com.tradepulse.watchlist.domain.WatchlistGroup;
import com.tradepulse.watchlist.domain.WatchlistItem;
import com.tradepulse.watchlist.dto.request.AddWatchlistItemRequest;
import com.tradepulse.watchlist.dto.request.CreateWatchlistGroupRequest;
import com.tradepulse.watchlist.dto.request.UpdateWatchlistGroupRequest;
import com.tradepulse.watchlist.dto.response.WatchlistGroupListResponse;
import com.tradepulse.watchlist.dto.response.WatchlistGroupResponse;
import com.tradepulse.watchlist.dto.response.WatchlistItemListResponse;
import com.tradepulse.watchlist.dto.response.WatchlistItemResponse;
import com.tradepulse.watchlist.repo.WatchlistGroupRepository;
import com.tradepulse.watchlist.repo.WatchlistItemRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class WatchlistService {

    public static final String DEFAULT_GROUP_NAME = "默认";

    private final WatchlistGroupRepository watchlistGroupRepository;
    private final WatchlistItemRepository watchlistItemRepository;
    private final InstrumentRepository instrumentRepository;
    private final LatestCandleLookup latestCandleLookup;

    @Transactional
    public WatchlistGroupListResponse listGroups(AuthUserPrincipal principal) {
        ensureDefaultGroup(principal.getUserId());
        List<WatchlistGroupResponse> items =
                watchlistGroupRepository
                        .findByUserIdOrderBySortOrderAscNameAsc(principal.getUserId())
                        .stream()
                        .map(WatchlistGroupResponse::from)
                        .toList();
        return new WatchlistGroupListResponse(items);
    }

    @Transactional
    public WatchlistGroupResponse createGroup(
            AuthUserPrincipal principal, CreateWatchlistGroupRequest request) {
        if (watchlistGroupRepository.existsByUserIdAndName(
                principal.getUserId(), request.name())) {
            throw new ApiException(
                    ErrorCode.CONFLICT, HttpStatus.CONFLICT, "Watchlist group name already exists")
                    .withMessageZh("自选分组名称已存在");
        }

        Instant now = Instant.now();
        WatchlistGroup group =
                new WatchlistGroup(
                        principal.getUserId(),
                        request.name(),
                        request.sortOrder() != null ? request.sortOrder() : 0,
                        now,
                        now);
        try {
            watchlistGroupRepository.save(group);
        } catch (DataIntegrityViolationException ex) {
            throw new ApiException(
                    ErrorCode.CONFLICT, HttpStatus.CONFLICT, "Watchlist group name already exists")
                    .withMessageZh("自选分组名称已存在");
        }
        return WatchlistGroupResponse.from(group);
    }

    @Transactional
    public WatchlistGroupResponse updateGroup(
            AuthUserPrincipal principal, String groupId, UpdateWatchlistGroupRequest request) {
        WatchlistGroup group = requireOwnedGroup(principal.getUserId(), groupId);
        if (request.name() != null && !request.name().equals(group.getName())) {
            assertDefaultGroupRenameAllowed(group, request.name());
            if (watchlistGroupRepository.existsByUserIdAndName(
                    principal.getUserId(), request.name())) {
                throw new ApiException(
                        ErrorCode.CONFLICT,
                        HttpStatus.CONFLICT,
                        "Watchlist group name already exists")
                        .withMessageZh("自选分组名称已存在");
            }
            group.setName(request.name());
        }
        if (request.sortOrder() != null) {
            group.setSortOrder(request.sortOrder());
        }
        group.setUpdatedAt(Instant.now());
        try {
            watchlistGroupRepository.save(group);
        } catch (DataIntegrityViolationException ex) {
            throw new ApiException(
                    ErrorCode.CONFLICT, HttpStatus.CONFLICT, "Watchlist group name already exists")
                    .withMessageZh("自选分组名称已存在");
        }
        return WatchlistGroupResponse.from(group);
    }

    @Transactional
    public void deleteGroup(AuthUserPrincipal principal, String groupId) {
        WatchlistGroup group = requireOwnedGroup(principal.getUserId(), groupId);
        assertDefaultGroupDeleteAllowed(group);
        watchlistGroupRepository.delete(group);
    }

    @Transactional(readOnly = true)
    public WatchlistItemListResponse listItems(AuthUserPrincipal principal, String groupId) {
        WatchlistGroup group = requireOwnedGroup(principal.getUserId(), groupId);
        List<WatchlistItem> items =
                watchlistItemRepository.findByGroupIdOrderByAddedAtDesc(group.getId());
        if (items.isEmpty()) {
            return new WatchlistItemListResponse(List.of());
        }
        List<String> instrumentIds =
                items.stream().map(WatchlistItem::getInstrumentId).distinct().toList();
        Map<String, Instrument> instrumentsById =
                instrumentRepository.findByInstrumentIdInOrderBySymbolAsc(instrumentIds).stream()
                        .collect(Collectors.toMap(Instrument::getInstrumentId, i -> i, (a, b) -> a));
        Map<String, Candle> latestById =
                latestCandleLookup.latestByInstrumentIds(instrumentIds, "1d");
        List<WatchlistItemResponse> responses =
                items.stream()
                        .map(
                                item ->
                                        toItemResponse(
                                                item,
                                                instrumentsById.get(item.getInstrumentId()),
                                                latestById.get(item.getInstrumentId())))
                        .toList();
        return new WatchlistItemListResponse(responses);
    }

    @Transactional
    public AddWatchlistItemResult addItem(
            AuthUserPrincipal principal, String groupId, AddWatchlistItemRequest request) {
        WatchlistGroup group = requireOwnedGroup(principal.getUserId(), groupId);
        if (!instrumentRepository.existsByInstrumentId(request.instrumentId())) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Instrument not found")
                    .withMessageZh("标的不存在");
        }

        if (watchlistItemRepository.existsByGroupIdAndInstrumentId(
                group.getId(), request.instrumentId())) {
            WatchlistItem existing =
                    watchlistItemRepository
                            .findByGroupIdAndInstrumentId(group.getId(), request.instrumentId())
                            .orElseThrow();
            return new AddWatchlistItemResult(false, toItemResponse(existing));
        }

        WatchlistItem item =
                new WatchlistItem(group.getId(), request.instrumentId(), Instant.now());
        watchlistItemRepository.save(item);
        return new AddWatchlistItemResult(true, toItemResponse(item));
    }

    @Transactional
    public void removeItem(AuthUserPrincipal principal, String groupId, String instrumentId) {
        WatchlistGroup group = requireOwnedGroup(principal.getUserId(), groupId);
        if (!watchlistItemRepository.existsByGroupIdAndInstrumentId(group.getId(), instrumentId)) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Watchlist item not found")
                    .withMessageZh("自选标的不存在");
        }
        watchlistItemRepository.deleteByGroupIdAndInstrumentId(group.getId(), instrumentId);
    }

    void ensureDefaultGroup(Long userId) {
        if (watchlistGroupRepository.findByUserIdAndName(userId, DEFAULT_GROUP_NAME).isPresent()) {
            return;
        }
        Instant now = Instant.now();
        WatchlistGroup group = new WatchlistGroup(userId, DEFAULT_GROUP_NAME, 0, now, now);
        try {
            watchlistGroupRepository.save(group);
        } catch (DataIntegrityViolationException ex) {
            // Concurrent first access for the same user.
        }
    }

    private WatchlistGroup requireOwnedGroup(Long userId, String groupId) {
        Long id = parseGroupId(groupId);
        return watchlistGroupRepository
                .findByIdAndUserId(id, userId)
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Watchlist group not found")
                                        .withMessageZh("自选分组不存在"));
    }

    private static Long parseGroupId(String groupId) {
        try {
            return Long.parseLong(groupId);
        } catch (NumberFormatException ex) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Watchlist group not found")
                    .withMessageZh("自选分组不存在");
        }
    }

    private static void assertDefaultGroupRenameAllowed(WatchlistGroup group, String newName) {
        if (DEFAULT_GROUP_NAME.equals(group.getName())) {
            throw new ApiException(
                    ErrorCode.DEFAULT_GROUP_IMMUTABLE,
                    HttpStatus.BAD_REQUEST,
                    "Default watchlist group cannot be renamed")
                    .withMessageZh("默认自选分组不能重命名");
        }
    }

    private static void assertDefaultGroupDeleteAllowed(WatchlistGroup group) {
        if (DEFAULT_GROUP_NAME.equals(group.getName())) {
            throw new ApiException(
                    ErrorCode.DEFAULT_GROUP_IMMUTABLE,
                    HttpStatus.BAD_REQUEST,
                    "Default watchlist group cannot be deleted")
                    .withMessageZh("默认自选分组不能删除");
        }
    }

    private WatchlistItemResponse toItemResponse(WatchlistItem item) {
        Instrument instrument =
                instrumentRepository.findByInstrumentId(item.getInstrumentId()).orElse(null);
        Candle latest =
                latestCandleLookup
                        .latestByInstrumentIds(List.of(item.getInstrumentId()), "1d")
                        .get(item.getInstrumentId());
        return toItemResponse(item, instrument, latest);
    }

    private WatchlistItemResponse toItemResponse(
            WatchlistItem item, Instrument instrument, Candle latest) {
        String lastPrice = null;
        String changePct = null;
        String volume = null;
        Instant asOf = null;
        if (latest != null) {
            lastPrice = MoneyFormats.toPlain(latest.getClose());
            volume = MoneyFormats.toPlain(latest.getVolume());
            changePct = computeChangePct(latest);
            asOf = latest.getAsOf();
        }
        return WatchlistItemResponse.from(item, instrument, lastPrice, changePct, volume, asOf);
    }

    private static String computeChangePct(Candle latest) {
        if (latest.getOpen() == null || latest.getOpen().signum() == 0) {
            return null;
        }
        BigDecimal pct =
                latest.getClose()
                        .subtract(latest.getOpen())
                        .multiply(BigDecimal.valueOf(100))
                        .divide(latest.getOpen(), 4, RoundingMode.HALF_UP);
        return MoneyFormats.toPlain(pct);
    }
}
