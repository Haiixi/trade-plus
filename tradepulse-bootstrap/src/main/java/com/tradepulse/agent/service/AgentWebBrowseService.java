package com.tradepulse.agent.service;

import java.net.InetAddress;
import java.net.URI;
import java.net.URLDecoder;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.springframework.http.HttpStatus;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Service;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;
import org.springframework.web.client.RestClientResponseException;

import com.tradepulse.config.TradePulseProperties;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * Agent tools for online search + page reading.
 *
 * <p>Search uses DuckDuckGo Instant Answer + HTML results (no API key). Fetch strips HTML to
 * plain text with SSRF guards against private/link-local targets.
 */
@Service
public class AgentWebBrowseService {

    private static final JsonMapper MAPPER = JsonMapper.builder().build();
    private static final Pattern RESULT_BLOCK =
            Pattern.compile(
                    "(?is)<a[^>]*class=\"result__a\"[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>"
                            + ".*?(?:class=\"result__snippet\"[^>]*>(.*?)</(?:a|td|div)>|$)");
    private static final Pattern TITLE_TAG =
            Pattern.compile("(?is)<title[^>]*>(.*?)</title>");
    private static final Pattern SCRIPT_STYLE =
            Pattern.compile("(?is)<(script|style|noscript|svg|iframe)[^>]*>.*?</\\1>");
    private static final Pattern TAG = Pattern.compile("(?is)<[^>]+>");
    private static final Pattern WHITESPACE = Pattern.compile("[ \\t\\x0B\\f\\r]+");
    private static final Pattern MULTI_NL = Pattern.compile("\\n{3,}");

    private final RestClient restClient;
    private final boolean enabled;
    private final int maxResults;
    private final int maxFetchChars;

    public AgentWebBrowseService(TradePulseProperties properties) {
        TradePulseProperties.AgentWeb web =
                properties.agent() == null || properties.agent().web() == null
                        ? new TradePulseProperties.AgentWeb(null, null, null, null)
                        : properties.agent().web();
        this.enabled = Boolean.TRUE.equals(web.enabled());
        this.maxResults = web.maxResults();
        this.maxFetchChars = web.maxFetchChars();
        Duration timeout = web.timeout() == null ? Duration.ofSeconds(15) : web.timeout();
        HttpClient httpClient =
                HttpClient.newBuilder()
                        .connectTimeout(timeout)
                        .followRedirects(HttpClient.Redirect.NORMAL)
                        .build();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory(httpClient);
        factory.setReadTimeout(timeout);
        this.restClient =
                RestClient.builder()
                        .requestFactory(factory)
                        .defaultHeader(
                                "User-Agent",
                                "Mozilla/5.0 (compatible; TradePulseAgent/1.0; +https://tradepulse.local)")
                        .defaultHeader("Accept-Language", "zh-CN,zh;q=0.9,en;q=0.8")
                        .build();
    }

