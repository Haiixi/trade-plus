package com.tradepulse.paper.dto.request;

import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

public record UpdateAccountRequest(@NotNull @Size(max = 64) String name) {}
