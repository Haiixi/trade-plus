package com.tradepulse.book.dto.response;

import java.util.UUID;

public record BookMemberResponse(
        UUID strategyPublicId, String name, int sortOrder, String weight) {}
