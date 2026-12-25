package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.UUID;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.domain.UserStatus;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.PositionRepository;

/**
 * 账户估值两种取价口径（需求 §16.4）：
 * {@code markPrice} 是估值口径（1d → 1h，供权益 / 风控），本轮不改；
 * {@code latestClose} 是展示口径——5m / 15m / 1h / 4h / 1d 里 open_time 最新的一根收盘价
 * （同一 open_time 取周期更细的），盘中新 K 线到来即刷新，不再被日线忽略。
 */
@SpringBootTest
class AccountValuationServiceTest {

    private static final String CLASS_EMAIL = "valuation-margin@test.local";

    @Autowired
    private AccountValuationService valuationService;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private AccountRepository accountRepository;

    @Autowired
    private PositionRepository positionRepository;

    @Autowired
    private org.springframework.transaction.support.TransactionTemplate transactionTemplate;

    private Long userId;

    @BeforeEach
    void setUp() {
        cleanup();
        Instant now = Instant.now();
        User user = userRepository.save(new User(
                UUID.randomUUID(), CLASS_EMAIL,
                "$2a$10$valuationmarginfixturehash00000000000000000000",
                UserRole.USER, UserStatus.ACTIVE, 0, now, now));
        userId = user.getId();
    }

    @AfterEach
    void tearDown() {
        cleanup();
    }

    private void cleanup() {
        transactionTemplate.executeWithoutResult(status ->
                userRepository.findByEmailIgnoreCase(CLASS_EMAIL).ifPresent(user -> {
                    for (Account account : accountRepository.findByUserIdOrderByCreatedAtDesc(user.getId())) {
                        positionRepository.findByAccountIdOrderByInstrumentIdAsc(account.getId())
                                .forEach(positionRepository::delete);
                        accountRepository.delete(account);
                    }
                    userRepository.delete(user);
                }));
    }

    private static Candle candle(
            String instrumentId, String interval, Instant openTime, String close) {
        return new Candle(
                instrumentId, "TEST", interval, openTime,
                new BigDecimal(close), new BigDecimal(close),
                new BigDecimal(close), new BigDecimal(close),
                new BigDecimal("100"), "TEST", Instant.now(), Instant.now());
    }

    /** 日线是昨天、5 分钟是今天：现价取 5 分钟收盘（盘中新 K 线不被日线忽略）。 */
    @Test
    void latestClosePrefersNewerFineIntervalOverOlderDaily() {
        String instrumentId = "TEST:LC:" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.now().truncatedTo(ChronoUnit.SECONDS);
        candleRepository.save(candle(instrumentId, "1d", now.minus(1, ChronoUnit.DAYS), "100"));
        candleRepository.save(candle(instrumentId, "5m", now.minus(5, ChronoUnit.MINUTES), "102.5"));

        assertThat(valuationService.latestClose(instrumentId))
                .hasValueSatisfying(close -> assertThat(close).isEqualByComparingTo("102.5"));
    }

    /** open_time 相同：取周期更细的（5m 胜过 1d）。 */
    @Test
    void latestClosePrefersFinerIntervalOnSameOpenTime() {
        String instrumentId = "TEST:LC:" + UUID.randomUUID().toString().substring(0, 8);
        Instant openTime = Instant.now().truncatedTo(ChronoUnit.SECONDS);
        candleRepository.save(candle(instrumentId, "1d", openTime, "100"));
        candleRepository.save(candle(instrumentId, "5m", openTime, "101"));

        assertThat(valuationService.latestClose(instrumentId))
                .hasValueSatisfying(close -> assertThat(close).isEqualByComparingTo("101"));
    }

    /** 只有日线：取日线收盘。 */
    @Test
    void latestCloseFallsBackToDailyWhenOnlyDailyExists() {
        String instrumentId = "TEST:LC:" + UUID.randomUUID().toString().substring(0, 8);
        candleRepository.save(
                candle(instrumentId, "1d", Instant.now().minus(1, ChronoUnit.DAYS), "99.9"));

        assertThat(valuationService.latestClose(instrumentId))
                .hasValueSatisfying(close -> assertThat(close).isEqualByComparingTo("99.9"));
    }

    /** 一个周期都没有：返回空（调用方回退 markPrice / 均价）。 */
    @Test
    void latestCloseReturnsEmptyWithoutCandles() {
        String instrumentId = "TEST:LC:" + UUID.randomUUID().toString().substring(0, 8);

        assertThat(valuationService.latestClose(instrumentId)).isEmpty();
    }

    /** 估值口径 markPrice 保持不变（本轮不改）：只有 5m 时取不到（不在 1d / 1h 里）。 */
    @Test
    void markPriceKeepsValuationScopeDailyThenHourly() {
        String instrumentId = "TEST:LC:" + UUID.randomUUID().toString().substring(0, 8);
        candleRepository.save(candle(
                instrumentId, "5m", Instant.now().minus(5, ChronoUnit.MINUTES), "102.5"));

        assertThat(valuationService.markPrice(instrumentId)).isEmpty();
    }

    // —— 需求 A12：保证金持仓的权益口径 ——

    private Account newAccount(String cash) {
        return accountRepository.save(new Account(
                UUID.randomUUID(), userId, "PAPER", "CRYPTO", "USDT",
                new BigDecimal(cash), "估值测试", Instant.now()));
    }

    private void savePosition(
            Account account, String instrumentId, String qty, String avg, String direction,
            int leverage, String margin) {
        Position position = new Position(
                account.getId(), instrumentId, new BigDecimal(qty), new BigDecimal(avg), null);
        position.setDirection(direction);
        position.setLeverage(leverage);
        position.setMargin(new BigDecimal(margin));
        positionRepository.save(position);
    }

    private String candleInstrument(String close) {
        String instrumentId = "TEST:EQ:" + UUID.randomUUID().toString().substring(0, 8);
        candleRepository.save(candle(
                instrumentId, "1d", Instant.now().minus(1, ChronoUnit.DAYS), close));
        return instrumentId;
    }

    /** 2 倍多头：现金 950 + 保证金 50 + 浮盈 10（标记价 110、均价 100、数量 1）= 1010。 */
    @Test
    void equityOf_twoXLongIsCashPlusMarginPlusUnrealized() {
        String instrumentId = candleInstrument("110");
        Account account = newAccount("950");
        savePosition(account, instrumentId, "1", "100", "LONG", 2, "50");

        assertThat(valuationService.equityOf(account)).isEqualByComparingTo("1010");
    }

    /** 空头：现金 950 + 保证金 50 + 浮盈 10（均价 100、标记价 90、数量 1）= 1010。 */
    @Test
    void equityOf_shortUsesReversedUnrealized() {
        String instrumentId = candleInstrument("90");
        Account account = newAccount("950");
        savePosition(account, instrumentId, "1", "100", "SHORT", 2, "50");

        assertThat(valuationService.equityOf(account)).isEqualByComparingTo("1010");
    }

    /** 存量行 margin = 0 的 1 倍多头：与旧公式「现金 + 数量 × 标记价」一致。 */
    @Test
    void equityOf_legacyLongWithoutMarginMatchesOldFormula() {
        String instrumentId = candleInstrument("105");
        Account account = newAccount("0");
        savePosition(account, instrumentId, "2", "100", "LONG", 1, "0");

        // 旧公式：0 + 2 × 105 = 210
        assertThat(valuationService.equityOf(account)).isEqualByComparingTo("210");
    }
}
