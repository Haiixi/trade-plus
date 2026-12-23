package com.tradepulse.strategy.service;

import java.time.Instant;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;

import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.chart.service.ChartSessionRegistry;
import com.tradepulse.execution.ExecutionBucketGate;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.domain.StrategyVersion;
import com.tradepulse.strategy.dto.request.CreateStrategyRequest;
import com.tradepulse.strategy.dto.request.CreateStrategyVersionRequest;
import com.tradepulse.strategy.dto.response.SignalListResponse;
import com.tradepulse.strategy.dto.response.SignalResponse;
import com.tradepulse.strategy.dto.response.StrategyDetailResponse;
import com.tradepulse.strategy.dto.response.StrategyListResponse;
import com.tradepulse.strategy.dto.response.StrategySummaryResponse;
import com.tradepulse.backtest.repo.BacktestJobRepository;
import com.tradepulse.backtest.repo.BacktestResultRepository;
import com.tradepulse.book.repo.BookMemberRepository;
import com.tradepulse.strategy.ladder.StrategyLadderEventRepository;
import com.tradepulse.strategy.ladder.StrategyLadderStateRepository;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.repo.StrategyVersionRepository;
import com.tradepulse.strategy.ladder.StrategyLadderStateService;
import com.tradepulse.strategy.service.DialectTranspileClient.TranspileOutcome;
import com.tradepulse.strategy.support.ExecutionConfigFactory;
import com.tradepulse.strategy.support.StrategyNotifyPublisher;
import com.tradepulse.subscription.dto.response.SubscriptionSummaryResponse;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.protection.repo.PositionProtectionRepository;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

@Service
@RequiredArgsConstructor
@Slf4j
public class StrategyService {

    private static final String DIALECT_PYTHON = "PYTHON";
    private static final Set<String> DIALECTS =
            Set.of("PYTHON", "PINE_LIKE", "PINE_SCRIPT", "AISCRIPT");
    private static final Set<String> STRATEGY_ROLES =
            Set.of("TREND", "STRUCTURE", "TREND_STRUCTURE");
    private static final Set<String> TIMEFRAME_ROLES =
            Set.of("EXECUTION", "MTF", "HTF");
    private static final String STATUS_ACTIVE = "ACTIVE";
    private static final String STATUS_PAUSED = "PAUSED";
    private static final String STATUS_ERROR = "ERROR";
    private static final String TRANSPILE_OK = "OK";
    private static final String TRANSPILE_FAILED = "FAILED";
    private static final int DEFAULT_SIGNAL_LIMIT = 100;
    private static final int MAX_SIGNAL_LIMIT = 500;

    private final StrategyRepository strategyRepository;
    private final StrategyVersionRepository strategyVersionRepository;
    private final SignalRepository signalRepository;
    private final StrategySubscriptionRepository subscriptionRepository;
    private final PythonSyntaxValidator pythonSyntaxValidator;
    private final DialectTranspileClient dialectTranspileClient;
    private final StrategyNotifyPublisher strategyNotifyPublisher;
    private final TransactionTemplate transactionTemplate;
    private final StrategyLadderStateService ladderStateService;
    private final BookMemberRepository bookMemberRepository;
    private final BacktestJobRepository backtestJobRepository;
    private final BacktestResultRepository backtestResultRepository;
    private final StrategyLadderStateRepository ladderStateRepository;
    private final StrategyLadderEventRepository ladderEventRepository;
    private final OrderRepository orderRepository;
    private final PositionRepository positionRepository;
    private final ChartSessionRegistry chartSessionRegistry;
    private final StrategyAllocationRepository allocationRepository;
    private final ExecutionBucketGate bucketGate;
    private final PositionProtectionRepository protectionRepository;

    @PersistenceContext
    private EntityManager entityManager;

    public StrategyDetailResponse create(
            AuthUserPrincipal principal, CreateStrategyRequest request) {
        AssetClass requestedAssetClass = parseAssetClass(request.assetClass());
        String dialect = normalizeDialect(request.dialect());
        PreparedVersion prepared = prepareVersion(dialect, request.sourceText());

        return persistCreate(
                principal,
                request,
                requestedAssetClass,
                dialect,
                prepared);
    }

