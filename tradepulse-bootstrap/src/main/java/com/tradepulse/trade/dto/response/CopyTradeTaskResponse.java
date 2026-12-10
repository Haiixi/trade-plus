package com.tradepulse.trade.dto.response;

import java.util.List;

import com.tradepulse.trade.dto.response.TradeTaskView;

/** 复制交易结果：逐标的返回新建交易或失败原因。 */
public record CopyTradeTaskResponse(List<Item> items) {

    public record Item(String instrumentId, TradeTaskView task, String errorZh) {
    }
}
