package com.tradepulse.chart.service;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.chart.api.ChartApiException;
import com.tradepulse.chart.domain.ChartArtifact;
import com.tradepulse.chart.dto.request.ChartHistoryRequest;
import com.tradepulse.chart.dto.request.CompileChartStudyRequest;
import com.tradepulse.chart.dto.request.CreateChartSessionRequest;
import com.tradepulse.chart.repo.ChartArtifactRepository;
import com.tradepulse.chart.service.ChartPythonClient.ComputeOutcome;
import com.tradepulse.chart.service.ChartPythonClient.Point;
import com.tradepulse.chart.service.ChartSession.ChartBar;
import com.tradepulse.chart.service.ChartSessionRegistry.Replay;
import com.tradepulse.chart.support.ChartBarClock;
import com.tradepulse.indicator.domain.CustomIndicator;
import com.tradepulse.indicator.dto.response.CustomIndicatorSeriesResponse;
import com.tradepulse.indicator.repo.CustomIndicatorRepository;
import com.tradepulse.indicator.service.IndicatorRuntimeClient;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.service.CandleService;
import com.tradepulse.marketdata.support.Intervals;

import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 图表研究编排：编译私有产物、创建会话（一次性完成校验 + 计算，全部成功后才登记可见）、
 * 快照与释放。所有外部 Python 调用都在任何数据库事务之外（本类不标 @Transactional，
 * 与 CustomIndicatorService 的做法一致）。
 *
 * <p>交易隔离：仅依赖 auth/marketdata/indicator/config/web，不触碰 strategy/paper/exchange
 * 等交易包，也不写任何交易表——图表研究只产出可视信号。
 */
@Slf4j
@Service
public class ChartStudyService {

    private static final int MAX_SOURCE_BYTES = 256 * 1024;
    private static final int MAX_STUDIES = 8;
    private static final int MAX_LIMIT = 2000;
    private static final int DEFAULT_LIMIT = 300;
    private static final Pattern INSTANCE_ID_PATTERN = Pattern.compile("^[A-Za-z][A-Za-z0-9_-]{0,31}$");
    // 两种诊断格式：图表校验器的 "(line N)" 与转译器的 "line N, column C: ..." / "line N: ..."
    /** timeframe 参数：空串表示跟随图表，非空是 15m / 1h / 1D 这类表达式。 */
    private static final Pattern TIMEFRAME_PATTERN = Pattern.compile("^(?:\\d{1,4}[mhHdDwW]|[1-9]\\d{0,3}|[DWM])$");
    private static final Pattern LINE_PATTERN =
            Pattern.compile("\\(line (\\d+)\\)|(?:^|[^\\d])line (\\d+)(?=[:,])", Pattern.MULTILINE);
    private static final String DEFAULT_COLOR = "#7a6ff0";
    private static final double DEFAULT_FILL_OPACITY = 0.1;
    private static final Set<String> HISTORY_PAGE_EXCLUDED_OBJECT_TYPES = Set.of(
            "orderBlock",
            "fvgUp",
            "fvgDown",
            "premiumZone",
            "discountZone",
            "equilibrium",
            "prevDayHigh",
            "prevDayLow",
            "prevWeekHigh",
            "prevWeekLow",
            "prevMonthHigh",
            "prevMonthLow",
            "prevDayHighPreview",
            "prevDayLowPreview",
            "prevWeekHighPreview",
            "prevWeekLowPreview",
            "prevMonthHighPreview",
            "prevMonthLowPreview");

    private final ChartArtifactRepository artifactRepository;
    private final CustomIndicatorRepository indicatorRepository;
    private final ChartStrategySourcePort strategySourcePort;
    private final CandleService candleService;
    private final InstrumentRepository instrumentRepository;
    private final ChartPythonClient pythonClient;
    private final IndicatorRuntimeClient runtimeClient;
    private final ChartSessionRegistry registry;
    private final JsonMapper jsonMapper;
    private final int maxComputedBars;
    private final int objectStudyLookback;
    private final int maxArtifactsPerUser;
    /** on|off：只提供收盘行情的市场/部署可关掉盘中预览（快照 capabilities 与 /preview 同步生效）。 */
    private final String currentBarPreviewMode;

    public ChartStudyService(
            ChartArtifactRepository artifactRepository,
            CustomIndicatorRepository indicatorRepository,
            ChartStrategySourcePort strategySourcePort,
            CandleService candleService,
            InstrumentRepository instrumentRepository,
            ChartPythonClient pythonClient,
            IndicatorRuntimeClient runtimeClient,
            ChartSessionRegistry registry,
            JsonMapper jsonMapper,
            @Value("${tradepulse.chart-studies.max-computed-bars:5000}") int maxComputedBars,
            @Value("${tradepulse.chart-studies.object-study-lookback:2000}") int objectStudyLookback,
            @Value("${tradepulse.chart-studies.max-artifacts-per-user:200}") int maxArtifactsPerUser,
            @Value("${tradepulse.chart-studies.current-bar-preview:on}") String currentBarPreviewMode) {
        this.artifactRepository = artifactRepository;
        this.indicatorRepository = indicatorRepository;
        this.strategySourcePort = strategySourcePort;
        this.candleService = candleService;
        this.instrumentRepository = instrumentRepository;
        this.pythonClient = pythonClient;
        this.runtimeClient = runtimeClient;
        this.registry = registry;
        this.jsonMapper = jsonMapper;
        this.maxComputedBars = maxComputedBars;
        this.objectStudyLookback = objectStudyLookback;
        this.maxArtifactsPerUser = maxArtifactsPerUser;
        this.currentBarPreviewMode = currentBarPreviewMode;
    }

    // ------------------------------------------------------------------
    // 编译

    public record CompileResult(boolean cacheHit, Map<String, Object> body) {}

