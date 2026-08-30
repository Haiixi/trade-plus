package com.tradepulse.support;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.env.EnvironmentPostProcessor;
import org.springframework.core.env.ConfigurableEnvironment;

/**
 * Refuse boot if the datasource URL points at the shared/prod host.
 * Tests must use Testcontainers ({@code jdbc:tc:...}).
 */
public final class RefuseSharedDatasourceEnvironmentPostProcessor implements EnvironmentPostProcessor {

    static final String FORBIDDEN_HOST = "117.72.111.152";

    @Override
    public void postProcessEnvironment(
            ConfigurableEnvironment environment, SpringApplication application) {
        String url = firstNonBlank(
                environment.getProperty("spring.datasource.url"),
                environment.getProperty("SPRING_DATASOURCE_URL"));
        if (url != null && url.contains(FORBIDDEN_HOST)) {
            throw new IllegalStateException(
                    "Refusing to start against shared/prod datasource ("
                            + FORBIDDEN_HOST
                            + "). Tests must use Testcontainers; set SPRING_DATASOURCE_URL"
                            + " only for real deploy environments.");
        }
    }

    private static String firstNonBlank(String a, String b) {
        if (a != null && !a.isBlank()) {
            return a;
        }
        if (b != null && !b.isBlank()) {
            return b;
        }
        return null;
    }
}
