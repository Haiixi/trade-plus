package com.tradepulse.book.api;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.book.dto.request.CreateBookRequest;
import com.tradepulse.book.dto.request.ReplaceMembersRequest;
import com.tradepulse.book.dto.request.UpdateBookRequest;
import com.tradepulse.book.dto.response.BookDetailResponse;
import com.tradepulse.book.dto.response.BookListResponse;
import com.tradepulse.book.dto.response.BookSignalListResponse;
import com.tradepulse.book.service.StrategyBookService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/strategy-books")
@RequiredArgsConstructor
public class StrategyBookController {

    private final StrategyBookService strategyBookService;

    @PostMapping
    public ResponseEntity<BookDetailResponse> create(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CreateBookRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(strategyBookService.create(principal, request));
    }

    @GetMapping
    public ResponseEntity<BookListResponse> list(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(strategyBookService.list(principal));
    }

    @GetMapping("/{publicId}")
    public ResponseEntity<BookDetailResponse> get(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(strategyBookService.get(principal, publicId));
    }

    @GetMapping("/{publicId}/signals")
    public ResponseEntity<BookSignalListResponse> listSignals(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(required = false) Integer limit) {
        return ResponseEntity.ok(strategyBookService.listSignals(principal, publicId, limit));
    }

    @PatchMapping("/{publicId}")
    public ResponseEntity<BookDetailResponse> update(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @Valid @RequestBody UpdateBookRequest request) {
        return ResponseEntity.ok(strategyBookService.update(principal, publicId, request));
    }

    @PutMapping("/{publicId}/members")
    public ResponseEntity<BookDetailResponse> replaceMembers(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @Valid @RequestBody ReplaceMembersRequest request) {
        return ResponseEntity.ok(strategyBookService.replaceMembers(principal, publicId, request));
    }

    /** 单独移除一个组合成员（需求 Q2 / R6 / D2）；成功 204，成员不在组合里 404。 */
    @DeleteMapping("/{publicId}/members/{strategyPublicId}")
    public ResponseEntity<Void> removeMember(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @PathVariable String strategyPublicId) {
        strategyBookService.removeMember(principal, publicId, strategyPublicId);
        return ResponseEntity.noContent().build();
    }

    @DeleteMapping("/{publicId}")
    public ResponseEntity<Void> delete(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        strategyBookService.delete(principal, publicId);
        return ResponseEntity.noContent().build();
    }
}