    public CompileResult compile(Long userId, CompileChartStudyRequest request) {
        if (request.schemaVersion() == null || request.schemaVersion() != 2) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "schemaVersion must be 2")
                    .withMessageZh("schemaVersion 必须为 2");
        }
        String studyKind = normalizeStudyKind(request.studyKind());
        String language = request.language();
        if (language == null || language.isBlank()) {
            throw new ChartApiException("VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "language is required")
                    .withMessageZh("language 不能为空");
        }
        boolean pine = "pine".equalsIgnoreCase(language);
        if (!pine && !"python".equalsIgnoreCase(language)) {
            throw compilerUnavailable();
        }
        String sourceText = requireSource(request.sourceText());
        // Pine 导入：缓存键与产物摘要都按**原稿**算，落库的是转译后的 Python（AC-06）
        String pineDigest = pine ? sha256Hex(sourceText) : null;
        String digest = pine ? pineDigest : sha256Hex(sourceText);
        String kind = studyKind.toUpperCase();

        // 编译缓存：同属主 + kind + language + 摘要的产物已存在 → 直接复用，不再调用 Python。
        ChartArtifact existing =
                artifactRepository
                        .findByUserIdAndKindAndLanguageAndSourceDigest(userId, kind, "PYTHON", digest)
                        .orElse(null);
        if (existing != null) {
            return new CompileResult(true, compileResponse(existing, studyKind));
        }
        // 产物数量上限：缓存命中不受限，只有真要新建产物时才判定（超出 → 429 可重试）
        if (artifactRepository.findByUserIdOrderByCreatedAtDesc(userId).size() >= maxArtifactsPerUser) {
            throw new ChartApiException(
                    "RATE_LIMITED",
                    HttpStatus.TOO_MANY_REQUESTS,
                    "chart artifact limit of " + maxArtifactsPerUser
                            + " reached; delete unused artifacts first",
                    true)
                    .withMessageZh(
                            "图表产物数量已达上限 " + maxArtifactsPerUser
                                    + "，请先删除不再使用的产物");
        }

        String executableSource = sourceText;
        if (pine) {
            executableSource = transpilePineStrategy(sourceText);
        }

        ChartPythonClient.ValidateOutcome outcome = pythonClient.validate(executableSource);
        if (outcome.isUnavailable()) {
            throw new ChartApiException(
                    "UPSTREAM_ERROR", HttpStatus.BAD_GATEWAY, outcome.message(), true)
                    .withMessageZh("图表编译服务暂不可用：" + outcome.message());
        }
        if (outcome.isFailed()) {
            String message = outcome.message();
            throw new ChartApiException(
                    "VALIDATION_FAILED",
                    HttpStatus.UNPROCESSABLE_ENTITY,
                    message,
                    null,
                    null,
                    List.of(ChartApiException.diagnostic("VALIDATION_FAILED", "error", message, extractLine(message))),
                    false)
                    .withMessageZh("脚本校验未通过：" + message);
        }
        JsonNode meta = outcome.meta();
        if (pine) {
            // 记录原稿摘要与实际执行的转译产物，便于追溯"手工 vs 自动"同一源码版本
            tools.jackson.databind.node.ObjectNode enriched = (tools.jackson.databind.node.ObjectNode) meta;
            enriched.put("pineSourceDigest", pineDigest);
            enriched.put("pineSourceChars", sourceText.length());
            meta = enriched;
        }
        ChartArtifact artifact =
                new ChartArtifact(
                        UUID.randomUUID(),
                        userId,
                        kind,
                        meta.path("name").asString("chart study"),
                        "PYTHON",
                        executableSource,
                        digest,
                        meta.path("overlay").asBoolean(false),
                        meta.path("warmup").asInt(0),
                        meta,
                        Instant.now());
        return new CompileResult(false, compileResponse(artifactRepository.save(artifact), studyKind));
    }

    /** Pine v5 策略原稿 → 图表策略脚本；失败按带源行的诊断返回 422。 */
    private String transpilePineStrategy(String sourceText) {
        IndicatorRuntimeClient.ChartTranspileOutcome outcome = runtimeClient.transpileChartStrategy(sourceText);
        if (outcome.upstream()) {
            throw new ChartApiException("UPSTREAM_ERROR", HttpStatus.BAD_GATEWAY, outcome.error(), true)
                    .withMessageZh("Pine 转译服务暂不可用：" + outcome.error());
        }
        if (!outcome.ok()) {
            throw new ChartApiException(
                    "VALIDATION_FAILED",
                    HttpStatus.UNPROCESSABLE_ENTITY,
                    outcome.error(),
                    null,
                    null,
                    List.of(ChartApiException.diagnostic("VALIDATION_FAILED", "error", outcome.error(), extractLine(outcome.error()))),
                    false)
                    .withMessageZh("Pine 脚本转译失败：" + outcome.error());
        }
        return outcome.sourceText();
    }

    private static String normalizeStudyKind(String studyKind) {
        if (studyKind == null) {
            throw new ChartApiException("VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "studyKind is required")
                    .withMessageZh("studyKind 不能为空");
        }
        if ("indicator".equalsIgnoreCase(studyKind)) {
            return "indicator";
        }
        if ("strategy".equalsIgnoreCase(studyKind)) {
            return "strategy";
        }
        throw new ChartApiException(
                "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "studyKind must be indicator or strategy")
                .withMessageZh("studyKind 仅支持 indicator 或 strategy");
    }

    private static ChartApiException compilerUnavailable() {
        return new ChartApiException(
                "COMPILER_UNAVAILABLE",
                HttpStatus.UNPROCESSABLE_ENTITY,
                "only language=python is supported in this build",
                null,
                null,
                List.of(ChartApiException.diagnostic(
                        "COMPILER_UNAVAILABLE", "error", "only language=python is supported in this build", null)),
                false)
                .withMessageZh("当前构建仅支持 language=python");
    }

    private static String requireSource(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "sourceText must not be blank")
                    .withMessageZh("sourceText 不能为空");
        }
        if (raw.getBytes(StandardCharsets.UTF_8).length > MAX_SOURCE_BYTES) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "sourceText exceeds 256KB limit")
                    .withMessageZh("sourceText 超过 256KB 上限");
        }
        return raw;
    }

    private Map<String, Object> compileResponse(ChartArtifact artifact, String studyKind) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", 2);
        out.put("artifactId", artifact.getPublicId().toString());
        out.put("studyKind", studyKind);
        // Pine 导入的产物：源码语言是 pine，落库的是转译后的 Python
        String pineDigest = artifact.getMeta().path("pineSourceDigest").asString("");
        boolean fromPine = !pineDigest.isBlank();
        out.put("language", fromPine ? "pine" : artifact.getLanguage().toLowerCase());
        out.put("generatedLanguage", artifact.getLanguage().toLowerCase());
        out.put("status", "ready");
        out.put("name", artifact.getName());
        out.put("sourceDigest", artifact.getSourceDigest());
        if (fromPine) {
            out.put("pineSourceDigest", pineDigest);
        }
        out.put("requiredCapabilities", requiredCapabilitiesOf(artifact.getMeta()));
        out.put("meta", artifact.getMeta());
        out.put("createdAt", artifact.getCreatedAt());
        return out;
    }

    private static List<String> requiredCapabilitiesOf(JsonNode meta) {
        List<String> out = new ArrayList<>();
        JsonNode array = meta.path("requiredCapabilities");
        if (array.isArray()) {
            for (JsonNode item : array) {
                out.add(item.asString(""));
            }
        }
        return out;
    }

    // ------------------------------------------------------------------
    // 产物列表

    public Map<String, Object> listArtifacts(Long userId) {
        List<Map<String, Object>> items = new ArrayList<>();
        // 用户私有产物在前（新→旧），平台内置产物在后：items[0] 始终是用户最新编译产物
        for (ChartArtifact artifact :
                artifactRepository.findByUserIdOrPlatformTrueOrderByPlatformAscCreatedAtDesc(userId)) {
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("artifactId", artifact.getPublicId().toString());
            item.put("studyKind", artifact.getKind().toLowerCase());
            item.put("name", artifact.getName());
            item.put("sourceDigest", artifact.getSourceDigest());
            item.put("requiredCapabilities", requiredCapabilitiesOf(artifact.getMeta()));
            item.put("overlay", artifact.isOverlay());
            item.put("warmup", artifact.getWarmup());
            // 参数声明随列表下发，行情页据此渲染改参输入（与 compile 响应的 meta.params 同源）
            item.put("params", artifact.getMeta().path("params"));
            item.put("isPlatform", artifact.isPlatform());
            item.put("builtinKey", artifact.getBuiltinKey());
            item.put("createdAt", artifact.getCreatedAt());
            items.add(item);
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("items", items);
        return out;
    }

    // ------------------------------------------------------------------
    // 会话

    public record CreationResult(boolean replayed, Map<String, Object> snapshot, String sessionId) {}

    public CreationResult createSession(Long userId, byte[] rawBody, String idempotencyKey) {
        if (rawBody == null || rawBody.length == 0) {
            throw new ChartApiException("VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "request body is required")
                    .withMessageZh("请求体不能为空");
        }
        String body = new String(rawBody, StandardCharsets.UTF_8);
        String bodyDigest = sha256Hex(body);
        boolean keyed = idempotencyKey != null && !idempotencyKey.isBlank();
        if (keyed) {
            Replay replay = registry.replay(userId, idempotencyKey, bodyDigest);
            if (replay.isConflict()) {
                throw new ChartApiException(
                        "CONFLICT",
                        HttpStatus.CONFLICT,
                        "Idempotency-Key was already used with a different request body")
                        .withMessageZh("Idempotency-Key 已被不同的请求体使用过");
            }
            if (!replay.isMiss()) {
                replay.session().touch();
                return new CreationResult(true, snapshotWithHistoryFlag(replay.session()), replay.sessionId());
            }
        }
        CreateChartSessionRequest request;
        try {
            request = jsonMapper.readValue(body, CreateChartSessionRequest.class);
        } catch (Exception ex) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "malformed JSON request body")
                    .withMessageZh("请求体不是合法 JSON");
        }
        ChartSession session = buildSession(userId, request);
        if (!registry.register(session)) {
            throw new ChartApiException(
                    "RATE_LIMITED",
                    HttpStatus.TOO_MANY_REQUESTS,
                    "chart session limit of " + ChartSessionRegistry.MAX_SESSIONS_PER_USER + " reached",
                    true)
                    .withMessageZh("图表会话数量已达上限 " + ChartSessionRegistry.MAX_SESSIONS_PER_USER);
        }
        if (keyed) {
            registry.putIdempotencyIfAbsent(userId, idempotencyKey, bodyDigest, session.sessionId());
        }
        return new CreationResult(false, snapshotWithHistoryFlag(session), session.sessionId());
    }

    public Map<String, Object> snapshot(Long userId, String sessionId) {
        ChartSession session = registry.findOwned(userId, sessionId);
        if (session == null) {
            throw new ChartApiException("NOT_FOUND", HttpStatus.NOT_FOUND, "Chart session not found")
                    .withMessageZh("图表会话不存在");
        }
        session.touch();
        return snapshotWithHistoryFlag(session);
    }

    /** 快照 + 准确的 {@code page.hasMore}（发布窗口之前是否还有 bar，客户端据此决定是否翻历史）。 */
    private Map<String, Object> snapshotWithHistoryFlag(ChartSession session) {
        Map<String, Object> snapshot = session.snapshot();
        Object page = snapshot.get("page");
        if (page instanceof LinkedHashMap<?, ?> mutable) {
            @SuppressWarnings("unchecked")
            Map<String, Object> pageOut = (Map<String, Object>) mutable;
            pageOut.put("hasMore", hasHistoryBefore(session));
        }
        return snapshot;
    }

    /**
     * 历史翻页：返回 {@code [fromInclusive, toExclusive)} 内的 bar 与点。
     *
     * <p>每个请求都从「页之前的预热窗口」重新计算（与创建会话同一 {@link #computeAll} 例程），
     * 因此历史页与整段计算在同一行情输入上一致；不依赖进程内的运行时检查点，也不改写会话
     * 状态（历史页只读）。{@code snapshotToken} 绑定会话/epoch/revision，过期 → 410。
     */
    public Map<String, Object> history(Long userId, String sessionId, byte[] rawBody) {
        ChartSession session = registry.findOwned(userId, sessionId);
        if (session == null) {
            throw new ChartApiException("NOT_FOUND", HttpStatus.NOT_FOUND, "Chart session not found")
                    .withMessageZh("图表会话不存在");
        }
        if (rawBody == null || rawBody.length == 0) {
            throw new ChartApiException("VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "request body is required")
                    .withMessageZh("请求体不能为空");
        }
        ChartHistoryRequest request;
        try {
            request = jsonMapper.readValue(new String(rawBody, StandardCharsets.UTF_8), ChartHistoryRequest.class);
        } catch (Exception ex) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "malformed JSON request body")
                    .withMessageZh("请求体不是合法 JSON");
        }
        if (request.schemaVersion() != null && request.schemaVersion() != 2) {
            throw new ChartApiException("VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "schemaVersion must be 2")
                    .withMessageZh("schemaVersion 必须为 2");
        }
        String token = request.snapshotToken();
        if (token == null || token.isBlank()) {
            throw new ChartApiException("VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "snapshotToken is required")
                    .withMessageZh("snapshotToken 不能为空");
        }
        int limit = request.limit() == null ? DEFAULT_LIMIT : request.limit();
        if (limit < 1 || limit > MAX_LIMIT) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "limit must be within 1..2000")
                    .withMessageZh("limit 必须在 1..2000 范围内");
        }
        boolean hasCursor = request.cursor() != null && !request.cursor().isBlank();
        boolean hasBoundary = request.beforeExclusive() != null && !request.beforeExclusive().isBlank();
        if (hasCursor && hasBoundary) {
            throw new ChartApiException(
                    "VALIDATION_ERROR",
                    HttpStatus.BAD_REQUEST,
                    "cursor and beforeExclusive are mutually exclusive")
                    .withMessageZh("cursor 与 beforeExclusive 不能同时使用");
        }
        if (!hasCursor && !hasBoundary) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "beforeExclusive or cursor is required")
                    .withMessageZh("必须提供 beforeExclusive 或 cursor");
        }

        synchronized (session.lock()) {
            // token 绑定 epoch/revision：重算换代或收盘推进后旧 token 失效（客户端应重新拉快照）
            if (!token.equals(session.snapshotToken())) {
                throw new ChartApiException(
                        "SNAPSHOT_EXPIRED",
                        HttpStatus.GONE,
                        "snapshotToken no longer matches the session; reload the snapshot",
                        null,
                        null,
                        true)
                        .withMessageZh("snapshotToken 已与会话不匹配，请重新加载快照");
            }
            Instant before = hasCursor
                    ? decodeHistoryCursor(request.cursor())
                    : parseHistoryBoundary(request.beforeExclusive());
            // 下界：钉住 historyStart 的会话不得越过起点；未钉住的会话可翻到行情起点
            Instant sessionStart = session.pinnedHistoryStart();
            if (sessionStart != null && !sessionStart.isBefore(before)) {
                // 已经翻到历史起点之前：空页 + nextCursor=null，让客户端停止
                return historyPage(session, before, before, List.of(), List.of(), null);
            }
            List<ResolvedStudy> resolved = new ArrayList<>();
            int warmupWindow = 0;
            for (ChartSession.ChartStudy study : session.studies()) {
                ResolvedStudy r = reResolve(userId, study);
                resolved.add(r);
                warmupWindow = Math.max(warmupWindow, r.warmup);
            }
            int readBudget = Math.min(maxComputedBars, limit + warmupWindow);
            // 取数用 from+to 区间查询（Between 两端含），必须再过滤一次 openTime < before：
            // 历史页是左开右开边界 [fromInclusive, toExclusive)，绝不能把发布窗口首根带进来。
            List<ChartBar> loaded =
                    toChartBars(
                                    candleService.loadBarsForCompute(
                                            session.instrumentId(),
                                            session.interval(),
                                            sessionStart,
                                            before,
                                            readBudget),
                                    session.interval())
                            .stream()
                            .filter(bar -> bar.openTime().isBefore(before))
                            .toList();
            if (loaded.isEmpty()) {
                return historyPage(session, before, before, List.of(), List.of(), null);
            }
            int publishedCount = Math.min(limit, loaded.size());
            ComputedWindow window = computeAll(resolved, loaded, publishedCount, false);
            List<ChartBar> pageBars = window.bars().subList(window.firstPublishedIndex(), window.bars().size());
            Instant fromInclusive = pageBars.get(0).openTime();
            // 还有更早的 bar 吗？用一次 2 根的有界探测判断（区间查询两端含，必须再严格过滤，
            // 否则会把本页首根算成「更早的 bar」而永远返回游标）。未钉住 start 时可翻到行情起点。
            boolean more =
                    candleService
                            .loadBarsForCompute(
                                    session.instrumentId(),
                                    session.interval(),
                                    sessionStart,
                                    fromInclusive,
                                    2)
                            .stream()
                            .map(candle -> toChartBar(candle, session.interval()))
                            .anyMatch(bar -> bar.openTime().isBefore(fromInclusive));
            String nextCursor = more ? encodeHistoryCursor(fromInclusive) : null;
            return historyPage(session, fromInclusive, before, pageBars, window.studies(), nextCursor);
        }
    }

    /** 组装历史页响应（字段见 API 文档「历史翻页与释放」）。 */
    private Map<String, Object> historyPage(
            ChartSession session,
            Instant fromInclusive,
            Instant toExclusive,
            List<ChartBar> pageBars,
            List<ChartSession.ChartStudy> studies,
            String nextCursor) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", 2);
        out.put("sessionId", session.sessionId());
        out.put("epoch", session.epoch());
        out.put("revision", session.revision());
        out.put("asOf", session.dataAsOf() == null ? null : ChartBarClock.format(session.dataAsOf()));
        out.put("snapshotToken", session.snapshotToken());
        out.put("snapshotTokenIssued", session.snapshotToken());
        Map<String, Object> range = new LinkedHashMap<>();
        range.put("fromInclusive", pageBars.isEmpty() ? null : ChartBarClock.format(fromInclusive));
        range.put("toExclusive", ChartBarClock.format(toExclusive));
        out.put("range", range);
        out.put("nextCursor", nextCursor);
        List<Map<String, Object>> candles = new ArrayList<>();
        for (ChartBar bar : pageBars) {
            candles.add(bar.toSnapshotRow());
        }
        out.put("candles", candles);
        List<Map<String, Object>> studyFragments = new ArrayList<>();
        for (ChartSession.ChartStudy study : studies) {
            Map<String, Object> fragment = study.materialised();
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("instanceId", study.instanceId());
            Map<String, Object> points = new LinkedHashMap<>();
            Object series = fragment.get("series");
            if (series instanceof List<?> seriesList) {
                for (Object item : seriesList) {
                    if (item instanceof Map<?, ?> seriesMap) {
                        points.put(
                                String.valueOf(seriesMap.get("id")),
                                seriesMap.get("points") == null ? List.of() : seriesMap.get("points"));
                    }
                }
            }
            row.put("points", points);
            row.put("objects", filterHistoryPageObjects(fragment.get("objects"), fromInclusive, toExclusive));
            row.put("events", fragment.getOrDefault("events", List.of()));
            studyFragments.add(row);
        }
        out.put("studies", studyFragments);
        return out;
    }

    /**
     * 过滤历史翻页窗口产出的对象：历史页在截断窗口上独立重算，窗口末尾的当下状态/易失效对象
     * （前日/周/月高低、订单块、FVG、强弱高低、溢价折价区等）不可泄漏回图面；只保留真正
     * 属于 {@code [fromInclusive, toExclusive)} 的已完成有限历史对象与页内单点标签。
     */
    public static List<Object> filterHistoryPageObjects(
            Object rawObjects, Instant fromInclusive, Instant toExclusive) {
        if (!(rawObjects instanceof List<?> list)
                || list.isEmpty()
                || fromInclusive == null
                || toExclusive == null) {
            return List.of();
        }
        List<Object> filtered = new ArrayList<>();
        for (Object item : list) {
            if (!(item instanceof Map<?, ?> obj)) {
                continue;
            }
            Object status = obj.get("status");
            if (status != null && "deleted".equals(String.valueOf(status))) {
                continue;
            }
            String type = obj.get("type") == null ? "" : String.valueOf(obj.get("type"));
            if (HISTORY_PAGE_EXCLUDED_OBJECT_TYPES.contains(type)) {
                continue;
            }
            String id = obj.get("id") == null ? "" : String.valueOf(obj.get("id"));
            if (id.startsWith("trailing-")
                    || id.startsWith("zone:")
                    || id.startsWith("prev:")
                    || id.startsWith("lookahead:prev:")) {
                continue;
            }
            Map<?, ?> meta = obj.get("meta") instanceof Map<?, ?> m ? m : null;
            if (meta != null && Boolean.TRUE.equals(meta.get("trailing"))) {
                continue;
            }
            boolean pointOnly = meta != null && Boolean.TRUE.equals(meta.get("pointOnly"));
            if (pointOnly) {
                Instant anchor = parseObjectInstant(obj.get("anchorTime"));
                if (anchor != null && !anchor.isBefore(fromInclusive) && anchor.isBefore(toExclusive)) {
                    filtered.add(obj);
                }
            } else {
                Instant inv = parseObjectInstant(obj.get("invalidateTime"));
                if (inv != null && !inv.isBefore(fromInclusive) && inv.isBefore(toExclusive)) {
                    filtered.add(obj);
                }
            }
        }
        return filtered;
    }

    private static Instant parseObjectInstant(Object raw) {
        if (raw == null) {
            return null;
        }
        if (raw instanceof Instant instant) {
            return instant;
        }
        String text = String.valueOf(raw);
        if (text.isBlank()) {
            return null;
        }
        try {
            return ChartBarClock.parse(text);
        } catch (Exception ex) {
            return null;
        }
    }

    /**
     * 发布窗口之前是否还有可翻的 bar（快照 page.hasMore 用）。
     *
     * <p>下界是会话钉住的历史起点（未钉住则不限）；不能拿「当前窗口首根」当下的界——
     * 收盘折叠加窗后窗口首根会前移，但行情里更早的 bar 依然可以翻。
     */
    private boolean hasHistoryBefore(ChartSession session) {
        if (session.computedBars().isEmpty()) {
            return false;
        }
        Instant firstPublished = session.computedBars().get(session.firstPublishedIndex()).openTime();
        return candleService
                .loadBarsForCompute(
                        session.instrumentId(), session.interval(), session.pinnedHistoryStart(), firstPublished, 2)
                .stream()
                .map(candle -> toChartBar(candle, session.interval()))
                .anyMatch(bar -> bar.openTime().isBefore(firstPublished));
    }

    private static Instant parseHistoryBoundary(String text) {
        try {
            return ChartBarClock.parse(text);
        } catch (Exception ex) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "beforeExclusive is not a valid instant")
                    .withMessageZh("beforeExclusive 不是合法的时间格式");
        }
    }

    /** 游标 = 下一个排他边界的 base64url 编码（不透明、可校验、不泄露其他信息）。 */
    static String encodeHistoryCursor(Instant boundary) {
        return "cur_" + Base64.getUrlEncoder()
                .withoutPadding()
                .encodeToString(ChartBarClock.format(boundary).getBytes(StandardCharsets.UTF_8));
    }

    static Instant decodeHistoryCursor(String cursor) {
        if (cursor == null || !cursor.startsWith("cur_")) {
            throw new ChartApiException("VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "cursor is not valid")
                    .withMessageZh("cursor 不合法");
        }
        try {
            String decoded =
                    new String(
                            Base64.getUrlDecoder().decode(cursor.substring(4)), StandardCharsets.UTF_8);
            return ChartBarClock.parse(decoded);
        } catch (Exception ex) {
            throw new ChartApiException("VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "cursor is not valid")
                    .withMessageZh("cursor 不合法");
        }
    }

    /**
     * 未收盘 bar 预览（AC-10）：对会话里的每个 artifact study 从「上次收盘检查点」只算这根 bar，
     * 返回预览事件/点/对象，**不写回会话状态、不涨 revision、不广播**；v1 指标暂不参与预览。
     */
    /** 部署级开关：off 表示只提供收盘行情，不提供盘中预览。 */
    boolean currentBarPreviewEnabled() {
        return !"off".equalsIgnoreCase(currentBarPreviewMode);
    }

    public Map<String, Object> previewSession(Long userId, String sessionId, JsonNode previewBar) {
        ChartSession session = registry.findOwned(userId, sessionId);
        if (session == null) {
            throw new ChartApiException("NOT_FOUND", HttpStatus.NOT_FOUND, "Chart session not found")
                    .withMessageZh("图表会话不存在");
        }
        if (!session.currentBarPreview() || !currentBarPreviewEnabled()) {
            throw new ChartApiException(
                    "PREVIEW_UNSUPPORTED",
                    HttpStatus.CONFLICT,
                    "current-bar preview is not offered by this deployment (close-only market)")
                    .withMessageZh("当前部署不提供未收盘 bar 预览（仅收盘行情）");
        }
        if (session.historical()) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "historical sessions do not support preview")
                    .withMessageZh("历史会话不支持预览");
        }
        Map<String, String> bar = new LinkedHashMap<>();
        for (String field : List.of("openTime", "closeTime", "open", "high", "low", "close", "volume")) {
            String value = previewBar.path(field).asString(null);
            if (value == null || value.isBlank()) {
                throw new ChartApiException(
                        "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "preview bar needs " + field)
                        .withMessageZh("预览 bar 缺少字段 " + field);
            }
            bar.put(field, value);
        }
        List<Map<String, Object>> studies = new ArrayList<>();
        synchronized (session.lock()) {
            for (ChartSession.ChartStudy study : session.studies()) {
                Object kind = study.sourceRef().get("kind");
                if (!"artifact".equals(kind)) {
                    continue;
                }
                Object rawId = study.sourceRef().get("artifactId");
                ChartArtifact artifact = null;
                if (rawId != null) {
                    try {
                        artifact = findOwnedOrPlatformArtifact(
                                userId, UUID.fromString(String.valueOf(rawId)));
                    } catch (ChartApiException ignored) {
                        artifact = null;
                    }
                }
                if (artifact == null) {
                    continue;
                }
                int warmup = study.warmup();
                List<ChartBar> computed = session.computedBars();
                int from = Math.max(0, computed.size() - warmup - 1);
                List<Map<String, String>> bars = new ArrayList<>();
                for (int i = from; i < computed.size(); i++) {
                    bars.add(pythonBar(computed.get(i)));
                }
                bars.add(bar);
                Map<String, Object> payload = new LinkedHashMap<>();
                payload.put("sourceText", artifact.getSourceText());
                payload.put("params", study.params());
                payload.put("closeState", study.pythonState());
                payload.put("bars", bars);
                payload.put("objectRegistry", study.materialised().get("objects"));
                Map<String, Object> preview = pythonClient.preview(payload);
                Map<String, Object> row = new LinkedHashMap<>();
                row.put("instanceId", study.instanceId());
                row.put("committed", preview.get("committed"));
                row.put("phase", preview.get("phase"));
                row.put("events", preview.get("events"));
                row.put("series", preview.get("series"));
                row.put("objects", preview.get("objects"));
                row.put("varip", preview.get("varip"));
                studies.add(row);
            }
        }
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("schemaVersion", 2);
        out.put("sessionId", sessionId);
        out.put("epoch", session.epoch());
        out.put("revision", session.revision());
        out.put("bar", bar);
        out.put("committed", false);
        out.put("studies", studies);
        return out;
    }
    public void deleteSession(Long userId, String sessionId) {
        if (!registry.delete(userId, sessionId)) {
            throw new ChartApiException("NOT_FOUND", HttpStatus.NOT_FOUND, "Chart session not found")
                    .withMessageZh("图表会话不存在");
        }
    }

    /** 删除产物并终止引用它的会话（AC-05 撤权重鉴权）。 */
    public record ArtifactDeletion(String artifactId, List<String> revokedSessions) {}

    /**
     * 删除用户私有产物：先终止所有引用它的会话（WS 收到 {@code chart.reset ARTIFACT_REVOKED}），
     * 再删产物。删除后同一源码再次编译会生成新产物（编译缓存键随行删除）。
     */
    public ArtifactDeletion deleteArtifact(Long userId, String artifactId) {
        UUID publicId;
        try {
            publicId = UUID.fromString(artifactId);
        } catch (IllegalArgumentException ex) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "artifactId is not a valid UUID")
                    .withMessageZh("artifactId 不是合法的 UUID");
        }
        ChartArtifact artifact = artifactRepository.findByUserIdAndPublicId(userId, publicId)
                .orElse(null);
        if (artifact == null) {
            // 平台内置产物只读：明确 403，引导用户走自己的编译副本
            if (artifactRepository.findByPublicIdAndPlatformTrue(publicId).isPresent()) {
                throw new ChartApiException(
                        "FORBIDDEN",
                        HttpStatus.FORBIDDEN,
                        "Platform built-in artifact is read-only and cannot be deleted")
                        .withMessageZh("平台内置产物只读，不能删除");
            }
            throw new ChartApiException("NOT_FOUND", HttpStatus.NOT_FOUND, "Chart artifact not found")
                    .withMessageZh("图表产物不存在");
        }
        List<String> revoked = new ArrayList<>();
        for (ChartSession session : registry.ownedSessions(userId)) {
            if (!session.referencesArtifact(artifactId)) {
                continue;
            }
            if (registry.revoke(userId, session.sessionId(), ChartSessionRegistry.RESET_ARTIFACT_REVOKED)) {
                revoked.add(session.sessionId());
            }
        }
        artifactRepository.delete(artifact);
        log.info("chart artifact deleted: artifactId={} revokedSessions={}", artifactId, revoked.size());
        return new ArtifactDeletion(artifactId, List.copyOf(revoked));
    }

    // ------------------------------------------------------------------
    // 收盘增量（ChartIncrementService 同包复用）

    /** 计算根数预算（增量折叠/重算共用同一上限）。 */
    int maxComputedBars() {
        return maxComputedBars;
    }

    /** 是否包含声明 {@code objects} 能力的 artifact study（如平台 SMC）。 */
    static boolean hasObjectStudy(List<ResolvedStudy> resolved) {
        if (resolved == null) {
            return false;
        }
        for (ResolvedStudy r : resolved) {
            if (r.artifact != null && requiredCapabilitiesOf(r.artifact.getMeta()).contains("objects")) {
                return true;
            }
        }
        return false;
    }

    /**
     * 未钉 {@code historyStart} 时的计算回看根数：
     * 非对象型会话保持 {@code limit + warmupWindow}；对象型会话扩展至
     * {@code min(maxComputedBars, max(limit + warmupWindow, objectStudyLookback))}，
     * 使更早未失效的订单块与摆动结构首屏即完整可见。
     */
    int unpinnedComputeBarCount(List<ResolvedStudy> resolved, int limit, int warmupWindow) {
        return unpinnedComputeBarCount(hasObjectStudy(resolved), limit, warmupWindow);
    }

    private int unpinnedComputeBarCount(boolean hasObjects, int limit, int warmupWindow) {
        int base = limit + warmupWindow;
        if (!hasObjects) {
            return base;
        }
        return Math.min(maxComputedBars, Math.max(base, objectStudyLookback));
    }

    /** 与未钉 {@code historyStart} 会话一致的计算窗口根数（供增量服务 rebase 复用）。 */
    int unpinnedWindowSize(ChartSession session) {
        int warmupWindow = 0;
        boolean hasObjects = false;
        for (ChartSession.ChartStudy study : session.studies()) {
            warmupWindow = Math.max(warmupWindow, study.warmup());
            if (!hasObjects
                    && study.sourceRef() != null
                    && "artifact".equals(study.sourceRef().get("kind"))) {
                Object rawId = study.sourceRef().get("artifactId");
                if (rawId != null) {
                    try {
                        ChartArtifact artifact = findOwnedOrPlatformArtifact(
                                session.userId(), UUID.fromString(String.valueOf(rawId)));
                        if (requiredCapabilitiesOf(artifact.getMeta()).contains("objects")) {
                            hasObjects = true;
                        }
                    } catch (ChartApiException | IllegalArgumentException ignored) {
                        // 来源不可用时由后续 rebase 的 reResolve 统一报错
                    }
                }
            }
        }
        return unpinnedComputeBarCount(hasObjects, session.limit(), warmupWindow);
    }

    ChartPythonClient pythonClient() {
        return pythonClient;
    }

    IndicatorRuntimeClient runtimeClient() {
        return runtimeClient;
    }

    /** 产物 META 声明的 series id 顺序（patch 的 series.point.upsert 按此排序）。 */
    static List<String> declaredSeriesIds(JsonNode meta) {
        List<String> out = new ArrayList<>();
        JsonNode array = meta.path("series");
        for (int i = 0; i < (array.isArray() ? array.size() : 0); i++) {
            out.add(array.get(i).path("id").asString(""));
        }
        return out;
    }

    /**
     * 按会话内已物化 study 的 sourceRef 回显重新解析来源（artifact / v1 indicator）。
     * 参数沿用创建时装配并校验过的生效参数（契约：参数在会话创建时固定）。来源已删除或
     * v1 指标不再 ACTIVE 时抛 ChartApiException，由增量服务映射为 chart.error。
     */
    ResolvedStudy reResolve(Long userId, ChartSession.ChartStudy existing) {
        Map<String, Object> echo = existing.sourceRef();
        String kind = String.valueOf(echo.get("kind"));
        CreateChartSessionRequest.Study study = rebuildStudyRef(existing, echo, kind);
        ResolvedStudy resolved;
        if ("artifact".equals(kind)) {
            UUID artifactId = UUID.fromString(String.valueOf(echo.get("artifactId")));
            ChartArtifact artifact = findOwnedOrPlatformArtifact(userId, artifactId);
            resolved = ResolvedStudy.ofArtifact(study, artifact);
        } else if ("strategy".equals(kind)) {
            UUID publicId = UUID.fromString(String.valueOf(echo.get("publicId")));
            int versionNo = Integer.parseInt(String.valueOf(echo.get("versionNo")));
            resolved = ResolvedStudy.ofStrategy(study, strategySourcePort.readSource(userId, publicId, versionNo));
        } else if ("indicator".equals(kind)) {
            UUID publicId = UUID.fromString(String.valueOf(echo.get("publicId")));
            CustomIndicator indicator =
                    indicatorRepository
                            .findByUserIdAndPublicId(userId, publicId)
                            .orElseThrow(
                                    () ->
                                            new ChartApiException(
                                                    "ARTIFACT_UNAVAILABLE",
                                                    HttpStatus.UNPROCESSABLE_ENTITY,
                                                    "indicator " + existing.instanceId()
                                                            + " is no longer available")
                                                    .withMessageZh(
                                                            "指标 " + existing.instanceId() + " 已不可用"));
            if (!"ACTIVE".equals(indicator.getStatus())) {
                throw new ChartApiException(
                        "ARTIFACT_UNAVAILABLE",
                        HttpStatus.UNPROCESSABLE_ENTITY,
                        "indicator " + existing.instanceId() + " is not ACTIVE")
                        .withMessageZh("指标 " + existing.instanceId() + " 不是 ACTIVE 状态");
            }
            resolved = ResolvedStudy.ofIndicator(study, indicator);
        } else {
            throw new ChartApiException(
                    "VALIDATION_ERROR",
                    HttpStatus.BAD_REQUEST,
                    "unsupported sourceRef.kind on existing study: " + kind)
                    .withMessageZh("已有 study 的 sourceRef.kind 不支持：" + kind);
        }
        resolved.effectiveParams = existing.params();
        return resolved;
    }

    /** 由已物化 study 重建请求形态的 Study（instanceId/paneId/sourceRef 回显/生效参数）。 */
    private static CreateChartSessionRequest.Study rebuildStudyRef(
            ChartSession.ChartStudy existing, Map<String, Object> echo, String kind) {
        UUID artifactId = "artifact".equals(kind)
                ? UUID.fromString(String.valueOf(echo.get("artifactId")))
                : null;
        UUID publicId = "indicator".equals(kind)
                ? UUID.fromString(String.valueOf(echo.get("publicId")))
                : null;
        return new CreateChartSessionRequest.Study(
                existing.instanceId(),
                new CreateChartSessionRequest.SourceRef(kind, artifactId, publicId, null),
                existing.params(),
                existing.paneId());
    }

    // ------------------------------------------------------------------
    // 会话构建：先全部校验，再一次性取数与计算，最后登记

    private ChartSession buildSession(Long userId, CreateChartSessionRequest request) {
        if (request.schemaVersion() == null || request.schemaVersion() != 2) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "schemaVersion must be 2")
                    .withMessageZh("schemaVersion 必须为 2");
        }
        String instrumentId = request.instrumentId();
        if (instrumentId == null || instrumentId.isBlank()) {
            throw new ChartApiException("VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "instrumentId is required")
                    .withMessageZh("instrumentId 不能为空");
        }
        Intervals.requireSupported(request.interval());
        Instrument instrument =
                instrumentRepository.findByInstrumentId(instrumentId).orElseThrow(
                        () -> new ChartApiException("NOT_FOUND", HttpStatus.NOT_FOUND, "Instrument not found")
                                .withMessageZh("品种不存在"));
        String mode = request.mode() == null || request.mode().isBlank() ? "confirmed" : request.mode();
        if (!"confirmed".equals(mode)) {
            throw new ChartApiException(
                    "MODE_UNAVAILABLE",
                    HttpStatus.UNPROCESSABLE_ENTITY,
                    "only mode=confirmed is available in this build")
                    .withMessageZh("当前构建仅支持 mode=confirmed");
        }
        int limit = request.limit() == null ? DEFAULT_LIMIT : request.limit();
        if (limit < 1 || limit > MAX_LIMIT) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "limit must be within 1..2000")
                    .withMessageZh("limit 必须在 1..2000 范围内");
        }
        Instant asOf = null;
        if (request.asOf() != null && !request.asOf().isBlank()) {
            try {
                asOf = ChartBarClock.parse(request.asOf());
            } catch (Exception ex) {
                throw new ChartApiException(
                        "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "asOf is not a valid instant")
                        .withMessageZh("asOf 不是合法的时间格式");
            }
            if (asOf.isAfter(Instant.now())) {
                throw new ChartApiException(
                        "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "asOf must not be in the future")
                        .withMessageZh("asOf 不能是未来时间");
            }
        }

        List<CreateChartSessionRequest.Study> studies = request.studies();
        if (studies == null || studies.isEmpty()) {
            throw new ChartApiException("VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "at least one study is required")
                    .withMessageZh("至少需要一个 study");
        }
        if (studies.size() > MAX_STUDIES) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "at most " + MAX_STUDIES + " studies per session")
                    .withMessageZh("每个会话最多 " + MAX_STUDIES + " 个 study");
        }
        Set<String> instanceIds = new HashSet<>();
        for (CreateChartSessionRequest.Study study : studies) {
            String instanceId = study.instanceId();
            if (instanceId == null || !INSTANCE_ID_PATTERN.matcher(instanceId).matches()) {
                throw new ChartApiException(
                        "VALIDATION_ERROR",
                        HttpStatus.BAD_REQUEST,
                        "instanceId must match ^[A-Za-z][A-Za-z0-9_-]{0,31}$")
                        .withMessageZh("instanceId 必须匹配 ^[A-Za-z][A-Za-z0-9_-]{0,31}$");
            }
            if (!instanceIds.add(instanceId)) {
                throw new ChartApiException(
                        "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "duplicate instanceId: " + instanceId)
                        .withMessageZh("instanceId 重复：" + instanceId);
            }
            String paneId = study.paneId() == null || study.paneId().isBlank() ? "main" : study.paneId();
            if (!"main".equals(paneId)) {
                throw new ChartApiException(
                        "UNSUPPORTED_CAPABILITY",
                        HttpStatus.UNPROCESSABLE_ENTITY,
                        "instance " + instanceId + " requests pane " + paneId
                                + " (only main is supported in this build)",
                        instanceId,
                        null,
                        false)
                        .withMessageZh(
                                "instance " + instanceId + " 请求了 pane " + paneId
                                        + "（当前构建仅支持 main）");
            }
        }

        // 1. 解析来源（strategy 一票否决整个请求；未知/他人来源统一 404）
        List<ResolvedStudy> resolved = new ArrayList<>();
        int warmupWindow = 0;
        for (CreateChartSessionRequest.Study study : studies) {
            ResolvedStudy r = resolveStudy(userId, study);
            resolved.add(r);
            warmupWindow = Math.max(warmupWindow, r.warmup);
        }

        // 2. 绘图能力检查（请求提供 rendererCapabilities 时）
        checkCapabilities(request.rendererCapabilities(), resolved);

        // 3. 参数校验（命名 key 与实例）
        for (ResolvedStudy r : resolved) {
            r.effectiveParams = resolveParams(r, r.study.params());
        }

        // 4. 取数（有界查询，读取仍在 CandleService 的只读事务内一致）与计算窗口裁剪
        int unpinnedBars = unpinnedComputeBarCount(resolved, limit, warmupWindow);
        List<ChartBar> computed =
                boundedWindow(instrumentId, request.interval(), asOf, request.historyStart(), unpinnedBars);

        // 5. 计算（Python 调用在任何事务之外）；创建与收盘增量重算共用同一窗口计算例程
        ComputedWindow window = computeAll(resolved, computed, limit, asOf != null);
        Instant pinnedStart =
                request.historyStart() == null || request.historyStart().isBlank()
                        ? null
                        : ChartBarClock.parse(request.historyStart());

        ChartSession session =
                new ChartSession(
                        UUID.randomUUID().toString(),
                        userId,
                        instrumentId,
                        request.interval(),
                        limit,
                        asOf != null,
                        asOf,
                        pinnedStart,
                        window.bars(),
                        window.firstPublishedIndex(),
                        window.studies(),
                        window.dataAsOf(),
                        ChartBarClock.calendarFor(instrument.getAssetClass()),
                        currentBarPreviewEnabled());
        return session;
    }

    /** 一次窗口计算的完整产物（创建与重算共用的「compute everything on a window」例程）。 */
    record ComputedWindow(
            List<ChartBar> bars,
            int firstPublishedIndex,
            List<ChartSession.ChartStudy> studies,
            Instant dataAsOf) {}

    /**
     * 对既有窗口完成全部 study 计算（Python 调用）。发布窗口 = 最新 min(limit, 窗口根数) 根，
     * 各 study 按 warmup 裁剪发布，事件按 anchorTime 对齐窗口下标。
     */
    ComputedWindow computeAll(
            List<ResolvedStudy> resolved,
            List<ChartBar> computed,
            int limit,
            boolean recordObjectHistory) {
        int publishedCount = Math.min(limit, computed.size());
        int firstPublishedIndex = computed.size() - publishedCount;
        Map<String, Integer> indexByOpenTime = new LinkedHashMap<>();
        for (int i = 0; i < computed.size(); i++) {
            indexByOpenTime.put(ChartBarClock.format(computed.get(i).openTime()), i);
        }
        List<ChartSession.ChartStudy> studyStates = new ArrayList<>();
        for (ResolvedStudy r : resolved) {
            studyStates.add(materialise(r, computed, firstPublishedIndex, indexByOpenTime, recordObjectHistory));
        }
        Instant dataAsOf =
                computed.stream().map(ChartBar::asOf).max(Instant::compareTo).orElse(null);
        return new ComputedWindow(computed, firstPublishedIndex, studyStates, dataAsOf);
    }

    /**
     * 有界取数与窗口裁剪（与旧的全量读 + 内存裁剪语义逐测试等价）：
     * <ul>
     *   <li>未钉 historyStart、无 asOf → 最新 unpinnedBars 根（非对象型为 limit + W，对象型扩展至 lookback）；</li>
     *   <li>未钉 historyStart、有 asOf → 最新 unpinnedBars + 1 根（openTime &lt; asOf），
     *       过滤 closeTime ≤ asOf 后取末尾 unpinnedBars 根（+1 覆盖跨越 asOf 的那一根）；</li>
     *   <li>钉住 historyStart → [historyStart, asOf] 范围内最新 maxComputedBars + 1 根；
     *       范围真实存在但超过预算 → 422 COMPUTATION_TOO_LARGE（不再全量加载历史）。</li>
     * </ul>
     */
    private List<ChartBar> boundedWindow(
            String instrumentId,
            String interval,
            Instant asOf,
            String historyStart,
            int unpinnedBars) {
        boolean pinned = historyStart != null && !historyStart.isBlank();
        if (!pinned && asOf == null) {
            List<ChartBar> bars =
                    toChartBars(candleService.loadBarsForCompute(instrumentId, interval, null, null, unpinnedBars), interval);
            return requireNonEmpty(trimTail(bars, unpinnedBars));
        }
        if (!pinned) {
            // 最新 unpinnedBars + 1 根（openTime < asOf），过滤 closeTime ≤ asOf 后取末尾 unpinnedBars 根
            List<ChartBar> bars =
                    toChartBars(candleService.loadBarsForCompute(instrumentId, interval, null, asOf, unpinnedBars + 1), interval);
            List<ChartBar> closed = bars.stream().filter(b -> !b.closeTime().isAfter(asOf)).toList();
            return requireNonEmpty(trimTail(closed, unpinnedBars));
        }
        Instant start;
        try {
            start = ChartBarClock.parse(historyStart);
        } catch (Exception ex) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "historyStart is not a valid instant")
                    .withMessageZh("historyStart 不是合法的时间格式");
        }
        List<ChartBar> read =
                toChartBars(candleService.loadBarsForCompute(instrumentId, interval, start, asOf, maxComputedBars + 1), interval);
        if (asOf != null) {
            read = read.stream().filter(b -> !b.closeTime().isAfter(asOf)).toList();
            if (read.isEmpty()) {
                // 与旧口径对齐：整段行情没有任何 bar 收盘于 asOf → HISTORICAL_VERSION_UNAVAILABLE；
                // 否则 historyStart 的 bar 不在（closeTime ≤ asOf）前缀里 → 按 historyStart 不存在处理
                if (!anyBarClosesAtOrBefore(instrumentId, interval, asOf)) {
                    throw historicalVersionUnavailable(
                            "no bar closes at or before asOf " + requestAsOfText(asOf),
                            "没有 bar 收盘于 asOf " + requestAsOfText(asOf) + " 之前");
                }
                throw historicalVersionUnavailable(
                        "historyStart " + historyStart + " is not an existing bar openTime",
                        "historyStart " + historyStart + " 不是已存在的 bar openTime");
            }
        } else if (read.isEmpty()) {
            throw historicalVersionUnavailable(
                    "no bars available for this instrument/interval",
                    "该品种 / 周期没有可用的 bar 数据");
        }
        int startIdx = -1;
        for (int i = 0; i < read.size(); i++) {
            if (read.get(i).openTime().equals(start)) {
                startIdx = i;
                break;
            }
        }
        if (startIdx < 0) {
            // 读窗口被预算截断（historyStart 早于窗口首根）或 historyStart 不存在；asOf 会话里
            // historyStart 的 bar 被 closeTime 过滤（asOf 落在该 bar 内）也按不存在处理（旧口径一致）
            boolean truncated = asOf == null && read.size() >= maxComputedBars + 1;
            ChartBar startBar = historyStartBar(instrumentId, interval, start);
            boolean startClosesInWindow =
                    startBar != null && (asOf == null || !startBar.closeTime().isAfter(asOf));
            if (truncated || (asOf != null && startClosesInWindow)) {
                throw new ChartApiException(
                        "COMPUTATION_TOO_LARGE",
                        HttpStatus.UNPROCESSABLE_ENTITY,
                        "computed window exceeds the " + maxComputedBars
                                + "-bar budget; pin historyStart to a later bar")
                        .withMessageZh(
                                "计算窗口超出 " + maxComputedBars
                                        + " 根预算，请把 historyStart 钉到更晚的一根 bar");
            }
            throw historicalVersionUnavailable(
                    "historyStart " + historyStart + " is not an existing bar openTime",
                    "historyStart " + historyStart + " 不是已存在的 bar openTime");
        }
        List<ChartBar> window = read.subList(startIdx, read.size());
        if (window.size() > maxComputedBars) {
            throw new ChartApiException(
                    "COMPUTATION_TOO_LARGE",
                    HttpStatus.UNPROCESSABLE_ENTITY,
                    "computed window of " + window.size() + " bars exceeds the "
                            + maxComputedBars + "-bar budget; pin historyStart to a later bar")
                    .withMessageZh(
                            "计算窗口 " + window.size() + " 根超出 " + maxComputedBars
                                    + " 根预算，请把 historyStart 钉到更晚的一根 bar");
        }
        return window;
    }

    /** 旧口径的最终空窗口校验（保持既有错误文案）。 */
    private static List<ChartBar> requireNonEmpty(List<ChartBar> bars) {
        if (bars.isEmpty()) {
            throw historicalVersionUnavailable(
                    "no bars available for this instrument/interval",
                    "该品种 / 周期没有可用的 bar 数据");
        }
        return bars;
    }

    private static List<ChartBar> trimTail(List<ChartBar> bars, int maxCount) {
        return bars.size() <= maxCount ? bars : bars.subList(bars.size() - maxCount, bars.size());
    }

    static List<ChartBar> toChartBars(List<Candle> candles, String interval) {
        return candles.stream().map(candle -> toChartBar(candle, interval)).toList();
    }

    /** 是否存在收盘于 asOf 之前的 bar（有界探测：最新两根 openTime &lt; asOf 的 bar）。 */
    private boolean anyBarClosesAtOrBefore(String instrumentId, String interval, Instant asOf) {
        return candleService.loadBarsForCompute(instrumentId, interval, null, asOf, 2).stream()
                .map(candle -> toChartBar(candle, interval))
                .anyMatch(bar -> !bar.closeTime().isAfter(asOf));
    }

    /** 精确探测 openTime == start 的那一根 bar（不存在返回 null；探针只取 1 根，代价有界）。 */
    private ChartBar historyStartBar(String instrumentId, String interval, Instant start) {
        List<ChartBar> probe =
                toChartBars(candleService.loadBarsForCompute(instrumentId, interval, start, start, 1), interval);
        if (!probe.isEmpty() && probe.get(0).openTime().equals(start)) {
            return probe.get(0);
        }
        return null;
    }

    /**
     * 产物解析：先查用户私有产物，再回退平台内置产物（所有登录用户可挂载 SMC / 超级趋势）。
     * 平台产物只读——不可删除、不可改写，只能作为 study 来源引用。
     */
    private ChartArtifact findOwnedOrPlatformArtifact(Long userId, UUID artifactId) {
        return artifactRepository
                .findByUserIdAndPublicId(userId, artifactId)
                .or(() -> artifactRepository.findByPublicIdAndPlatformTrue(artifactId))
                .orElseThrow(
                        () ->
                                new ChartApiException(
                                        "NOT_FOUND",
                                        HttpStatus.NOT_FOUND,
                                        "Chart artifact not found")
                                        .withMessageZh("图表产物不存在"));
    }

    private ResolvedStudy resolveStudy(Long userId, CreateChartSessionRequest.Study study) {
        CreateChartSessionRequest.SourceRef ref = study.sourceRef();
        if (ref == null || ref.kind() == null || ref.kind().isBlank()) {
            throw new ChartApiException(
                    "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "sourceRef.kind is required")
                    .withMessageZh("sourceRef.kind 不能为空");
        }
        String instanceId = study.instanceId();
        return switch (ref.kind()) {
            case "artifact" -> {
                if (ref.artifactId() == null) {
                    throw new ChartApiException(
                            "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "sourceRef.artifactId is required")
                            .withMessageZh("sourceRef.artifactId 不能为空");
                }
                ChartArtifact artifact = findOwnedOrPlatformArtifact(userId, ref.artifactId());
                yield ResolvedStudy.ofArtifact(study, artifact);
            }
            case "indicator" -> {
                if (ref.publicId() == null) {
                    throw new ChartApiException(
                            "VALIDATION_ERROR", HttpStatus.BAD_REQUEST, "sourceRef.publicId is required")
                            .withMessageZh("sourceRef.publicId 不能为空");
                }
                CustomIndicator indicator =
                        indicatorRepository
                                .findByUserIdAndPublicId(userId, ref.publicId())
                                .orElseThrow(
                                        () ->
                                                new ChartApiException(
                                                        "NOT_FOUND", HttpStatus.NOT_FOUND, "Indicator not found")
                                                        .withMessageZh("指标不存在"));
                if (!"ACTIVE".equals(indicator.getStatus())) {
                    throw new ChartApiException(
                            "ARTIFACT_UNAVAILABLE",
                            HttpStatus.UNPROCESSABLE_ENTITY,
                            "indicator is not ACTIVE (status " + indicator.getStatus() + ")",
                            instanceId,
                            null,
                            false)
                            .withMessageZh("指标不是 ACTIVE 状态（当前 " + indicator.getStatus() + "）");
                }
                yield ResolvedStudy.ofIndicator(study, indicator);
            }
            case "strategy" -> {
                if (ref.publicId() == null || ref.versionNo() == null) {
                    throw new ChartApiException(
                            "VALIDATION_ERROR",
                            HttpStatus.BAD_REQUEST,
                            "sourceRef.publicId and sourceRef.versionNo are required for strategy sources")
                            .withMessageZh("策略来源必须提供 sourceRef.publicId 与 sourceRef.versionNo");
                }
                yield ResolvedStudy.ofStrategy(
                        study, strategySourcePort.readSource(userId, ref.publicId(), ref.versionNo()));
            }
            default -> throw new ChartApiException(
                    "VALIDATION_ERROR",
                    HttpStatus.BAD_REQUEST,
                    "unsupported sourceRef.kind: " + ref.kind())
                    .withMessageZh("不支持的 sourceRef.kind：" + ref.kind());
        };
    }

    private static void checkCapabilities(List<String> rendererCapabilities, List<ResolvedStudy> resolved) {
        if (rendererCapabilities == null) {
            return;
        }
        Set<String> provided = new HashSet<>(rendererCapabilities);
        for (ResolvedStudy r : resolved) {
            List<String> missing = new ArrayList<>(r.requiredCapabilities);
            missing.removeIf(provided::contains);
            if (!missing.isEmpty()) {
                throw new ChartApiException(
                        "UNSUPPORTED_CAPABILITY",
                        HttpStatus.UNPROCESSABLE_ENTITY,
                        "renderer is missing required capabilities for instance " + r.study.instanceId(),
                        r.study.instanceId(),
                        missing.stream().sorted().toList(),
                        false)
                        .withMessageZh("渲染器缺少 instance " + r.study.instanceId() + " 所需的能力");
            }
        }
    }

    /** 参数装配：artifact 按 META params 声明，v1 按 paramsSchema；违规一律 400 并点名 key 与实例。 */
    /** bool / enum / color 参数：按声明类型解析，缺省用声明的默认值。 */
    private Object resolveNonNumericParam(ParamSpec spec, Object provided, String instanceId) {
        if ("bool".equals(spec.type())) {
            if (provided == null) {
                return "true".equals(spec.defaultText());
            }
            if (provided instanceof Boolean bool) {
                return bool;
            }
            if (provided instanceof Number number && (number.intValue() == 0 || number.intValue() == 1)) {
                return number.intValue() == 1;
            }
            throw paramError(spec.key(), instanceId, provided, "must be a boolean", " 必须是布尔值");
        }
        if ("color".equals(spec.type())) {
            String text = provided == null ? spec.defaultText() : String.valueOf(provided);
            if (text == null || !text.matches("^#[0-9A-Fa-f]{6}$")) {
                throw paramError(spec.key(), instanceId, provided, "must match #RRGGBB", " 必须匹配 #RRGGBB 格式");
            }
            return text.toUpperCase();
        }
        if ("timeframe".equals(spec.type())) {
            String text = provided == null ? spec.defaultText() : String.valueOf(provided);
            if (text == null) {
                text = "";
            }
            if (!text.isEmpty() && !TIMEFRAME_PATTERN.matcher(text).matches()) {
                throw paramError(spec.key(), instanceId, provided, "must be a timeframe like 15m or 1D", " 必须是 15m、1D 这类周期格式");
            }
            return text;
        }
        String text = provided == null ? spec.defaultText() : String.valueOf(provided);
        if (text == null || !spec.options().contains(text)) {
            throw paramError(spec.key(), instanceId, provided, "must be one of " + spec.options(), " 必须是 " + spec.options() + " 之一");
        }
        return text;
    }
    private Map<String, Object> resolveParams(ResolvedStudy r, Map<String, Object> raw) {
        Map<String, Object> effective = new LinkedHashMap<>();
        Set<String> declared = new HashSet<>();
        for (ParamSpec spec : r.paramSpecs) {
            declared.add(spec.key());
            Object provided = raw == null ? null : raw.get(spec.key());
            Object value;
            if (!spec.numeric()) {
                value = resolveNonNumericParam(spec, provided, r.study.instanceId());
                effective.put(spec.key(), value);
                continue;
            }
            if (provided == null) {
                value = "int".equals(spec.type()) ? (long) spec.defaultValue() : spec.defaultValue();
            } else {
                double number = toNumber(spec.key(), r.study.instanceId(), provided);
                if (!Double.isFinite(number)) {
                    throw paramError(spec.key(), r.study.instanceId(), provided, "is not a finite number", " 不是有限数值");
                }
                if ("int".equals(spec.type()) && number != Math.floor(number)) {
                    throw paramError(spec.key(), r.study.instanceId(), provided, "must be an integer", " 必须是整数");
                }
                if (spec.min() != null && number < spec.min()) {
                    throw paramError(spec.key(), r.study.instanceId(), provided, "below min " + spec.min(), " 不能小于最小值 " + spec.min());
                }
                if (spec.max() != null && number > spec.max()) {
                    throw paramError(spec.key(), r.study.instanceId(), provided, "above max " + spec.max(), " 不能大于最大值 " + spec.max());
                }
                value = "int".equals(spec.type()) ? (long) number : (Double) number;
            }
            effective.put(spec.key(), value);
        }
        if (raw != null) {
            for (String key : raw.keySet()) {
                if (!declared.contains(key)) {
                    throw new ChartApiException(
                            "VALIDATION_ERROR",
                            HttpStatus.BAD_REQUEST,
                            "unknown param " + key + " for instance " + r.study.instanceId())
                            .withMessageZh("instance " + r.study.instanceId() + " 不支持参数 " + key);
                }
            }
        }
        return effective;
    }

    private static double toNumber(String key, String instanceId, Object raw) {
        if (raw instanceof Number number) {
            return number.doubleValue();
        }
        if (raw instanceof String text) {
            try {
                return Double.parseDouble(text.trim());
            } catch (NumberFormatException ex) {
                throw paramError(key, instanceId, raw, "is not a number", " 不是数字");
            }
        }
        throw paramError(key, instanceId, raw, "is not a number", " 不是数字");
    }

    private static ChartApiException paramError(
            String key, String instanceId, Object value, String reason, String reasonZh) {
        return new ChartApiException(
                "VALIDATION_ERROR",
                HttpStatus.BAD_REQUEST,
                "invalid param " + key + "=" + value + " for instance " + instanceId + " (" + reason + ")")
                .withMessageZh("参数不合法：instance " + instanceId + " 的 " + key + "=" + value + reasonZh);
    }

    private static ChartApiException historicalVersionUnavailable(String message, String messageZh) {
        return new ChartApiException(
                "HISTORICAL_VERSION_UNAVAILABLE", HttpStatus.UNPROCESSABLE_ENTITY, message)
                .withMessageZh(messageZh);
    }

    private static String requestAsOfText(Instant asOf) {
        return ChartBarClock.format(asOf);
    }

    private static ChartBar toChartBar(Candle candle, String interval) {
        Instant openTime = candle.getOpenTime();
        return new ChartBar(
                openTime,
                ChartBarClock.closeTime(openTime, interval),
                candle.getOpen(),
                candle.getHigh(),
                candle.getLow(),
                candle.getClose(),
                candle.getVolume(),
                candle.getAsOf());
    }

    // ------------------------------------------------------------------
    // Study 物化

    ChartSession.ChartStudy materialise(
            ResolvedStudy r,
            List<ChartBar> computed,
            int firstPublishedIndex,
            Map<String, Integer> indexByOpenTime,
            boolean recordObjectHistory) {
        if (r.artifact != null) {
            return materialiseArtifactStudy(
                    r, computed, firstPublishedIndex, indexByOpenTime, recordObjectHistory);
        }
        if (r.strategyVersion != null) {
            return materialiseStrategyStudy(r, computed, firstPublishedIndex, indexByOpenTime);
        }
        return materialiseV1Study(r, computed, firstPublishedIndex, indexByOpenTime);
    }

    /**
     * 只读策略源（AC-05）：取固定版本的 source_text 计算逐 bar side 序列与方向变化事件，
     * 源码在应用内只读（不可通过图表修改），参数固定为空。
     */
    private ChartSession.ChartStudy materialiseStrategyStudy(
            ResolvedStudy r,
            List<ChartBar> computed,
            int firstPublishedIndex,
            Map<String, Integer> indexByOpenTime) {
        int warmup = r.warmup;
        List<Map<String, String>> bars = new ArrayList<>(computed.size());
        for (ChartBar bar : computed) {
            bars.add(v1Bar(bar));
        }
        // 策略预览需要足够的历史窗口做 Supertrend/结构确认；固定版本策略的
        // study warmup 是发布裁剪窗口（可能为 0），不能直接当 on_bar 的 bars 窗口。
        int strategyContextBars = Math.max(warmup, 300);
        IndicatorRuntimeClient.StrategySignalsOutcome outcome = runtimeClient.computeStrategySignals(
                r.strategyVersion.sourceText(), bars, Map.of(), strategyContextBars);
        if (outcome.error() != null) {
            throw new ChartApiException(
                    outcome.upstream() ? "UPSTREAM_ERROR" : "VALIDATION_ERROR",
                    outcome.upstream() ? HttpStatus.BAD_GATEWAY : HttpStatus.UNPROCESSABLE_ENTITY,
                    "study " + r.study.instanceId() + " failed: " + outcome.error(),
                    null,
                    null,
                    null,
                    outcome.upstream())
                    .withMessageZh("study " + r.study.instanceId() + " 计算失败：" + outcome.error());
        }
        Map<String, Integer> indexByTime = new LinkedHashMap<>();
        for (int i = 0; i < computed.size(); i++) {
            indexByTime.put(ChartBarClock.format(computed.get(i).openTime()), i);
        }
        List<Map<String, Object>> points = new ArrayList<>();
        for (Map<String, Object> row : outcome.points()) {
            String t = String.valueOf(row.get("openTime"));
            Integer index = indexByTime.get(t);
            if (index == null || index < warmup || index < firstPublishedIndex) {
                continue;
            }
            Map<String, Object> point = new LinkedHashMap<>();
            point.put("t", t);
            point.put("v", String.valueOf(row.get("values") instanceof Map<?, ?> values
                    ? values.get("side")
                    : 0));
            point.put("segmentId", null);
            points.add(point);
        }
        Map<String, Object> series = new LinkedHashMap<>();
        series.put("id", "side");
        series.put("kind", "line");
        series.put("title", "策略信号");
        series.put("visible", true);
        series.put("color", DEFAULT_COLOR);
        series.put("width", 1);
        series.put("points", points);
        List<Map<String, Object>> seriesFragments = new ArrayList<>();
        seriesFragments.add(series);
        List<Map<String, Object>> events = new ArrayList<>();
        for (Map<String, Object> row : outcome.events()) {
            String anchor = String.valueOf(row.get("anchorTime"));
            Integer index = indexByTime.get(anchor);
            if (index == null || index < firstPublishedIndex) {
                continue;
            }
            String kind = String.valueOf(row.get("kind"));
            Map<String, Object> event = new LinkedHashMap<>();
            event.put("id", kind + "@" + anchor);
            event.put("kind", kind);
            event.put("order", events.size());
            event.put("anchorTime", anchor);
            event.put("observedAt", computed.get(index).closeTime().toString());
            event.put("confirmedAt", computed.get(index).closeTime().toString());
            event.put("state", "confirmed");
            event.put("marker", markerForStrategyKind(kind));
            events.add(event);
        }
        Map<String, Object> fragment = new LinkedHashMap<>();
        fragment.put("instanceId", r.study.instanceId());
        fragment.put("paneId", r.paneId);
        fragment.put("sourceRef", r.sourceRefEcho());
        fragment.put("sourceDigest", sha256Hex(r.strategyVersion.sourceText()));
        fragment.put("status", "ready");
        fragment.put("params", Map.of());
        fragment.put("series", seriesFragments);
        fragment.put("fills", List.of());
        fragment.put("objects", List.of());
        fragment.put("events", events);
        return new ChartSession.ChartStudy(
                r.study.instanceId(),
                r.paneId,
                r.sourceRefEcho(),
                sha256Hex(r.strategyVersion.sourceText()),
                "ready",
                Map.of(),
                warmup,
                fragment,
                null,
                0,
                List.of());
    }

    private static Map<String, Object> markerForStrategyKind(String kind) {
        boolean longSide = kind.endsWith("Long");
        Map<String, Object> marker = new LinkedHashMap<>();
        marker.put("position", longSide ? "belowBar" : "aboveBar");
        marker.put("shape", longSide ? "labelUp" : "labelDown");
        marker.put("text", switch (kind) {
            case "openLong" -> "开多";
            case "openShort" -> "开空";
            case "closeLong" -> "平多";
            case "closeShort" -> "平空";
            default -> kind;
        });
        marker.put("size", "small");
        return marker;
    }

    /** artifact study：一次 compute 调用覆盖全部计算 bar（startState=null），按 warmup 裁剪发布。 */
    private ChartSession.ChartStudy materialiseArtifactStudy(
            ResolvedStudy r,
            List<ChartBar> computed,
            int firstPublishedIndex,
            Map<String, Integer> indexByOpenTime,
            boolean recordObjectHistory) {
        ChartArtifact artifact = r.artifact;
        JsonNode meta = artifact.getMeta();
        List<Map<String, String>> bars = new ArrayList<>(computed.size());
        for (ChartBar bar : computed) {
            bars.add(pythonBar(bar));
        }
        ComputeOutcome outcome =
                pythonClient.compute(
                        new ChartPythonClient.ComputeRequest(
                                artifact.getSourceText(),
                                r.effectiveParams,
                                null,
                                0,
                                0,
                                bars,
                                recordObjectHistory));
        if (outcome.isUserError()) {
            throw new ChartApiException(
                    "VALIDATION_ERROR",
                    HttpStatus.BAD_REQUEST,
                    "study " + r.study.instanceId() + " failed: " + outcome.message())
                    .withMessageZh("study " + r.study.instanceId() + " 计算失败：" + outcome.message());
        }
        if (outcome.isUnavailable()) {
            throw new ChartApiException(
                    "UPSTREAM_ERROR", HttpStatus.BAD_GATEWAY, outcome.message(), true)
                    .withMessageZh("图表计算服务暂不可用：" + outcome.message());
        }
        int warmup = r.warmup;
        // 每个 series：过滤出发布窗口内 compute index ≥ warmup 的点
        List<Map<String, Object>> seriesFragments = new ArrayList<>();
        JsonNode declaredSeries = meta.path("series");
        Map<String, List<Point>> computedPoints = outcome.series();
        for (int s = 0; s < (declaredSeries.isArray() ? declaredSeries.size() : 0); s++) {
            JsonNode declared = declaredSeries.get(s);
            String id = declared.path("id").asString("");
            seriesFragments.add(
                    seriesFragment(declared, computedPoints.get(id), computed, firstPublishedIndex, warmup));
        }
        List<Map<String, Object>> fillFragments = new ArrayList<>();
        JsonNode declaredFills = meta.path("fills");
        for (int f = 0; f < (declaredFills.isArray() ? declaredFills.size() : 0); f++) {
            JsonNode declared = declaredFills.get(f);
            Map<String, Object> fill = new LinkedHashMap<>();
            if (declared.has("id") && !declared.get("id").isNull()) {
                fill.put("id", declared.get("id").asString());
            }
            fill.put("a", declared.path("a").asString(""));
            fill.put("b", declared.path("b").asString(""));
            fill.put("gapPolicy", "intersection");
            Map<String, Object> style = new LinkedHashMap<>();
            style.put(
                    "color",
                    declared.has("color") && !declared.get("color").isNull()
                            ? declared.get("color").asString()
                            : DEFAULT_COLOR);
            style.put(
                    "opacity",
                    declared.has("opacity") && !declared.get("opacity").isNull()
                            ? declared.get("opacity").asDouble()
                            : DEFAULT_FILL_OPACITY);
            fill.put("style", style);
            fillFragments.add(fill);
        }
        List<Map<String, Object>> eventRows = new ArrayList<>();
        for (ChartPythonClient.Event event : outcome.events()) {
            Integer index = indexByOpenTime.get(event.anchorTime());
            if (index == null || index < warmup || index < firstPublishedIndex) {
                continue;
            }
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("id", event.id());
            row.put("kind", event.kind());
            row.put("order", event.order());
            row.put("anchorTime", event.anchorTime());
            row.put("observedAt", event.observedAt());
            row.put("confirmedAt", event.confirmedAt());
            row.put("state", event.state());
            row.put("marker", event.marker());
            eventRows.add(row);
        }
        Map<String, Object> fragment = new LinkedHashMap<>();
        fragment.put("instanceId", r.study.instanceId());
        fragment.put("paneId", r.paneId);
        fragment.put("sourceRef", r.sourceRefEcho());
        fragment.put("sourceDigest", artifact.getSourceDigest());
        fragment.put("status", hasPublishedBar(computed.size(), firstPublishedIndex, warmup) ? "ready" : "warmingUp");
        fragment.put("params", r.effectiveParams);
        fragment.put("series", seriesFragments);
        fragment.put("fills", fillFragments);
        // AC-08/AC-09：SMC/分析对象由 Python 侧校验并折叠（同 id 更新、deleted 撤销）
        fragment.put("objects", outcome.objects());
        // 历史回放：对象每次变化的版本（含 deleted 墓碑）；客户端按收盘游标还原，
        // 避免用会话终点几何回放时出现“未来的订单块/结构线/溢价区”。
        if (!outcome.objectHistory().isEmpty()) {
            fragment.put("objectHistory", outcome.objectHistory());
        }
        // AC-09：逐 bar 着色（openTime → #RRGGBB），客户端按时间合并到蜡烛数据
        fragment.put("candleColors", outcome.candleColors());
        fragment.put("events", eventRows);
        return new ChartSession.ChartStudy(
                r.study.instanceId(),
                r.paneId,
                r.sourceRefEcho(),
                artifact.getSourceDigest(),
                (String) fragment.get("status"),
                r.effectiveParams,
                warmup,
                fragment,
                outcome.state(),
                outcome.consumedCount(),
                List.of());
    }

    /** v1 指标适配：复用 compute(ctx) 批算，稀疏 na → null 点，line 序列按缺口换段。 */
    private ChartSession.ChartStudy materialiseV1Study(
            ResolvedStudy r,
            List<ChartBar> computed,
            int firstPublishedIndex,
            Map<String, Integer> indexByOpenTime) {
        CustomIndicator indicator = r.indicator;
        int warmup = indicator.getWarmup();
        List<String> seriesKeys =
                indicator.getSeries().stream().map(s -> String.valueOf(s.get("key"))).toList();
        // v1 输入 = 最后 (发布窗口 + warmup) 根计算 bar（与 CustomIndicatorService.series 同口径）
        int barCount = Math.min(computed.size(), (computed.size() - firstPublishedIndex) + warmup);
        List<Map<String, String>> bars = new ArrayList<>(barCount);
        for (int i = computed.size() - barCount; i < computed.size(); i++) {
            bars.add(v1Bar(computed.get(i)));
        }
        int publishedCount = computed.size() - firstPublishedIndex;
        IndicatorRuntimeClient.ComputeOutcome outcome =
                runtimeClient.compute(
                        indicator.getSourceText(), bars, r.effectiveParams, seriesKeys, publishedCount);
        if (outcome.error() != null) {
            if (outcome.upstream()) {
                throw new ChartApiException(
                        "UPSTREAM_ERROR", HttpStatus.BAD_GATEWAY, outcome.error(), true)
                        .withMessageZh("指标计算服务暂不可用：" + outcome.error());
            }
            throw new ChartApiException(
                    "VALIDATION_ERROR",
                    HttpStatus.BAD_REQUEST,
                    "study " + r.study.instanceId() + " failed: " + outcome.error())
                    .withMessageZh("study " + r.study.instanceId() + " 计算失败：" + outcome.error());
        }
        Map<String, Object> studyFragment = buildV1Fragment(r, outcome.points(), computed, firstPublishedIndex);
        return new ChartSession.ChartStudy(
                r.study.instanceId(),
                r.paneId,
                r.sourceRefEcho(),
                (String) studyFragment.get("sourceDigest"),
                (String) studyFragment.get("status"),
                r.effectiveParams,
                warmup,
                studyFragment,
                null,
                0,
                outcome.points());
    }

    /**
     * v1 study 的整段快照 fragment（创建与收盘增量共用）：稀疏点对齐到每个发布 bar——
     * v1 省略键（na）→ v:null；line 序列每遇缺口递增 segmentId（"s<n>"），histogram 恒为 "s1"。
     * v1 点的 openTime 统一经 {@code ChartBarClock.format(Instant.parse(...))} 归一化后再做
     * 连接键，避免亚秒时间戳静默错位。
     */
    Map<String, Object> buildV1Fragment(
            ResolvedStudy r,
            List<CustomIndicatorSeriesResponse.Point> outcomePoints,
            List<ChartBar> computed,
            int firstPublishedIndex) {
        CustomIndicator indicator = r.indicator;
        int warmup = indicator.getWarmup();
        Map<String, Map<String, String>> valuesByTime = new LinkedHashMap<>();
        for (CustomIndicatorSeriesResponse.Point point : outcomePoints) {
            valuesByTime.put(
                    ChartBarClock.format(Instant.parse(point.openTime())), point.values());
        }
        List<Map<String, Object>> seriesFragments = new ArrayList<>();
        for (Map<String, Object> spec : indicator.getSeries()) {
            String key = String.valueOf(spec.get("key"));
            String kind = String.valueOf(spec.getOrDefault("type", "line"));
            String color = spec.get("color") == null ? DEFAULT_COLOR : String.valueOf(spec.get("color"));
            List<Map<String, Object>> points = new ArrayList<>();
            int segment = 0;
            boolean inRun = false;
            for (int i = firstPublishedIndex; i < computed.size(); i++) {
                if (i < warmup) {
                    continue;
                }
                String t = ChartBarClock.format(computed.get(i).openTime());
                Map<String, String> values = valuesByTime.get(t);
                String v = values == null ? null : values.get(key);
                Map<String, Object> row = new LinkedHashMap<>();
                row.put("t", t);
                row.put("v", v);
                String segmentId;
                if (v == null) {
                    segmentId = null;
                    inRun = false;
                } else if ("histogram".equals(kind)) {
                    segmentId = "s1";
                } else {
                    if (!inRun) {
                        segment++;
                        inRun = true;
                    }
                    segmentId = "s" + segment;
                }
                row.put("segmentId", segmentId);
                points.add(row);
            }
            Map<String, Object> fragment = new LinkedHashMap<>();
            fragment.put("id", key);
            fragment.put("kind", kind);
            fragment.put("title", key);
            fragment.put("visible", true);
            fragment.put("gapPolicy", "segments");
            Map<String, Object> style = new LinkedHashMap<>();
            style.put("color", color);
            style.put("width", 1);
            fragment.put("style", style);
            fragment.put("points", points);
            seriesFragments.add(fragment);
        }
        Map<String, Object> studyFragment = new LinkedHashMap<>();
        studyFragment.put("instanceId", r.study.instanceId());
        studyFragment.put("paneId", r.paneId);
        studyFragment.put("sourceRef", r.sourceRefEcho());
        studyFragment.put("sourceDigest", sha256Hex(indicator.getSourceText()));
        studyFragment.put(
                "status",
                hasPublishedBar(computed.size(), firstPublishedIndex, warmup) ? "ready" : "warmingUp");
        studyFragment.put("params", r.effectiveParams);
        studyFragment.put("series", seriesFragments);
        studyFragment.put("fills", List.of());
        studyFragment.put("objects", List.of());
        studyFragment.put("events", List.of());
        return studyFragment;
    }

    /** 发布窗口内是否存在 compute index ≥ warmup 的 bar（决定 ready/warmingUp）。 */
    static boolean hasPublishedBar(int computedCount, int firstPublishedIndex, int warmup) {
        return Math.max(firstPublishedIndex, warmup) < computedCount;
    }

    private static Map<String, Object> seriesFragment(
            JsonNode declared,
            List<Point> points,
            List<ChartBar> computed,
            int firstPublishedIndex,
            int warmup) {
        Map<String, Object> fragment = new LinkedHashMap<>();
        fragment.put("id", declared.path("id").asString(""));
        fragment.put("kind", declared.path("kind").asString("line"));
        if (declared.has("title") && !declared.get("title").isNull()) {
            fragment.put("title", declared.get("title").asString());
        }
        fragment.put("visible", declared.path("visible").asBoolean(true));
        fragment.put("gapPolicy", "segments");
        Map<String, Object> style = new LinkedHashMap<>();
        style.put(
                "color",
                declared.has("color") && !declared.get("color").isNull()
                        ? declared.get("color").asString()
                        : DEFAULT_COLOR);
        style.put("width", declared.path("width").asInt(1));
        fragment.put("style", style);
        // Python 点按 t 对齐发布窗口（compute index ≥ warmup 才发布）
        Map<String, Point> pointByTime = new LinkedHashMap<>();
        if (points != null) {
            for (Point point : points) {
                pointByTime.put(point.t(), point);
            }
        }
        List<Map<String, Object>> rows = new ArrayList<>();
        for (int i = firstPublishedIndex; i < computed.size(); i++) {
            if (i < warmup) {
                continue;
            }
            String t = ChartBarClock.format(computed.get(i).openTime());
            Point point = pointByTime.get(t);
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("t", t);
            row.put("v", point == null ? null : point.v());
            row.put("segmentId", point == null ? null : point.segmentId());
            rows.add(row);
        }
        fragment.put("points", rows);
        return fragment;
    }

    // ------------------------------------------------------------------
    // Bar 装配

    /** Python 图表 worker 的 bar：恰好七个字符串字段（含 closeTime）。 */
    static Map<String, String> pythonBar(ChartBar bar) {
        Map<String, String> out = new LinkedHashMap<>();
        out.put("openTime", ChartBarClock.format(bar.openTime()));
        out.put("closeTime", ChartBarClock.format(bar.closeTime()));
        out.put("open", bar.open().toPlainString());
        out.put("high", bar.high().toPlainString());
        out.put("low", bar.low().toPlainString());
        out.put("close", bar.close().toPlainString());
        out.put("volume", bar.volume().toPlainString());
        return out;
    }

    /** v1 compute(ctx) 的 bar：不含 closeTime（与 CustomIndicatorService.toBars 同口径）。 */
    static Map<String, String> v1Bar(ChartBar bar) {
        Map<String, String> out = new LinkedHashMap<>();
        out.put("openTime", ChartBarClock.format(bar.openTime()));
        out.put("open", bar.open().toPlainString());
        out.put("high", bar.high().toPlainString());
        out.put("low", bar.low().toPlainString());
        out.put("close", bar.close().toPlainString());
        out.put("volume", bar.volume().toPlainString());
        return out;
    }

    // ------------------------------------------------------------------
    // ResolvedStudy 与参数规格

    /** 解析完成的 study 描述（增量重算与折叠共用）。 */
    static final class ResolvedStudy {
        final CreateChartSessionRequest.Study study;
        final String paneId;
        final Map<String, Object> sourceRefEcho;
        final ChartArtifact artifact;
        final CustomIndicator indicator;
        final int warmup;
        final Set<String> requiredCapabilities;
        final List<ParamSpec> paramSpecs;
        /** 只读策略源（AC-05）：固定版本的 StrategyVersion，非空时走 strategy 分支。 */
        ChartStrategySourcePort.StrategySource strategyVersion;
        Map<String, Object> effectiveParams;

        private ResolvedStudy(
                CreateChartSessionRequest.Study study,
                String paneId,
                Map<String, Object> sourceRefEcho,
                ChartArtifact artifact,
                CustomIndicator indicator,
                ChartStrategySourcePort.StrategySource strategyVersion,
                int warmup,
                Set<String> requiredCapabilities,
                List<ParamSpec> paramSpecs) {
            this.study = study;
            this.paneId = paneId;
            this.sourceRefEcho = sourceRefEcho;
            this.artifact = artifact;
            this.indicator = indicator;
            this.strategyVersion = strategyVersion;
            this.warmup = warmup;
            this.requiredCapabilities = requiredCapabilities;
            this.paramSpecs = paramSpecs;
        }

        static ResolvedStudy ofArtifact(CreateChartSessionRequest.Study study, ChartArtifact artifact) {
            String paneId = study.paneId() == null || study.paneId().isBlank() ? "main" : study.paneId();
            Map<String, Object> echo = new LinkedHashMap<>();
            echo.put("kind", "artifact");
            echo.put("artifactId", artifact.getPublicId().toString());
            int warmup = artifact.getMeta().path("warmup").asInt(0);
            List<String> required = requiredCapabilitiesOf(artifact.getMeta());
            return new ResolvedStudy(
                    study, paneId, echo, artifact, null, null, warmup, new HashSet<>(required), paramSpecsFromMeta(artifact.getMeta()));
        }

        static ResolvedStudy ofIndicator(CreateChartSessionRequest.Study study, CustomIndicator indicator) {
            String paneId = study.paneId() == null || study.paneId().isBlank() ? "main" : study.paneId();
            Map<String, Object> echo = new LinkedHashMap<>();
            echo.put("kind", "indicator");
            echo.put("publicId", indicator.getPublicId().toString());
            // v1 指标所需能力：线/柱 + 分段断线
            Set<String> required = new HashSet<>();
            boolean hasLine = false;
            boolean hasHistogram = false;
            for (Map<String, Object> seriesSpec : indicator.getSeries()) {
                String kind = String.valueOf(seriesSpec.getOrDefault("type", "line"));
                if ("histogram".equals(kind)) {
                    hasHistogram = true;
                } else {
                    hasLine = true;
                }
            }
            if (hasLine) {
                required.add("line");
            }
            if (hasHistogram) {
                required.add("histogram");
            }
            if (!indicator.getSeries().isEmpty()) {
                required.add("segments");
            }
            return new ResolvedStudy(
                    study, paneId, echo, null, indicator, null, indicator.getWarmup(), required, paramSpecsFromSchema(indicator.getParamsSchema()));
        }

        /** 只读策略源：固定版本原文，参数来自策略自身声明（图表侧不可改写源码）。 */
        static ResolvedStudy ofStrategy(
                CreateChartSessionRequest.Study study, ChartStrategySourcePort.StrategySource version) {
            String paneId = study.paneId() == null || study.paneId().isBlank() ? "main" : study.paneId();
            Map<String, Object> echo = new LinkedHashMap<>();
            echo.put("kind", "strategy");
            echo.put("publicId", version.strategyPublicId().toString());
            echo.put("versionNo", version.versionNo());
            Set<String> required = new HashSet<>();
            required.add("line");
            required.add("marker");
            required.add("segments");
            return new ResolvedStudy(
                    study, paneId, echo, null, null, version, 0, required, List.of());
        }

        Map<String, Object> sourceRefEcho() {
            return sourceRefEcho;
        }

        List<ParamSpec> paramSpecs() {
            return paramSpecs;
        }
    }

    private static List<ParamSpec> paramSpecsFromMeta(JsonNode meta) {
        List<ParamSpec> out = new ArrayList<>();
        JsonNode array = meta.path("params");
        for (int i = 0; i < (array.isArray() ? array.size() : 0); i++) {
            JsonNode spec = array.get(i);
            String type = spec.path("type").asString("float");
            List<String> options = new ArrayList<>();
            for (JsonNode option : spec.path("options")) {
                options.add(option.asString(""));
            }
            String defaultText = null;
            if ("bool".equals(type)) {
                defaultText = spec.path("default").asBoolean(false) ? "true" : "false";
            } else if ("enum".equals(type) || "color".equals(type) || "timeframe".equals(type)) {
                defaultText = spec.path("default").asString(null);
            }
            out.add(
                    new ParamSpec(
                            spec.path("key").asString(""),
                            type,
                            spec.path("default").isNumber() ? spec.path("default").asDouble() : 0d,
                            spec.has("min") && !spec.get("min").isNull() ? spec.get("min").asDouble() : null,
                            spec.has("max") && !spec.get("max").isNull() ? spec.get("max").asDouble() : null,
                            List.copyOf(options),
                            defaultText));
        }
        return out;
    }

    private static List<ParamSpec> paramSpecsFromSchema(List<Map<String, Object>> paramsSchema) {
        List<ParamSpec> out = new ArrayList<>();
        for (Map<String, Object> spec : paramsSchema) {
            out.add(
                    new ParamSpec(
                            String.valueOf(spec.get("key")),
                            String.valueOf(spec.getOrDefault("type", "float")),
                            spec.get("default") instanceof Number number ? number.doubleValue() : 0d,
                            spec.get("min") instanceof Number number ? number.doubleValue() : null,
                            spec.get("max") instanceof Number number ? number.doubleValue() : null,
                            List.of(),
                            spec.get("default") instanceof String text ? text : null));
        }
        return out;
    }

    /**
     * 参数声明：`type` 取 int / float / bool / enum / color；enum 带 options，其余类型的
     * default 放在 {@code defaultValue}/{@code defaultText} 里（见 {@link #paramDefaults}）。
     */
    private record ParamSpec(
            String key,
            String type,
            double defaultValue,
            Double min,
            Double max,
            List<String> options,
            String defaultText) {

        boolean numeric() {
            return "int".equals(type) || "float".equals(type);
        }
    }

    // ------------------------------------------------------------------
    // 杂项

    private static Integer extractLine(String message) {
        if (message == null) {
            return null;
        }
        var matcher = LINE_PATTERN.matcher(message);
        if (!matcher.find()) {
            return null;
        }
        String group = matcher.group(1) != null ? matcher.group(1) : matcher.group(2);
        return group == null ? null : Integer.valueOf(group);
    }

    static String sha256Hex(String text) {
        try {
            byte[] hash =
                    MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8));
            return java.util.HexFormat.of().formatHex(hash);
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 unavailable", ex);
        }
    }
}