    private StrategyDetailResponse persistCreate(
            AuthUserPrincipal principal,
            CreateStrategyRequest request,
            AssetClass requestedAssetClass,
            String dialect,
            PreparedVersion prepared) {
        return transactionTemplate.execute(
                ignored -> {
                    Instant now = Instant.now();
                    Strategy strategy =
                            new Strategy(
                                    UUID.randomUUID(),
                                    principal.getUserId(),
                                    request.name().trim(),
                                    requestedAssetClass.name(),
                                    null,
                                    null,
                                    prepared.status(),
                                    0,
                                    prepared.errorMessage(),
                                    now,
                                    now);
                    strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
                    String strategyGroup = normalizeGroup(request.strategyGroup());
                    String timeframeRole = normalizeTimeframeRole(request.timeframeRole());
                    if ((strategyGroup == null) != (timeframeRole == null)) {
                        throw new ApiException(
                                        ErrorCode.VALIDATION_ERROR,
                                        HttpStatus.BAD_REQUEST,
                                        "strategyGroup and timeframeRole must be set together")
                                .withMessageZh("strategyGroup 与 timeframeRole 必须同时设置");
                    }
                    if (strategyGroup != null
                            && strategyRepository.existsByUserIdAndStrategyGroupAndTimeframeRole(
                                    principal.getUserId(), strategyGroup, timeframeRole)) {
                        throw new ApiException(
                                        ErrorCode.CONFLICT,
                                        HttpStatus.CONFLICT,
                                        "This timeframe role is already bound in the strategy group")
                                .withMessageZh("该策略组的 " + timeframeRole + " 周期已绑定策略");
                    }
                    strategy.setStrategyRole(normalizeRole(request.strategyRole()));
                    strategy.setStrategyGroup(strategyGroup);
                    strategy.setTimeframeRole(timeframeRole);
                    strategyRepository.save(strategy);

                    StrategyVersion version =
                            new StrategyVersion(
                                    strategy,
                                    1,
                                    dialect,
                                    request.sourceText(),
                                    prepared.executableSource(),
                                    prepared.transpileStatus(),
                                    prepared.errorMessage(),
                                    now);
                    strategyVersionRepository.save(version);

                    strategyNotifyPublisher.publish(
                            strategy.getPublicId(), strategy.getStatus());
                    return toDetail(strategy, version);
                });
    }

    @Transactional(readOnly = true)
    public StrategyListResponse list(AuthUserPrincipal principal) {
        // 用户策略在前（新→旧），平台内置策略在后
        List<Strategy> strategies =
                strategyRepository.findByUserIdOrPlatformTrueOrderByPlatformAscUpdatedAtDesc(
                        principal.getUserId());
        // 阶梯等级批量查一次（无状态行 / 平台策略 → L0）
        Map<Long, String> ladderLevels = ladderStateService.levelsOf(
                strategies.stream().map(Strategy::getId).toList());
        // 没有任何版本行的策略（脏数据 / 手工修库 / 写入半途失败）只跳过本条并告警，
        // 不让整个列表 404；详情 / 保存路径（requireLatestVersion）仍严格校验
        List<StrategySummaryResponse> items =
                strategies.stream()
                        .flatMap(
                                strategy ->
                                        strategyVersionRepository
                                                .findTopByStrategyIdOrderByVersionNoDesc(
                                                        strategy.getId())
                                                .map(
                                                        latest ->
                                                                java.util.stream.Stream.of(
                                                                        StrategySummaryResponse.from(
                                                                                strategy,
                                                                                latest,
                                                                                ladderLevels.get(
                                                                                        strategy.getId()))))
                                                .orElseGet(
                                                        () -> {
                                                            log.warn(
                                                                    "策略缺少版本行，列表跳过该条：id={}, publicId={}",
                                                                    strategy.getId(),
                                                                    strategy.getPublicId());
                                                            return java.util.stream.Stream
                                                                    .<StrategySummaryResponse>empty();
                                                        }))
                        .toList();
        return new StrategyListResponse(items);
    }

    @Transactional(readOnly = true)
    public StrategyDetailResponse get(AuthUserPrincipal principal, String publicId) {
        Strategy strategy = requireAccessibleStrategy(principal.getUserId(), publicId);
        StrategyVersion latest = requireLatestVersion(strategy.getId());
        return toDetail(strategy, latest);
    }

