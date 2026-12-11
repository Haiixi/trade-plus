package com.tradepulse.strategy.dto.response;

import java.time.Instant;
import java.util.Map;
import java.util.UUID;

/**
 * 当前用户的策略 / 策略组合信号（GET /api/v1/signals）。
 *
 * <p>{@code strategyPublicId} 与 {@code bookPublicId} 二选一（数据库 CHECK 保证），
 * {@code sourceName} 为产生信号的策略或组合名称；{@code payload} 原样返回（含脚本写入的 thesis）。
 */
public record UserSignalResponse(
        Long id,
        UUID strategyPublicId,
        UUID bookPublicId,
        String sourceName,
        String instrumentId,
        String interval,
        String side,
        String strength,
        Instant barTime,
        Map<String, Object> payload,
        Instant createdAt) {}
