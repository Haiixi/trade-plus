package com.tradepulse.indicator.support;

import java.util.regex.Pattern;

import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import org.springframework.http.HttpStatus;

/**
 * Pine 源码误贴守卫：自定义指标编辑器只接受 Python 格式（META + compute），但用户常把
 * Pine Script 原文直接粘进编辑器保存——这类代码在 Python 里的报错发生在语法层（如
 * {@code syntax error line 2: '©'}），用户难以理解。保存前按 Pine 的结构性标记拦截，
 * 指引到「导入转译」通道。
 *
 * <p>只认两类强标记，宁漏勿错（漏掉的仍走 Python 语法报错，误伤则会挡住合法代码）：
 *
 * <ol>
 *   <li>{@code //@version=N} 版本注解（行首，Pine 脚本的事实标准头）；
 *   <li>行首的 {@code indicator("...")} / {@code strategy(...)} / {@code study(...)} /
 *       {@code library(...)} 声明语句（首参为字符串字面量）。Python 侧不存在以字符串
 *       为首参的同名顶层调用约定，实际不构成误伤。
 * </ol>
 *
 * <p>转译产物安全：转译器在词法阶段就剥离注释（{@code //@version}、{@code ©} 行不进
 * 产物），且 indicator/plot 等声明被 parser 消化为 META，不会以原样出现在输出里。
 */
public final class PineScriptGuard {

    private static final Pattern PINE_VERSION_RE =
            Pattern.compile("(?m)^\\s*//\\s*@version\\s*=\\s*\\d");

    private static final Pattern PINE_DECLARATION_RE =
            Pattern.compile("(?m)^\\s*(indicator|strategy|study|library)\\s*\\(\\s*[\"']");

    private PineScriptGuard() {}

    /**
     * @throws ApiException VALIDATION_ERROR(400) 当源码呈现 Pine Script 结构性标记
     */
    public static void requireNotPine(String sourceText) {
        if (sourceText == null) {
            return;
        }
        if (PINE_VERSION_RE.matcher(sourceText).find()
                || PINE_DECLARATION_RE.matcher(sourceText).find()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "检测到 Pine Script 源码（//@version 声明或 indicator()/strategy() 语句）。"
                            + "自定义指标编辑器仅支持 Python 格式（META + compute），"
                            + "请改用「导入转译」将 Pine 自动转换为 Python 后再保存");
        }
    }
}
