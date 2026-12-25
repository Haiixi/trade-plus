package com.tradepulse.paper.dto.request;

import jakarta.validation.constraints.NotNull;

/** 标记 / 取消测试账户（需求 §16.6）。 */
public record MarkTestAccountRequest(@NotNull Boolean testAccount) {}