    /**
     * 删除策略（含平台内置策略）：级联清理版本、订阅、回测、组合成员、阶梯记录与信号，
     * 并解绑订单/持仓、撤销把该策略当来源的图表会话。
     *
     * <p>平台内置策略也允许删除——它们是按库初始化的种子数据，不是全局只读资源；
     * 删掉后如需恢复，可重建库或重新初始化。
     */
    @Transactional
    public void delete(AuthUserPrincipal principal, String publicId) {
        UUID pid = parsePublicId(publicId);
        Strategy strategy = requireDeletableStrategy(principal, pid);
        Long id = strategy.getId();
        // F-42：策略若绑定资金桶，级联清理会改变账户分配合计；先取全部相关桶/账户统一门，
        // 门后重读策略归属与桶键集合并失败关闭，再执行既有级联清理。
        List<StrategyAllocation> allocations = allocationRepository.findByStrategyId(id);
        if (!allocations.isEmpty()) {
            java.util.Set<ExecutionBucketGate.BucketKey> gateKeys = new java.util.TreeSet<>();
            for (StrategyAllocation allocation : allocations) {
                gateKeys.add(new ExecutionBucketGate.BucketKey(
                        allocation.getAccountId(), allocation.getStrategyId()));
            }
            bucketGate.lockAll(List.copyOf(gateKeys));
            entityManager.flush();
            entityManager.clear();
            strategy = requireDeletableStrategy(principal, pid);
            id = strategy.getId();
            java.util.Set<ExecutionBucketGate.BucketKey> freshKeys = new java.util.TreeSet<>();
            for (StrategyAllocation allocation : allocationRepository.findByStrategyId(id)) {
                freshKeys.add(new ExecutionBucketGate.BucketKey(
                        allocation.getAccountId(), allocation.getStrategyId()));
            }
            if (!gateKeys.containsAll(freshKeys)) {
                throw new ApiException(ErrorCode.CONFLICT, HttpStatus.CONFLICT, "BUCKET_CHANGED")
                        .withMessageZh("策略资金桶归属在等待期间发生变化，请重试");
            }
        }
        // R30 F-76：策略的订阅/任务（含入场订单）存在保护历史时级联删除会被 V72
        // position_protections.trade_task_id ON DELETE RESTRICT 拦截（原为 500）；此处显式
        // 返回统一 409 PROTECTION_HISTORY_PRESENT 且不删除任何行。
        if (protectionRepository.countHistoryByStrategyId(id) > 0) {
            throw new ApiException(
                            ErrorCode.CONFLICT,
                            HttpStatus.CONFLICT,
                            "PROTECTION_HISTORY_PRESENT")
                    .withMessageZh("存在真实交易的保护与审计记录，只能归档不能删除");
        }
        // backtest_results.job_id 无 ON DELETE，必须先于任务删除（净值点由库级 CASCADE 处理）
        backtestResultRepository.deleteByStrategyId(id);
        // orders/positions 是交易记录：行保留，仅解绑 strategy_id（无外键，不留悬空 id）
        orderRepository.clearStrategy(id);
        positionRepository.clearStrategy(id);
        subscriptionRepository.deleteByStrategyId(id);
        backtestJobRepository.deleteByStrategyId(id);
        bookMemberRepository.deleteByStrategyId(id);
        ladderEventRepository.deleteByStrategyId(id);
        ladderStateRepository.deleteByStrategyId(id);
        signalRepository.deleteByStrategyId(id);
        strategyVersionRepository.deleteByStrategyId(id);
        strategyRepository.delete(strategy);
        // 撤销把该策略当来源的图表会话（平台策略可被任意用户挂载，按全量扫描）。
        // 会话登记表是进程内状态、不参与事务，必须在提交后撤销，避免回滚后策略仍在而会话已没了。
        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            UUID revokedPublicId = strategy.getPublicId();
            TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
                @Override
                public void afterCommit() {
                    chartSessionRegistry.revokeAllReferencingStrategy(revokedPublicId);
                }
            });
        } else {
            chartSessionRegistry.revokeAllReferencingStrategy(strategy.getPublicId());
        }
    }

    @Transactional
    public StrategyDetailResponse pause(AuthUserPrincipal principal, String publicId) {
        Strategy strategy = requireWritableStrategy(principal.getUserId(), publicId);
        if (!STATUS_ACTIVE.equals(strategy.getStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Strategy can only be paused when ACTIVE")
                    .withMessageZh("仅 ACTIVE 状态的策略可以暂停");
        }
        strategy.setStatus(STATUS_PAUSED);
        strategy.setUpdatedAt(Instant.now());
        strategyRepository.save(strategy);
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
        return toDetail(strategy, requireLatestVersion(strategy.getId()));
    }

    @Transactional
    public StrategyDetailResponse resume(AuthUserPrincipal principal, String publicId) {
        Strategy strategy = requireWritableStrategy(principal.getUserId(), publicId);
        String status = strategy.getStatus();
        if (!STATUS_PAUSED.equals(status) && !STATUS_ERROR.equals(status)) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Strategy can only be resumed when PAUSED or ERROR")
                    .withMessageZh("仅 PAUSED 或 ERROR 状态的策略可以恢复");
        }
        StrategyVersion latest = requireLatestVersion(strategy.getId());
        if (!TRANSPILE_OK.equals(latest.getTranspileStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Only strategies with transpileStatus=OK can be resumed")
                    .withMessageZh("仅 transpileStatus=OK 的策略可以恢复");
        }
        strategy.setStatus(STATUS_ACTIVE);
        strategy.setErrorCount(0);
        strategy.setLastError(null);
        strategy.setUpdatedAt(Instant.now());
        strategyRepository.save(strategy);
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
        return toDetail(strategy, latest);
    }

    @Transactional
    public StrategyDetailResponse addVersion(
            AuthUserPrincipal principal, String publicId, CreateStrategyVersionRequest request) {
        Strategy strategy = requireWritableStrategy(principal.getUserId(), publicId);
        StrategyVersion latest = requireLatestVersion(strategy.getId());
        String dialect = latest.getDialect();
        String source = request.sourceText();
        PreparedVersion prepared = prepareVersion(dialect, source);

        String nextStatus = strategy.getStatus();
        String lastError = strategy.getLastError();
        int errorCount = strategy.getErrorCount();
        if (TRANSPILE_OK.equals(prepared.transpileStatus())) {
            lastError = null;
            if (STATUS_ERROR.equals(strategy.getStatus())) {
                nextStatus = STATUS_ACTIVE;
                errorCount = 0;
            }
        } else {
            nextStatus = STATUS_ERROR;
            lastError = prepared.errorMessage();
        }

        Instant now = Instant.now();
        StrategyVersion version =
                new StrategyVersion(
                        strategy,
                        latest.getVersionNo() + 1,
                        dialect,
                        source,
                        prepared.executableSource(),
                        prepared.transpileStatus(),
                        prepared.errorMessage(),
                        now);
        strategyVersionRepository.save(version);
        strategy.setStatus(nextStatus);
        strategy.setLastError(lastError);
        strategy.setErrorCount(errorCount);
        strategy.setUpdatedAt(now);
        strategyRepository.save(strategy);
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
        return toDetail(strategy, version);
    }

    public StrategyDetailResponse updateExecution(AuthUserPrincipal principal, String publicId) {
        requireWritableStrategy(principal.getUserId(), publicId);
        throw new ApiException(
                ErrorCode.VALIDATION_ERROR,
                HttpStatus.BAD_REQUEST,
                "Use PUT /api/v1/strategy-subscriptions/{publicId}/execution")
                .withMessageZh("请使用 PUT /api/v1/strategy-subscriptions/{publicId}/execution");
    }

    @Transactional(readOnly = true)
    public SignalListResponse listSignals(
            AuthUserPrincipal principal, String publicId, Integer limit) {
        Strategy strategy = requireAccessibleStrategy(principal.getUserId(), publicId);
        int pageSize = normalizeLimit(limit);
        List<SignalResponse> items =
                signalRepository
                        .findByStrategyIdOrderByBarTimeDesc(
                                strategy.getId(), PageRequest.of(0, pageSize))
                        .stream()
                        .map(signal -> SignalResponse.from(signal, strategy.getPublicId()))
                        .toList();
        return new SignalListResponse(items);
    }

    private Strategy requireDeletableStrategy(AuthUserPrincipal principal, UUID pid) {
        return strategyRepository
                .findByPublicId(pid)
                .filter(s -> s.isPlatform() || principal.getUserId().equals(s.getUserId()))
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Strategy not found")
                                        .withMessageZh("策略不存在"));
    }

    private PreparedVersion prepareVersion(String dialect, String sourceText) {
        if (DIALECT_PYTHON.equals(dialect)) {
            Optional<String> syntaxError = pythonSyntaxValidator.validate(sourceText);
            if (syntaxError.isEmpty()) {
                return new PreparedVersion(STATUS_ACTIVE, TRANSPILE_OK, sourceText, null);
            }
            return new PreparedVersion(STATUS_ERROR, TRANSPILE_FAILED, null, syntaxError.get());
        }
        TranspileOutcome outcome = dialectTranspileClient.transpile(dialect, sourceText);
        if (outcome.ok()) {
            return new PreparedVersion(STATUS_ACTIVE, TRANSPILE_OK, outcome.executableSource(), null);
        }
        return new PreparedVersion(STATUS_ERROR, TRANSPILE_FAILED, null, outcome.error());
    }

    private static String normalizeRole(String role) {
        if (role == null || role.isBlank()) {
            return null;
        }
        String value = role.trim().toUpperCase(Locale.ROOT);
        if (!STRATEGY_ROLES.contains(value)) {
            throw new ApiException(
                            ErrorCode.VALIDATION_ERROR,
                            HttpStatus.BAD_REQUEST,
                            "strategyRole must be TREND / STRUCTURE / TREND_STRUCTURE")
                    .withMessageZh("strategyRole 只能是 TREND / STRUCTURE / TREND_STRUCTURE");
        }
        return value;
    }

    private static String normalizeGroup(String group) {
        if (group == null || group.isBlank()) {
            return null;
        }
        return group.trim();
    }

    private static String normalizeTimeframeRole(String role) {
        if (role == null || role.isBlank()) {
            return null;
        }
        String value = role.trim().toUpperCase(Locale.ROOT);
        if (!TIMEFRAME_ROLES.contains(value)) {
            throw new ApiException(
                            ErrorCode.VALIDATION_ERROR,
                            HttpStatus.BAD_REQUEST,
                            "timeframeRole must be EXECUTION / MTF / HTF")
                    .withMessageZh("timeframeRole 只能是 EXECUTION / MTF / HTF");
        }
        return value;
    }

    private static String normalizeDialect(String dialect) {
        String d = dialect.trim().toUpperCase(Locale.ROOT);
        if (!DIALECTS.contains(d)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "dialect must be PYTHON|PINE_LIKE|PINE_SCRIPT|AISCRIPT")
                    .withMessageZh("dialect 必须是 PYTHON|PINE_LIKE|PINE_SCRIPT|AISCRIPT");
        }
        return d;
    }

    /**
     * 读路径（get/listSignals/挂图表）：属主或平台内置策略都可见；平台策略对他人只读。
     */
    private Strategy requireAccessibleStrategy(Long userId, String publicIdRaw) {
        UUID publicId = parsePublicId(publicIdRaw);
        Strategy strategy =
                strategyRepository
                        .findByPublicId(publicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Strategy not found")
                                                .withMessageZh("策略不存在"));
        if (strategy.isPlatform() || strategy.getUserId().equals(userId)) {
            return strategy;
        }
        throw new ApiException(
                ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Strategy access denied")
                .withMessageZh("无权访问该策略");
    }

    /** 写路径（pause/resume/addVersion/updateExecution）：平台内置策略只读，明确 403。 */
    private Strategy requireWritableStrategy(Long userId, String publicIdRaw) {
        Strategy strategy = requireAccessibleStrategy(userId, publicIdRaw);
        if (strategy.isPlatform()) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN,
                    HttpStatus.FORBIDDEN,
                    "Platform built-in strategy is read-only; copy it to your own strategies first")
                    .withMessageZh("平台内置策略只读，请先复制到自己的策略");
        }
        return strategy;
    }

    private StrategyVersion requireLatestVersion(Long strategyId) {
        return strategyVersionRepository
                .findTopByStrategyIdOrderByVersionNoDesc(strategyId)
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Strategy version not found")
                                        .withMessageZh("策略版本不存在"));
    }

    private static UUID parsePublicId(String publicId) {
        try {
            return UUID.fromString(publicId);
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Strategy not found")
                    .withMessageZh("策略不存在");
        }
    }

    private static AssetClass parseAssetClass(String assetClass) {
        try {
            return AssetClass.valueOf(assetClass.trim().toUpperCase(Locale.ROOT));
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "assetClass must be CN_STOCK or CRYPTO")
                    .withMessageZh("assetClass 必须是 CN_STOCK 或 CRYPTO");
        }
    }

    private StrategyDetailResponse toDetail(Strategy strategy, StrategyVersion latest) {
        List<SubscriptionSummaryResponse> subscriptions =
                subscriptionRepository.findByStrategyIdOrderByCreatedAtAsc(strategy.getId()).stream()
                        .map(SubscriptionSummaryResponse::from)
                        .toList();
        // 平台策略透出参数元数据（策略页概览），普通策略无该字段数据（空列表）
        List<Map<String, Object>> params =
                strategy.isPlatform()
                        ? PlatformStrategySeeder.paramsFor(strategy.getBuiltinKey())
                        : List.of();
        // 阶梯等级：无状态行 / 平台策略 → L0
        String ladderLevel = ladderStateService
                .levelsOf(List.of(strategy.getId()))
                .get(strategy.getId());
        return StrategyDetailResponse.from(strategy, latest, subscriptions, params, ladderLevel);
    }

    private static int normalizeLimit(Integer limit) {
        if (limit == null) {
            return DEFAULT_SIGNAL_LIMIT;
        }
        if (limit < 1) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "limit must be >= 1")
                    .withMessageZh("limit 必须 >= 1");
        }
        return Math.min(limit, MAX_SIGNAL_LIMIT);
    }

    private record PreparedVersion(
            String status, String transpileStatus, String executableSource, String errorMessage) {}
}