    public Map<String, Object> search(String query, Integer limit) {
        ensureEnabled();
        String q = requireQuery(query);
        int safeLimit = limit == null ? maxResults : Math.min(Math.max(limit, 1), 10);

        Map<String, Object> ddg = duckDuckGoInstant(q);
        List<Map<String, Object>> hits = new ArrayList<>();
        Object abstractText = ddg.get("abstract");
        Object abstractUrl = ddg.get("abstractUrl");
        @SuppressWarnings("unchecked")
        List<Map<String, Object>> related = (List<Map<String, Object>>) ddg.getOrDefault("related", List.of());
        for (Map<String, Object> item : related) {
            if (hits.size() >= safeLimit) {
                break;
            }
            hits.add(item);
        }
        if (hits.size() < safeLimit) {
            for (Map<String, Object> item : duckDuckGoHtml(q, safeLimit)) {
                if (hits.size() >= safeLimit) {
                    break;
                }
                String url = String.valueOf(item.getOrDefault("url", ""));
                boolean dup =
                        hits.stream().anyMatch(h -> url.equals(String.valueOf(h.getOrDefault("url", ""))));
                if (!dup && !url.isBlank()) {
                    hits.add(item);
                }
            }
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("query", q);
        out.put("provider", "duckduckgo");
        if (abstractText != null && !String.valueOf(abstractText).isBlank()) {
            out.put("abstract", abstractText);
            if (abstractUrl != null) {
                out.put("abstractUrl", abstractUrl);
            }
        }
        out.put("hits", hits);
        return out;
    }

    public Map<String, Object> fetch(String url, Integer maxChars) {
        ensureEnabled();
        URI uri = validatePublicHttpUrl(url);
        int cap =
                maxChars == null
                        ? maxFetchChars
                        : Math.min(Math.max(maxChars, 500), Math.max(maxFetchChars, 500));
        String body;
        try {
            body =
                    restClient
                            .get()
                            .uri(uri)
                            .header("Accept", "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8")
                            .retrieve()
                            .body(String.class);
        } catch (RestClientResponseException ex) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "web_fetch HTTP " + ex.getStatusCode().value())
                    .withMessageZh("网页抓取失败（HTTP " + ex.getStatusCode().value() + "）");
        } catch (RestClientException ex) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "web_fetch failed: " + ex.getMessage())
                    .withMessageZh("网页抓取失败：" + ex.getMessage());
        }
        if (body == null || body.isBlank()) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR, HttpStatus.BAD_GATEWAY, "web_fetch returned empty body")
                    .withMessageZh("网页抓取返回空内容");
        }
        String title = extractTitle(body);
        String text = htmlToText(body);
        boolean truncated = text.length() > cap;
        if (truncated) {
            text = text.substring(0, cap) + "\n…[truncated]";
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("url", uri.toString());
        out.put("title", title);
        out.put("text", text);
        out.put("chars", text.length());
        out.put("truncated", truncated);
        return out;
    }

    private Map<String, Object> duckDuckGoInstant(String query) {
        try {
            String raw =
                    restClient
                            .get()
                            .uri(
                                    uriBuilder ->
                                            uriBuilder
                                                    .scheme("https")
                                                    .host("api.duckduckgo.com")
                                                    .path("/")
                                                    .queryParam("q", query)
                                                    .queryParam("format", "json")
                                                    .queryParam("no_html", "1")
                                                    .queryParam("skip_disambig", "1")
                                                    .build())
                            .retrieve()
                            .body(String.class);
            if (raw == null || raw.isBlank()) {
                return Map.of("related", List.of());
            }
            JsonNode root = MAPPER.readTree(raw);
            Map<String, Object> out = new LinkedHashMap<>();
            String abs = textOrNull(root.path("AbstractText"));
            if (abs != null) {
                out.put("abstract", abs);
                out.put("abstractUrl", textOrNull(root.path("AbstractURL")));
            }
            List<Map<String, Object>> related = new ArrayList<>();
            collectRelated(root.path("RelatedTopics"), related, maxResults);
            out.put("related", related);
            return out;
        } catch (Exception ex) {
            return Map.of("related", List.of());
        }
    }

    private void collectRelated(JsonNode node, List<Map<String, Object>> out, int limit) {
        if (node == null || !node.isArray()) {
            return;
        }
        for (JsonNode item : node) {
            if (out.size() >= limit) {
                return;
            }
            if (item.has("Topics")) {
                collectRelated(item.path("Topics"), out, limit);
                continue;
            }
            String text = textOrNull(item.path("Text"));
            String url = textOrNull(item.path("FirstURL"));
            if (text == null || url == null) {
                continue;
            }
            Map<String, Object> hit = new LinkedHashMap<>();
            hit.put("title", text.length() > 120 ? text.substring(0, 117) + "…" : text);
            hit.put("url", url);
            hit.put("snippet", text);
            out.add(hit);
        }
    }

    private List<Map<String, Object>> duckDuckGoHtml(String query, int limit) {
        try {
            String encoded = URLEncoder.encode(query, StandardCharsets.UTF_8);
            String raw =
                    restClient
                            .get()
                            .uri("https://html.duckduckgo.com/html/?q=" + encoded)
                            .header("Accept", "text/html")
                            .retrieve()
                            .body(String.class);
            if (raw == null || raw.isBlank()) {
                return List.of();
            }
            List<Map<String, Object>> hits = new ArrayList<>();
            Matcher matcher = RESULT_BLOCK.matcher(raw);
            while (matcher.find() && hits.size() < limit) {
                String href = decodeHtml(matcher.group(1));
                String title = stripTags(decodeHtml(matcher.group(2))).trim();
                String snippet =
                        matcher.group(3) == null
                                ? ""
                                : stripTags(decodeHtml(matcher.group(3))).trim();
                String url = unwrapDuckDuckGoRedirect(href);
                if (url == null || title.isBlank()) {
                    continue;
                }
                Map<String, Object> hit = new LinkedHashMap<>();
                hit.put("title", title);
                hit.put("url", url);
                hit.put("snippet", snippet);
                hits.add(hit);
            }
            return hits;
        } catch (Exception ex) {
            return List.of();
        }
    }

    static String unwrapDuckDuckGoRedirect(String href) {
        if (href == null || href.isBlank()) {
            return null;
        }
        String value = href.trim();
        if (value.startsWith("//")) {
            value = "https:" + value;
        }
        try {
            URI uri = URI.create(value);
            String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
            if (host.contains("duckduckgo.com") && uri.getRawQuery() != null) {
                for (String part : uri.getRawQuery().split("&")) {
                    int eq = part.indexOf('=');
                    if (eq <= 0) {
                        continue;
                    }
                    String key = URLDecoder.decode(part.substring(0, eq), StandardCharsets.UTF_8);
                    if ("uddg".equals(key)) {
                        return URLDecoder.decode(part.substring(eq + 1), StandardCharsets.UTF_8);
                    }
                }
            }
            if ("http".equalsIgnoreCase(uri.getScheme()) || "https".equalsIgnoreCase(uri.getScheme())) {
                return uri.toString();
            }
        } catch (Exception ignored) {
            return null;
        }
        return null;
    }

    static URI validatePublicHttpUrl(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "url is required")
                    .withMessageZh("url 不能为空");
        }
        URI uri;
        try {
            uri = URI.create(raw.trim());
        } catch (Exception ex) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "invalid url")
                    .withMessageZh("url 格式不合法");
        }
        String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
        if (!"http".equals(scheme) && !"https".equals(scheme)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "url must be http(s)")
                    .withMessageZh("url 必须是 http(s) 地址");
        }
        String host = uri.getHost();
        if (host == null || host.isBlank()) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "url host required")
                    .withMessageZh("url 缺少主机名");
        }
        String hostLower = host.toLowerCase(Locale.ROOT);
        if ("localhost".equals(hostLower)
                || hostLower.endsWith(".localhost")
                || hostLower.endsWith(".local")
                || "metadata.google.internal".equals(hostLower)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "url host not allowed")
                    .withMessageZh("url 主机不被允许");
        }
        try {
            for (InetAddress address : InetAddress.getAllByName(host)) {
                if (address.isAnyLocalAddress()
                        || address.isLoopbackAddress()
                        || address.isLinkLocalAddress()
                        || address.isSiteLocalAddress()
                        || address.isMulticastAddress()) {
                    throw new ApiException(
                            ErrorCode.VALIDATION_ERROR,
                            HttpStatus.BAD_REQUEST,
                            "url resolves to private/local address")
                            .withMessageZh("url 解析到内网 / 本机地址，不允许访问");
                }
            }
        } catch (ApiException ex) {
            throw ex;
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "url host could not be resolved")
                    .withMessageZh("url 主机名无法解析");
        }
        return uri;
    }

    static String htmlToText(String html) {
        String cleaned = SCRIPT_STYLE.matcher(html).replaceAll(" ");
        cleaned = cleaned.replaceAll("(?is)<br\\s*/?>", "\n");
        cleaned = cleaned.replaceAll("(?is)</p>", "\n");
        cleaned = cleaned.replaceAll("(?is)</div>", "\n");
        cleaned = cleaned.replaceAll("(?is)</li>", "\n");
        cleaned = cleaned.replaceAll("(?is)</h[1-6]>", "\n");
        cleaned = TAG.matcher(cleaned).replaceAll(" ");
        cleaned = decodeHtml(cleaned);
        cleaned = WHITESPACE.matcher(cleaned).replaceAll(" ");
        cleaned = MULTI_NL.matcher(cleaned).replaceAll("\n\n");
        return cleaned.trim();
    }

    private static String extractTitle(String html) {
        Matcher matcher = TITLE_TAG.matcher(html);
        if (!matcher.find()) {
            return null;
        }
        String title = stripTags(decodeHtml(matcher.group(1))).trim();
        return title.isBlank() ? null : title;
    }

    private static String stripTags(String value) {
        return TAG.matcher(value == null ? "" : value).replaceAll(" ").trim();
    }

    private static String decodeHtml(String value) {
        if (value == null) {
            return "";
        }
        return value
                .replace("&amp;", "&")
                .replace("&lt;", "<")
                .replace("&gt;", ">")
                .replace("&quot;", "\"")
                .replace("&#39;", "'")
                .replace("&nbsp;", " ");
    }

    private static String textOrNull(JsonNode node) {
        if (node == null || node.isNull() || node.isMissingNode()) {
            return null;
        }
        String value = node.asString();
        return value == null || value.isBlank() ? null : value.trim();
    }

    private void ensureEnabled() {
        if (!enabled) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "agent web tools disabled")
                    .withMessageZh("Agent 联网工具未启用");
        }
    }

    private static String requireQuery(String query) {
        if (query == null || query.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "query is required")
                    .withMessageZh("query 不能为空");
        }
        String q = query.trim();
        if (q.length() > 300) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "query too long")
                    .withMessageZh("query 过长（最多 300 个字符）");
        }
        return q;
    }
}
