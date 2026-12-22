package com.tradepulse.auth.security;

import java.util.List;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.security.config.Customizer;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configuration.EnableWebSecurity;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.web.AuthenticationEntryPoint;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;
import org.springframework.web.cors.CorsConfiguration;
import org.springframework.web.cors.CorsConfigurationSource;
import org.springframework.web.cors.UrlBasedCorsConfigurationSource;

import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.config.TradePulseProperties;
import com.tradepulse.web.ErrorCode;
import com.tradepulse.web.ErrorResponse;

import jakarta.servlet.DispatcherType;
import jakarta.servlet.http.HttpServletResponse;
import tools.jackson.databind.json.JsonMapper;

@Configuration
@EnableWebSecurity
public class SecurityConfig {

    @Bean
    PasswordEncoder passwordEncoder() {
        return new BCryptPasswordEncoder();
    }

    @Bean
    JwtService jwtService(TradePulseProperties properties) {
        return new JwtService(properties);
    }

    @Bean
    JwtAuthenticationFilter jwtAuthenticationFilter(
            JwtService jwtService,
            UserRepository userRepository,
            JsonMapper jsonMapper) {
        return new JwtAuthenticationFilter(jwtService, userRepository, jsonMapper);
    }

    @Bean
    CorsConfigurationSource corsConfigurationSource(TradePulseProperties properties) {
        CorsConfiguration configuration = new CorsConfiguration();
        configuration.setAllowedOrigins(properties.cors().allowedOrigins());
        configuration.setAllowedMethods(List.of("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"));
        configuration.setAllowedHeaders(List.of("*"));
        configuration.setAllowCredentials(true);

        UrlBasedCorsConfigurationSource source = new UrlBasedCorsConfigurationSource();
        source.registerCorsConfiguration("/**", configuration);
        return source;
    }

    @Bean
    SecurityFilterChain securityFilterChain(
            HttpSecurity http,
            JwtAuthenticationFilter jwtAuthenticationFilter,
            JsonMapper jsonMapper) throws Exception {
        AuthenticationEntryPoint entryPoint = (request, response, authException) -> {
            response.setStatus(HttpServletResponse.SC_UNAUTHORIZED);
            response.setContentType(MediaType.APPLICATION_JSON_VALUE);
            jsonMapper.writeValue(
                    response.getOutputStream(),
                    new ErrorResponse(ErrorCode.UNAUTHORIZED.name(), "Authentication required"));
        };

        http
                .csrf(csrf -> csrf.disable())
                .cors(Customizer.withDefaults())
                .sessionManagement(session ->
                        session.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
                .authorizeHttpRequests(auth -> auth
                        // SSE / async completion re-dispatches without JWT re-bind; initial request already auth'd.
                        .dispatcherTypeMatchers(DispatcherType.ASYNC, DispatcherType.ERROR)
                        .permitAll()
                        .requestMatchers(
                                HttpMethod.POST,
                                "/api/v1/auth/register",
                                "/api/v1/auth/login",
                                "/api/v1/auth/refresh")
                        .permitAll()
                        .requestMatchers("/actuator/health", "/actuator/info")
                        .permitAll()
                        .requestMatchers("/internal/v1/marketdata/binance-futures/**")
                        .permitAll()
                        .requestMatchers("/internal/v1/marketdata/crypto/**")
                        .permitAll()
                        .requestMatchers("/internal/v1/marketdata/trading-filters/**")
                        .permitAll()
                        .requestMatchers("/internal/v1/risk/evaluate")
                        .permitAll()
                        .requestMatchers(
                                "/internal/v1/execution/admission",
                                "/internal/v1/execution/admission/consume",
                                "/internal/v1/execution/protections/actions")
                        .permitAll()
                        .requestMatchers("/internal/v1/zones/**")
                        .permitAll()
                        .requestMatchers("/ws/marketdata")
                        .permitAll()
                        .requestMatchers("/mcp", "/mcp/**")
                        .authenticated()
                        .requestMatchers("/sse", "/sse/**", "/message", "/message/**")
                        .authenticated()
                        .requestMatchers("/api/v1/**")
                        .authenticated()
                        // 指标端点暴露运行细节，必须登录：health / info 仍保持公开
                        .requestMatchers("/actuator/metrics", "/actuator/metrics/**")
                        .authenticated()
                        .anyRequest()
                        .permitAll())
                .exceptionHandling(ex -> ex.authenticationEntryPoint(entryPoint))
                .addFilterBefore(jwtAuthenticationFilter, UsernamePasswordAuthenticationFilter.class);

        return http.build();
    }
}
