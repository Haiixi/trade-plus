package com.tradepulse.account.dto.request;

/**
 * 账户名称 / 备注 / 手续费率修改命令（需求 §4.2）：PATCH 请求体是 {@code {name?, notes?, feeRate?}}，
 * 字段是否存在由 Controller 从原始 JSON 判定后组装本命令——notes 与 feeRate 显式传 null 表示清空，
 * 未出现的字段不修改；至少出现一项，全未出现视为无效请求。
 */
public record UpdateAccountMetaCommand(
        String name,
        boolean changeName,
        String notes,
        boolean changeNotes,
        String feeRate,
        boolean changeFeeRate) {}
