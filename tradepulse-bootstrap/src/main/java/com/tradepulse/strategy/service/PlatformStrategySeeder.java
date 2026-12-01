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

    private final StrategyRepository strategyRepository;
    private final StrategyVersionRepository strategyVersionRepository;
    private final PlatformScriptLoader scriptLoader;
    private final TransactionTemplate transactionTemplate;

    /** 平台策略参数元数据（非平台策略返回空列表）。 */
    public static List<Map<String, Object>> paramsFor(String builtinKey) {
        if (SUPERTREND_BUILTIN_KEY.equals(builtinKey)) {
            return SUPERTREND_PARAMS;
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
}
