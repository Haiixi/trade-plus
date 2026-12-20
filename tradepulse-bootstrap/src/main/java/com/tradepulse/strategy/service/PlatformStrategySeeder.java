package com.tradepulse.strategy.service;

import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.config.PlatformScriptLoader;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.domain.StrategyVersion;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.repo.StrategyVersionRepository;
import com.tradepulse.strategy.support.ExecutionConfigFactory;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 平台策略库幂等 seed（需求 #3）：应用启动时把趋势策略源码
 * （{@code supertrend_special_patterns.py}）保存为 {@code strategies} + {@code strategy_versions}
 * 内的平台行——{@code builtin_key="SUPERTREND_SPECIAL_PATTERNS"}、{@code is_platform=true}、
 * {@code user_id=NULL}、{@code asset_class=CRYPTO}、{@code status=ACTIVE}。
 *
 * <p>**不创建任何 {@code strategy_subscriptions} 行**：平台策略只作为只读模板与图表源
 * （用户可查看源码、复制为自己的策略），绝不进入 strategy_runner 执行。
 *
 * <p>幂等规则：版本 1 的源码与最新源码一致 → 跳过；不一致 → 原地更新版本 1（平台策略保持
 * 单版本，不产生版本漂移）。源码加载失败只告警跳过，不阻断启动。
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class PlatformStrategySeeder implements ApplicationRunner {

    public static final String SUPERTREND_BUILTIN_KEY = "SUPERTREND_SPECIAL_PATTERNS";
    static final String SUPERTREND_SCRIPT = "supertrend_special_patterns.py";
    static final String SUPERTREND_NAME = "超级趋势特殊形态策略";
    static final String SUPERTREND_ASSET_CLASS = "CRYPTO";

    /** 趋势 + SMC 联动策略：可执行的 on_bar 源码（P0）。 */
    public static final String TREND_SMC_BUILTIN_KEY = "TREND_SMC_COMBO";
    static final String TREND_SMC_SCRIPT = "trend_smc_combo.py";
    static final String TREND_SMC_NAME = "趋势 + SMC 联动策略";
    static final String TREND_SMC_ASSET_CLASS = "CRYPTO";

    /** V2 实验副本：独立 builtinKey / 脚本 / 名称，不进入现有 TREND_SMC 调度组。 */
    public static final String TREND_SMC_V2_BUILTIN_KEY = "TREND_SMC_COMBO_V2";
    static final String TREND_SMC_V2_SCRIPT = "trend_smc_combo_v2.py";
    static final String TREND_SMC_V2_NAME = "趋势 + SMC 联动策略 V2（实验）";

    /** B44 纯趋势基线（可执行 on_bar，供 B42 对照回测）。 */
    public static final String PURE_TREND_BUILTIN_KEY = "PURE_TREND_BASELINE";
    static final String PURE_TREND_SCRIPT = "pure_trend.py";
    static final String PURE_TREND_NAME = "纯趋势对照基线（Supertrend）";

    /** B45 纯 SMC 基线（结构 BOS/CHoCH + 区域止损）。 */
    public static final String PURE_SMC_BUILTIN_KEY = "PURE_SMC_BASELINE";
    static final String PURE_SMC_SCRIPT = "pure_smc.py";
    static final String PURE_SMC_NAME = "纯 SMC 对照基线（结构 + 区域）";

    /** B35：趋势 + SMC 策略组的 MTF / HTF 槽位模板（同一源码，不同周期角色）。 */
    public static final String TREND_SMC_MTF_BUILTIN_KEY = "TREND_SMC_MTF";
    public static final String TREND_SMC_HTF_BUILTIN_KEY = "TREND_SMC_HTF";

    private static final List<Map<String, Object>> TREND_SMC_PARAMS = List.of(
            param("atrPeriod", 14, 5, 100, "ATR 周期", "ATR period", "trend", "趋势", "TREND",
                    "Supertrend 的 ATR 周期", "ATR period of Supertrend"),
            param("atrMultiplier", 3.0, 1.0, 10.0, "ATR 倍数", "ATR multiplier", "trend", "趋势", "TREND",
                    "Supertrend 通道宽度", "Supertrend band multiplier"),
            param("riskReward", 2.5, 1.0, 5.0, "盈亏比", "Risk/Reward", "risk", "风险", "RISK",
                    "止盈 = 盈亏比 × 止损距离", "Take-profit as R multiple"),
            param("cooldownBars", 8, 1, 48, "冷却 K 线数", "Cooldown bars", "risk", "风险", "RISK",
                    "两次信号之间至少间隔的 K 线数", "Minimum bars between signals"));

    /** V2 实验策略参数：Sweep / IDM / 入场确认 / 区域接近。 */
    private static final List<Map<String, Object>> TREND_SMC_V2_PARAMS = List.of(
            paramBool("requireSweep", true, "要求扫流动性", "Require liquidity sweep", "v2", "V2 过滤", "V2 FILTERS",
                    "信号前必须出现同向 BSL/SSL Sweep", "Require a matching BSL/SSL sweep before signal"),
            paramBool("requireIdm", false, "要求 IDM 诱导", "Require IDM", "v2", "V2 过滤", "V2 FILTERS",
                    "要求 Sweep 前出现内部结构诱导（默认关闭，先做对照）",
                    "Require internal inducement before sweep (off by default for A/B)"),
            paramBool("requireConfirmation", true, "要求入场确认", "Require entry confirmation", "v2", "V2 过滤", "V2 FILTERS",
                    "回踩区域后必须出现 Pin Bar / 吞没 / 收盘收回确认",
                    "Require pin bar / engulfing / close reclaim at the zone"),
            paramBool("requireZoneProximity", true, "要求接近区域", "Require zone proximity", "v2", "V2 过滤", "V2 FILTERS",
                    "入场价必须在有效区域附近（默认 30% 区域高度）",
                    "Entry must be within the zone proximity band (default 30% height)"),
            paramInt("eventMaxAge", 12, 0, 60, "事件最大年龄", "Max event age", "v2", "V2 结构", "V2 STRUCTURE",
                    "BOS/CHoCH 后多少根 K 线内允许回踩确认", "Bars after BOS/CHoCH allowed for retest confirmation"),
            paramInt("sweepLookback", 12, 1, 60, "Sweep 回看", "Sweep lookback", "v2", "V2 结构", "V2 STRUCTURE",
                    "向前多少根 K 线寻找最近一次扫流动性", "Bars to look back for the latest liquidity sweep"),
            paramFloat("zoneProximityRatio", 0.30, 0.0, 1.0, 0.05, "区域接近比例", "Zone proximity", "v2", "V2 过滤", "V2 FILTERS",
                    "允许入场价偏离区域边缘的最大区域高度比例", "Max distance from zone edge as a fraction of zone height"));

    /** 超级趋势策略的 5 个参数元数据（与脚本 META.params 同源，策略详情透出给策略页概览）。 */
    private static final List<Map<String, Object>> SUPERTREND_PARAMS = List.of(
            param("factor", 6.0, 0.1, 100.0,
                    "ATR 倍数", "ATR Factor",
                    "trend", "超级趋势", "SUPERTREND",
                    "超级趋势通道的 ATR 倍数，数值越大反转越迟钝",
                    "ATR multiplier of the SuperTrend bands"),
            param("usually_profit", 3.3, 0.0, 100.0,
                    "常规止盈倍数", "Normal Profit Multiplier",
                    "risk", "止盈与风控", "PROFIT & RISK",
                    "常规止盈的 ATR 倍数",
                    "ATR multiplier for the normal take-profit"),
            param("min_profit_pct", 0.8, 0.0, 100.0,
                    "最小止盈 (%)", "Min Profit (%)",
                    "risk", "止盈与风控", "PROFIT & RISK",
                    "动态止盈的下限（百分比）",
                    "Lower bound (%) of the dynamic take-profit"),
            param("max_profit_pct", 3.6, 0.0, 100.0,
                    "最大止盈 (%)", "Max Profit (%)",
                    "risk", "止盈与风控", "PROFIT & RISK",
                    "动态止盈的上限（百分比）",
                    "Upper bound (%) of the dynamic take-profit"),
            param("other_profit_limit", 1.2, 0.0, 100.0,
                    "反转平仓门槛 (%)", "Reversal Exit Threshold (%)",
                    "risk", "止盈与风控", "PROFIT & RISK",
                    "浮盈超过该百分比后，反向信号触发平仓（百分比）",
                    "Profit (%) above which a reversal signal closes the position"));

    /**
     * 稳定键序的单条参数元数据（LinkedHashMap 保证 JSON 字段顺序与脚本 META.params 一致：
     * key→type→default→min→max→step→group→groupLabels→labels→tooltip）。
     */
    private static Map<String, Object> param(
            String key,
            double def,
            double min,
            double max,
            String labelZh,
            String labelEn,
            String group,
            String groupLabelZh,
            String groupLabelEn,
            String tooltipZh,
            String tooltipEn) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("key", key);
        row.put("type", "float");
        row.put("default", def);
        row.put("min", min);
        row.put("max", max);
        row.put("step", 0.1);
        row.put("group", group);
        row.put("groupLabels", Map.of("zh", groupLabelZh, "en", groupLabelEn));
        row.put("labels", Map.of("zh", labelZh, "en", labelEn));
        row.put("tooltip", Map.of("zh", tooltipZh, "en", tooltipEn));
        return row;
    }

    private static Map<String, Object> paramBool(
            String key, boolean def, String labelZh, String labelEn,
            String group, String groupLabelZh, String groupLabelEn,
            String tooltipZh, String tooltipEn) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("key", key);
        row.put("type", "bool");
        row.put("default", def);
        row.put("group", group);
        row.put("groupLabels", Map.of("zh", groupLabelZh, "en", groupLabelEn));
        row.put("labels", Map.of("zh", labelZh, "en", labelEn));
        row.put("tooltip", Map.of("zh", tooltipZh, "en", tooltipEn));
        return row;
    }

    private static Map<String, Object> paramInt(
            String key, int def, int min, int max,
            String labelZh, String labelEn,
            String group, String groupLabelZh, String groupLabelEn,
            String tooltipZh, String tooltipEn) {
        Map<String, Object> row = paramNum(key, "int", def, min, max, 1.0,
                labelZh, labelEn, group, groupLabelZh, groupLabelEn, tooltipZh, tooltipEn);
        return row;
    }

    private static Map<String, Object> paramFloat(
            String key, double def, double min, double max, double step,
            String labelZh, String labelEn,
            String group, String groupLabelZh, String groupLabelEn,
            String tooltipZh, String tooltipEn) {
        return paramNum(key, "float", def, min, max, step,
                labelZh, labelEn, group, groupLabelZh, groupLabelEn, tooltipZh, tooltipEn);
    }

    private static Map<String, Object> paramNum(
            String key, String type, Number def, double min, double max, double step,
            String labelZh, String labelEn,
            String group, String groupLabelZh, String groupLabelEn,
            String tooltipZh, String tooltipEn) {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("key", key);
        row.put("type", type);
        row.put("default", def);
        row.put("min", min);
        row.put("max", max);
        row.put("step", step);
        row.put("group", group);
        row.put("groupLabels", Map.of("zh", groupLabelZh, "en", groupLabelEn));
        row.put("labels", Map.of("zh", labelZh, "en", labelEn));
        row.put("tooltip", Map.of("zh", tooltipZh, "en", tooltipEn));
        return row;
    }

    private final StrategyRepository strategyRepository;
    private final StrategyVersionRepository strategyVersionRepository;
    private final PlatformScriptLoader scriptLoader;
    private final TransactionTemplate transactionTemplate;

    /** 平台策略参数元数据（非平台策略返回空列表）。 */
    public static List<Map<String, Object>> paramsFor(String builtinKey) {
        if (SUPERTREND_BUILTIN_KEY.equals(builtinKey)) {
            return SUPERTREND_PARAMS;
        }
        if (TREND_SMC_BUILTIN_KEY.equals(builtinKey)) {
            return TREND_SMC_PARAMS;
        }
        if (TREND_SMC_V2_BUILTIN_KEY.equals(builtinKey)) {
            return TREND_SMC_V2_PARAMS;
        }
        return List.of();
    }

    @Override
    public void run(ApplicationArguments args) {
        try {
            seed();
        } catch (Exception ex) {
            log.warn(
                    "platform strategy seed skipped: builtinKey={} reason={}",
                    SUPERTREND_BUILTIN_KEY,
                    ex.getMessage());
        }
        try {
            seedTrendSmc();
        } catch (Exception ex) {
            log.warn(
                    "platform strategy seed skipped: builtinKey={} reason={}",
                    TREND_SMC_BUILTIN_KEY,
                    ex.getMessage());
        }
        seedPureSafely(PURE_TREND_BUILTIN_KEY,
                () -> seedPure(PURE_TREND_BUILTIN_KEY, PURE_TREND_SCRIPT, PURE_TREND_NAME,
                        "TREND", null, "EXECUTION"));
        seedPureSafely(PURE_SMC_BUILTIN_KEY,
                () -> seedPure(PURE_SMC_BUILTIN_KEY, PURE_SMC_SCRIPT, PURE_SMC_NAME,
                        "STRUCTURE", null, "EXECUTION"));
        seedPureSafely(TREND_SMC_MTF_BUILTIN_KEY,
                () -> seedPure(TREND_SMC_MTF_BUILTIN_KEY, TREND_SMC_SCRIPT,
                        "趋势 + SMC 联动策略（MTF）", "TREND_STRUCTURE", "TREND_SMC", "MTF"));
        seedPureSafely(TREND_SMC_HTF_BUILTIN_KEY,
                () -> seedPure(TREND_SMC_HTF_BUILTIN_KEY, TREND_SMC_SCRIPT,
                        "趋势 + SMC 联动策略（HTF）", "TREND_STRUCTURE", "TREND_SMC", "HTF"));
        seedPureSafely(TREND_SMC_V2_BUILTIN_KEY, this::seedTrendSmcV2);
    }

    /** 单个种子失败只告警，继续执行后面的种子（ApplicationRunner 抛异常会让应用启动失败）。 */
    private void seedPureSafely(String builtinKey, SeedTask task) {
        try {
            task.run();
        } catch (Exception ex) {
            log.warn("platform strategy seed skipped: builtinKey={} reason={}", builtinKey, ex.getMessage());
        }
    }

    @FunctionalInterface
    private interface SeedTask {
        void run() throws Exception;
    }

    /** B44/B45（及 B35 组模板）：seed 平台只读策略，用户复制后即可跑回测/订阅。 */
    /** B35：组内周期角色 → 展示用默认周期。 */
    private static String defaultInterval(String timeframeRole) {
        return switch (timeframeRole) {
            case "MTF" -> "1h";
            case "HTF" -> "4h";
            default -> "15m";
        };
    }

    private void seedPure(
            String key, String script, String name, String role,
            String group, String timeframeRole) throws Exception {
        String source = scriptLoader.load(script);
        transactionTemplate.executeWithoutResult(ignored -> {
            Instant now = Instant.now();
            Strategy strategy = strategyRepository.findByBuiltinKey(key).orElse(null);
            if (strategy == null) {
                strategy = new Strategy(
                        java.util.UUID.randomUUID(), key, name, "CRYPTO",
                        "ACTIVE", now, now);
                strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
                strategy.setStrategyRole(role);
                strategy.setStrategyGroup(group);
                strategy.setTimeframeRole(timeframeRole);
                if (group != null) {
                    strategy.setBarInterval(defaultInterval(timeframeRole));
                }
                strategyRepository.save(strategy);
                strategyVersionRepository.save(
                        new StrategyVersion(strategy, 1, "PYTHON", source, source, "OK", null, now));
                log.info("platform strategy created: builtinKey={}", key);
                return;
            }
            strategy.setStatus("ACTIVE");
            strategy.setStrategyRole(role);
            strategy.setStrategyGroup(group);
            strategy.setTimeframeRole(timeframeRole);
            if (group != null) {
                strategy.setBarInterval(defaultInterval(timeframeRole));
            }
            strategy.setUpdatedAt(now);
            strategyRepository.save(strategy);
            StrategyVersion version = strategyVersionRepository
                    .findTopByStrategyIdOrderByVersionNoDesc(strategy.getId())
                    .orElse(null);
            if (version == null) {
                strategyVersionRepository.save(
                        new StrategyVersion(strategy, 1, "PYTHON", source, source, "OK", null, now));
            } else if (!source.equals(version.getSourceText())
                    || !source.equals(version.getExecutableSource())
                    || !"OK".equals(version.getTranspileStatus())) {
                version.setSourceText(source);
                version.setExecutableSource(source);
                version.setTranspileStatus("OK");
                version.setTranspileError(null);
                strategyVersionRepository.save(version);
                log.info("platform strategy version updated: builtinKey={}", key);
            }
        });
    }

    private void seed() throws Exception {
        String source = scriptLoader.load(SUPERTREND_SCRIPT);
        transactionTemplate.executeWithoutResult(ignored -> {
            Strategy strategy = strategyRepository.findByBuiltinKey(SUPERTREND_BUILTIN_KEY).orElse(null);
            Instant now = Instant.now();
            if (strategy == null) {
                strategy =
                        new Strategy(
                                java.util.UUID.randomUUID(),
                                SUPERTREND_BUILTIN_KEY,
                                SUPERTREND_NAME,
                                SUPERTREND_ASSET_CLASS,
                                "ACTIVE",
                                now,
                                now);
                strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
                strategyRepository.save(strategy);
                strategyVersionRepository.save(
                        new StrategyVersion(
                                strategy, 1, "PYTHON", source, source, "OK", null, now));
                log.info("platform strategy created: builtinKey={}", SUPERTREND_BUILTIN_KEY);
                return;
            }
            StrategyVersion version =
                    strategyVersionRepository
                            .findTopByStrategyIdOrderByVersionNoDesc(strategy.getId())
                            .orElse(null);
            if (version == null) {
                strategyVersionRepository.save(
                        new StrategyVersion(
                                strategy, 1, "PYTHON", source, source, "OK", null, now));
                log.info("platform strategy version created: builtinKey={}", SUPERTREND_BUILTIN_KEY);
            } else if (!source.equals(version.getSourceText())
                    || !source.equals(version.getExecutableSource())
                    || !"OK".equals(version.getTranspileStatus())) {
                version.setSourceText(source);
                version.setExecutableSource(source);
                version.setTranspileStatus("OK");
                version.setTranspileError(null);
                strategyVersionRepository.save(version);
                log.info("platform strategy version updated: builtinKey={}", SUPERTREND_BUILTIN_KEY);
            }
            strategy.setStatus("ACTIVE");
            strategy.setUpdatedAt(now);
            strategyRepository.save(strategy);
        });
    }

    /** 幂等 seed「趋势 + SMC 联动策略」：可执行 on_bar 源码，复制后可直接挂订阅。 */
    private void seedTrendSmc() throws Exception {
        seedTrendSmcLike(
                TREND_SMC_BUILTIN_KEY, TREND_SMC_SCRIPT, TREND_SMC_NAME,
                "TREND_SMC", "EXECUTION");
    }

    /** V2 实验副本：独立 builtinKey，不进入现有 TREND_SMC 调度组，不影响 V1。 */
    private void seedTrendSmcV2() throws Exception {
        seedTrendSmcLike(
                TREND_SMC_V2_BUILTIN_KEY, TREND_SMC_V2_SCRIPT, TREND_SMC_V2_NAME,
                null, null);
    }

    private void seedTrendSmcLike(
            String builtinKey, String script, String name,
            String strategyGroup, String timeframeRole) throws Exception {
        String source = scriptLoader.load(script);
        transactionTemplate.executeWithoutResult(ignored -> {
            Strategy strategy = strategyRepository.findByBuiltinKey(builtinKey).orElse(null);
            Instant now = Instant.now();
            if (strategy == null) {
                strategy = new Strategy(
                        java.util.UUID.randomUUID(),
                        builtinKey,
                        name,
                        TREND_SMC_ASSET_CLASS,
                        "ACTIVE",
                        now,
                        now);
                strategy.setExecutionJson(ExecutionConfigFactory.defaultOff());
                strategy.setStrategyRole("TREND_STRUCTURE");
                strategy.setStrategyGroup(strategyGroup);
                strategy.setTimeframeRole(timeframeRole);
                strategy.setBarInterval("15m");
                strategyRepository.save(strategy);
                strategyVersionRepository.save(
                        new StrategyVersion(strategy, 1, "PYTHON", source, source, "OK", null, now));
                log.info("platform strategy created: builtinKey={}", builtinKey);
                return;
            }
            StrategyVersion version = strategyVersionRepository
                    .findTopByStrategyIdOrderByVersionNoDesc(strategy.getId())
                    .orElse(null);
            if (version == null) {
                strategyVersionRepository.save(
                        new StrategyVersion(strategy, 1, "PYTHON", source, source, "OK", null, now));
            } else if (!source.equals(version.getSourceText())
                    || !source.equals(version.getExecutableSource())
                    || !"OK".equals(version.getTranspileStatus())) {
                version.setSourceText(source);
                version.setExecutableSource(source);
                version.setTranspileStatus("OK");
                version.setTranspileError(null);
                strategyVersionRepository.save(version);
                log.info("platform strategy version updated: builtinKey={}", builtinKey);
            }
            strategy.setStatus("ACTIVE");
            strategy.setStrategyRole("TREND_STRUCTURE");
            strategy.setStrategyGroup(strategyGroup);
            strategy.setTimeframeRole(timeframeRole);
            strategy.setBarInterval("15m");
            strategy.setUpdatedAt(now);
            strategyRepository.save(strategy);
        });
    }
}
