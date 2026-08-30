package com.tradepulse.agent.service;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class AgentChatLoopTest {

    @Test
    void looksIncomplete_detectsMidPlanWithoutConclusion() {
        assertThat(AgentChatService.looksIncompleteAnswer("让我获取这些候选标的的K线数据，确认它们的技术形态。"))
                .isTrue();
        assertThat(AgentChatService.looksIncompleteAnswer("接下来我再查一下账户。")).isTrue();
    }

    @Test
    void looksIncomplete_acceptsStrategyAndSymbolConclusion() {
        assertThat(
                        AgentChatService.looksIncompleteAnswer(
                                "【策略】推荐「短线动量」适合 1 万本金短线。\n"
                                        + "【标的】建议关注 600519 贵州茅台、000001 平安银行。"))
                .isFalse();
    }
}
