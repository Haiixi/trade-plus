package com.tradepulse.chart.api;

import java.nio.charset.StandardCharsets;

import org.springframework.context.annotation.Configuration;
import org.springframework.http.MediaType;
import org.springframework.lang.NonNull;
import org.springframework.stereotype.Component;
import org.springframework.web.servlet.HandlerInterceptor;
import org.springframework.web.servlet.config.annotation.InterceptorRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

/**
 * 图表研究入口的部署级回退：{@code tradepulse.chart-studies.mode=off} 时
 * 所有 `/api/v1/chart-studies/**` 直接返回 {@code 503 FEATURE_DISABLED}（不可重试）。
 *
 * <p>不经过业务层，所以回退没有「半开」状态：不会出现会话建了一半、
 * 产物写了一半的情况；页面的蜡烛与 v1 指标链路完全不受影响。
 */
@Component
class ChartFeatureInterceptor implements HandlerInterceptor {

    private final ChartFeatureGate gate;

    ChartFeatureInterceptor(ChartFeatureGate gate) {
        this.gate = gate;
    }

    @Override
    public boolean preHandle(
            @NonNull HttpServletRequest request,
            @NonNull HttpServletResponse response,
            @NonNull Object handler) throws java.io.IOException {
        if (gate.enabled()) {
            return true;
        }
        response.setStatus(HttpServletResponse.SC_SERVICE_UNAVAILABLE);
        response.setContentType(MediaType.APPLICATION_JSON_VALUE);
        response.setCharacterEncoding(StandardCharsets.UTF_8.name());
        response.getWriter().write(
                "{\"code\":\"FEATURE_DISABLED\","
                        + "\"message\":\"chart studies are disabled by deployment configuration\","
                        + "\"retryable\":false}");
        return false;
    }

    /** 注册拦截器的 Web 配置（只覆盖图表研究入口）。 */
    @Configuration
    static class WebConfig implements WebMvcConfigurer {

        private final ChartFeatureInterceptor interceptor;

        WebConfig(ChartFeatureInterceptor interceptor) {
            this.interceptor = interceptor;
        }

        @Override
        public void addInterceptors(@NonNull InterceptorRegistry registry) {
            registry.addInterceptor(interceptor).addPathPatterns("/api/v1/chart-studies/**");
        }
    }
}
