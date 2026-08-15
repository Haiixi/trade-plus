package com.tradepulse.book.dto.request;

import java.util.List;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record CreateBookRequest(
        @NotBlank @Size(max = 128) String name,
        @NotBlank String assetClass,
        @NotBlank String fusionPolicy,
        List<@Valid BookMemberRequest> members) {}
