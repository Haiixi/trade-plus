package com.tradepulse.agent.service;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class DeepseekDsmlSupportTest {

    @Test
    void stripMarkup_cutsDoublePipeAndLeftoverJunk() {
        String raw =
                """
                让我进一步查看可用的A股标的。
                <||DSML||tool_calls>
                <||DSML||invoke name="list_instruments">
                <||DSML||parameter name="assetClass" string="true">CN_STOCK</||DSML||parameter>
                </||DSML||invoke>
                </||DSML||tool_calls>
                """;
        assertThat(DeepseekDsmlSupport.stripMarkup(raw)).isEqualTo("让我进一步查看可用的A股标的。");
        assertThat(DeepseekDsmlSupport.looksLikeToolMarkup(raw)).isTrue();
        assertThat(DeepseekDsmlSupport.parse(raw).toolCalls()).hasSize(1);
    }

    @Test
    void parse_standardDsmlParameterTags() {
        String raw =
                """
                先查策略。
                <｜DSML｜tool_calls>
                <｜DSML｜invoke name="get_strategy">
                <｜DSML｜parameter name="publicId" string="true">66af4221-8468-4c1a-9c2d-abcdef012345</｜DSML｜parameter>
                </｜DSML｜invoke>
                </｜DSML｜tool_calls>
                """;
        var parsed = DeepseekDsmlSupport.parse(raw);
        assertThat(parsed.visibleText()).contains("先查策略");
        assertThat(parsed.toolCalls()).hasSize(1);
        assertThat(parsed.toolCalls().get(0).name()).isEqualTo("get_strategy");
        assertThat(parsed.toolCalls().get(0).arguments()).contains("66af4221-8468-4c1a-9c2d-abcdef012345");
    }

    @Test
    void parse_loosePublicIdIsForm() {
        String raw =
                """
                <｜DSML｜tool_calls>
                <｜DSML｜invoke name="get_strategy">
                publicId is 66af4221-8468-4c1a-9c2d-abcdef012345
                </｜DSML｜invoke>
                </｜DSML｜tool_calls>
                """;
        var parsed = DeepseekDsmlSupport.parse(raw);
        assertThat(parsed.toolCalls()).hasSize(1);
        assertThat(parsed.toolCalls().get(0).arguments()).contains("publicId");
        assertThat(parsed.toolCalls().get(0).arguments()).contains("66af4221");
    }
}
