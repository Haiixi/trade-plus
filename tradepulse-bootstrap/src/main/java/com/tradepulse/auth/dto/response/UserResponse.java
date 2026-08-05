package com.tradepulse.auth.dto.response;

import java.util.UUID;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.domain.UserStatus;

public record UserResponse(
        UUID publicId,
        String email,
        UserRole role,
        UserStatus status
) {
    public static UserResponse from(User user) {
        return new UserResponse(
                user.getPublicId(),
                user.getEmail(),
                user.getRole(),
                user.getStatus());
    }
}
