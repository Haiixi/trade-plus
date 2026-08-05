package com.tradepulse.watchlist.api;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.watchlist.dto.request.AddWatchlistItemRequest;
import com.tradepulse.watchlist.dto.request.CreateWatchlistGroupRequest;
import com.tradepulse.watchlist.dto.request.UpdateWatchlistGroupRequest;
import com.tradepulse.watchlist.dto.response.WatchlistGroupListResponse;
import com.tradepulse.watchlist.dto.response.WatchlistGroupResponse;
import com.tradepulse.watchlist.dto.response.WatchlistItemListResponse;
import com.tradepulse.watchlist.service.AddWatchlistItemResult;
import com.tradepulse.watchlist.service.WatchlistService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/watchlists/groups")
@RequiredArgsConstructor
public class WatchlistController {

    private final WatchlistService watchlistService;

    @GetMapping
    public ResponseEntity<WatchlistGroupListResponse> listGroups(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(watchlistService.listGroups(principal));
    }

    @PostMapping
    public ResponseEntity<WatchlistGroupResponse> createGroup(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CreateWatchlistGroupRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(watchlistService.createGroup(principal, request));
    }

    @PatchMapping("/{groupId}")
    public ResponseEntity<WatchlistGroupResponse> updateGroup(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String groupId,
            @Valid @RequestBody UpdateWatchlistGroupRequest request) {
        return ResponseEntity.ok(watchlistService.updateGroup(principal, groupId, request));
    }

    @DeleteMapping("/{groupId}")
    public ResponseEntity<Void> deleteGroup(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String groupId) {
        watchlistService.deleteGroup(principal, groupId);
        return ResponseEntity.noContent().build();
    }

    @GetMapping("/{groupId}/items")
    public ResponseEntity<WatchlistItemListResponse> listItems(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String groupId) {
        return ResponseEntity.ok(watchlistService.listItems(principal, groupId));
    }

    @PostMapping("/{groupId}/items")
    public ResponseEntity<?> addItem(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String groupId,
            @Valid @RequestBody AddWatchlistItemRequest request) {
        AddWatchlistItemResult result = watchlistService.addItem(principal, groupId, request);
        if (result.created()) {
            return ResponseEntity.status(HttpStatus.CREATED).body(result.item());
        }
        return ResponseEntity.noContent().build();
    }

    @DeleteMapping("/{groupId}/items/{instrumentId}")
    public ResponseEntity<Void> removeItem(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String groupId,
            @PathVariable String instrumentId) {
        watchlistService.removeItem(principal, groupId, instrumentId);
        return ResponseEntity.noContent().build();
    }
}
