package com.tradepulse.config;

import java.time.Duration;
import java.util.List;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "tradepulse")
public record TradePulseProperties(
        String contractVersion,
        PythonRuntime pythonRuntime,
        Jwt jwt,
        Cors cors,
        Marketdata marketdata,
        CnPostMarket cnPostMarket,
        Agent agent,
        Account account
) {
    public TradePulseProperties {
        if (marketdata == null) {
            marketdata = new Marketdata(null, null, null, null, null);
        }
        if (cnPostMarket == null) {
            cnPostMarket = new CnPostMarket(false, null);
        }
        if (agent == null) {
            agent = new Agent(null, null);
        }
        if (account == null) {
            account = new Account(null);
        }
    }

    public record PythonRuntime(String baseUrl) {}
    public record Jwt(String secret, Duration accessTtl, Duration refreshTtl) {}
    public record Cors(List<String> allowedOrigins) {}

    public record Marketdata(
            String binanceRestBaseUrl,
            String binanceFuturesRestBaseUrl,
            String okxRestBaseUrl,
            String sinaKlineBaseUrl,
            String eastMoneyKlineBaseUrl) {
        public Marketdata {
            if (binanceRestBaseUrl == null || binanceRestBaseUrl.isBlank()) {
                binanceRestBaseUrl = "https://api.binance.com";
            }
            if (binanceFuturesRestBaseUrl == null || binanceFuturesRestBaseUrl.isBlank()) {
                binanceFuturesRestBaseUrl = "https://fapi.binance.com";
            }
            if (okxRestBaseUrl == null || okxRestBaseUrl.isBlank()) {
                okxRestBaseUrl = "https://www.okx.com";
            }
            if (sinaKlineBaseUrl == null || sinaKlineBaseUrl.isBlank()) {
                sinaKlineBaseUrl = "https://quotes.sina.cn";
            }
            if (eastMoneyKlineBaseUrl == null || eastMoneyKlineBaseUrl.isBlank()) {
                eastMoneyKlineBaseUrl = "https://push2his.eastmoney.com";
            }
        }
    }

    public record CnPostMarket(boolean enabled, String cron) {
        public CnPostMarket {
            if (cron == null || cron.isBlank()) {
                cron = "0 0 16 * * MON-FRI";
            }
        }
    }

    /** 账户管理（需求 §3.6）：平台出口 IP 列表，供交易所 API 绑定 IP 的用户复制。 */
    public record Account(List<String> egressIps) {
        public Account {
            if (egressIps == null) {
                egressIps = List.of();
            }
        }
    }

    public record Agent(Llm llm, AgentWeb web) {
        public Agent {
            if (llm == null) {
                llm = new Llm(null, null, null, null, null);
            }
            if (web == null) {
                web = new AgentWeb(null, null, null, null);
            }
        }
    }

    public record Llm(String baseUrl, String apiKey, String model, String path, Duration timeout) {
        public Llm {
            if (model == null || model.isBlank()) {
                model = "gpt-4o-mini";
            }
            if (path == null || path.isBlank()) {
                path = "/v1/chat/completions";
            }
            if (timeout == null) {
                timeout = Duration.ofSeconds(180);
            }
        }

        public boolean enabled() {
            return baseUrl != null && !baseUrl.isBlank() && apiKey != null && !apiKey.isBlank();
        }
    }

    /** Online search / page fetch for agent tools (DuckDuckGo + HTTP GET). */
    public record AgentWeb(Boolean enabled, Integer maxResults, Integer maxFetchChars, Duration timeout) {
        public AgentWeb {
            if (enabled == null) {
                enabled = Boolean.TRUE;
            }
            if (maxResults == null || maxResults < 1) {
                maxResults = 5;
            }
            if (maxFetchChars == null || maxFetchChars < 500) {
                maxFetchChars = 12_000;
            }
            if (timeout == null) {
                timeout = Duration.ofSeconds(15);
            }
        }
    }
}
