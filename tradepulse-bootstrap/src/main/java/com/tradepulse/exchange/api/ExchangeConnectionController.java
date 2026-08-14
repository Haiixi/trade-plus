package com.tradepulse.exchange.api;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.exchange.dto.request.CreateConnectionRequest;
import com.tradepulse.exchange.dto.response.ConnectionListResponse;
import com.tradepulse.exchange.dto.response.ConnectionResponse;
import com.tradepulse.exchange.service.ExchangeConnectionService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/exchange/connections")
@RequiredArgsConstructor
public class ExchangeConnectionController {

    private final ExchangeConnectionService exchangeConnectionService;

    @PostMapping
    public ResponseEntity<ConnectionResponse> create(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CreateConnectionRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(exchangeConnectionService.create(principal, request));
    }

    @GetMapping
    public ResponseEntity<ConnectionListResponse> list(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(exchangeConnectionService.list(principal));
    }

    @GetMapping("/{publicId}")
    public ResponseEntity<ConnectionResponse> get(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(exchangeConnectionService.get(principal, publicId));
    }

    @DeleteMapping("/{publicId}")
    public ResponseEntity<Void> delete(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        exchangeConnectionService.delete(principal, publicId);
        return ResponseEntity.noContent().build();
    }

    @PostMapping("/{publicId}/verify")
    public ResponseEntity<ConnectionResponse> verify(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(exchangeConnectionService.verify(principal, publicId));
    }
}
