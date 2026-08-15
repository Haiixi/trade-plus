package com.tradepulse.book.dto.request;

import java.util.List;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotNull;

public record ReplaceMembersRequest(@NotNull List<@Valid BookMemberRequest> members) {}
