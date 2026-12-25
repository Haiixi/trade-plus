package com.tradepulse.account.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.UUID;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.account.domain.AccountCashLedger;
import com.tradepulse.account.dto.request.AuthorizationUpdateRequest;
import com.tradepulse.account.dto.request.CashAdjustRequest;
import com.tradepulse.account.dto.request.CreateManagedAccountRequest;
import com.tradepulse.account.dto.request.FreezeAccountRequest;
import com.tradepulse.account.dto.request.UpdateAccountMetaCommand;
import com.tradepulse.account.dto.response.AccountOptionsResponse;
import com.tradepulse.account.dto.response.AccountView;
import com.tradepulse.account.dto.response.CashLedgerPageResponse;
import com.tradepulse.account.dto.response.FreezeAccountResponse;
import com.tradepulse.account.repo.AccountCashLedgerRepository;
import com.tradepulse.account.support.AccountAuthStatus;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.config.TradePulseProperties;
import com.tradepulse.exchange.crypto.SecretCrypto;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.domain.Secret;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.exchange.repo.SecretRepository;
import com.tradepulse.exchange.service.ExchangeConnectionService;
import com.tradepulse.execution.ExecutionBucketGate;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.PaperAudit;
import com.tradepulse.paper.domain.RiskRule;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.RiskRuleRepository;
import com.tradepulse.paper.service.PaperAuditService;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.trade.service.AccountMembershipLock;
import com.tradepulse.trade.service.TradeTaskService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;
import lombok.RequiredArgsConstructor;

/**
 * 账户管理（需求 §4）：三类账户（自有 / 币圈 / A 股）× 两种模式（模拟 / 实盘）、
 * 冻结与解冻、入金出金重置与资金流水、交易所授权绑定。
 *
 * <p>存量账户迁移为自有账户（V50），旧 /api/v1/paper/accounts 接口行为不变；
 * 本服务是新包 com.tradepulse.account 的统一入口，与 PaperService 共用 paper 审计
 * 与仓储，但不依赖 PaperService（无 Bean 循环依赖）。
 */
@Service
@RequiredArgsConstructor
public class AccountManagementService {

    private static final String MODE_PAPER = "PAPER";
    private static final String MODE_LIVE = "LIVE";
    private static final String ORDER_STATUS_NEW = "NEW";
    private static final String NETWORK_MAINNET = "MAINNET";
    private static final String CONNECTION_STATUS_ACTIVE = "ACTIVE";
    private static final String CONNECTION_PERMISSIONS = "SPOT_READ,SPOT_TRADE";
    private static final int MAX_PAGE_SIZE = 100;
    private static final int MAX_CASH_SCALE = 8;
    /** 手续费率最多 8 位小数（与 accounts.fee_rate NUMERIC(12,8) 一致）。 */
    private static final int MAX_FEE_RATE_SCALE = 8;
    private static final BigDecimal MIN_FEE_RATE = BigDecimal.ZERO;
    private static final BigDecimal MAX_FEE_RATE_EXCLUSIVE = BigDecimal.ONE;
    private static final Set<String> CATEGORIES = Set.of(
            Account.CATEGORY_OWN, Account.CATEGORY_CRYPTO, Account.CATEGORY_A_SHARE);
    private static final Set<String> MODES = Set.of(MODE_PAPER, MODE_LIVE);
    private static final Set<String> VENUES = Set.of("BINANCE", "OKX", "OKX_DEMO", "DEEPCOIN");
    private static final Set<String> NETWORKS = Set.of(NETWORK_MAINNET, "TESTNET");
    private static final Set<String> CASH_TYPES = Set.of("DEPOSIT", "WITHDRAW", "RESET");
    private static final Set<String> ASSET_CLASSES = Set.of("CN_STOCK", "CRYPTO");
    private static final String DEFAULT_PAPER_CASH = "10000";

    private final AccountRepository accountRepository;
    private final AccountCashLedgerRepository ledgerRepository;
    private final OrderRepository orderRepository;
    private final RiskRuleRepository riskRuleRepository;
    private final StrategyAllocationRepository allocationRepository;
    private final ConnectionRepository connectionRepository;
    private final SecretRepository secretRepository;
    private final SecretCrypto secretCrypto;
    private final ExchangeConnectionService exchangeConnectionService;
    private final PaperAuditService auditService;
    private final TradePulseProperties properties;
    private final com.tradepulse.trade.repo.TradeTaskRepository tradeTaskRepository;
    private final com.tradepulse.trade.repo.TradeTaskLogRepository tradeTaskLogRepository;
    private final com.tradepulse.trade.service.TradeTaskLock tradeTaskLock;
    private final AccountMembershipLock accountMembershipLock;
    private final TradeTaskService tradeTaskService;
    private final ExecutionBucketGate bucketGate;

    @PersistenceContext
    private EntityManager entityManager;

    // —— 表单选项 ——

    /** 新建账户表单选项：交易所固定四家、出口 IP 来自配置、A股与实盘自动交易未就绪。 */
    @Transactional(readOnly = true)
    public AccountOptionsResponse options() {
        List<AccountOptionsResponse.VenueOption> venues = List.of(
                new AccountOptionsResponse.VenueOption(
                        "DEEPCOIN", "深币", "Deepcoin", true, false,
                        "https://www.deepcoin.com/docs/zh/authentication",
                        "https://eee.ip66h5.com/ps/zh/helpcenter/article/65"),
                new AccountOptionsResponse.VenueOption(
                        "BINANCE", "币安", "Binance", false, true,
                        "https://www.binance.com/en/support/faq/detail/360002502072",
                        "https://www.binance.com/en/my/settings/api-management"),
                new AccountOptionsResponse.VenueOption(
                        "OKX", "OKX", "OKX", true, true,
                        "https://www.okx.com/docs-v5/en/#overview-authentication",
                        "https://www.okx.com/zh-hans/help/api-faq"),
                new AccountOptionsResponse.VenueOption(
                        "OKX_DEMO", "OKX 模拟盘", "OKX Demo", true, true,
                        "https://www.okx.com/docs-v5/en/#overview-demo-trading-services",
                        "https://www.my.okx.com/help-center"));
        List<String> egressIps = properties.account() == null || properties.account().egressIps() == null
                ? List.of()
                : properties.account().egressIps().stream()
                        .filter(ip -> ip != null && !ip.isBlank())
                        .map(String::trim)
                        .toList();
        return new AccountOptionsResponse(venues, egressIps, DEFAULT_PAPER_CASH, false, false);
    }

    // —— 创建 ——

    /** 新建账户（需求 §4.1 / §4.6 校验规则）：创建后建风控行并写 INITIAL 流水。 */
    @Transactional
    public AccountView create(AuthUserPrincipal principal, CreateManagedAccountRequest request) {
        String category = parseEnum(request.category(), CATEGORIES, "category",
                "category must be OWN, CRYPTO, or A_SHARE",
                "category 必须是 OWN、CRYPTO 或 A_SHARE");
        if (Account.CATEGORY_A_SHARE.equals(category)) {
            throw validation("A_SHARE_NOT_OPEN", "A股账户暂未开放，A股模拟需求请使用自有账户（A股市场）");
        }
        String mode = request.mode() == null || request.mode().isBlank()
                ? MODE_PAPER
                : parseEnum(request.mode(), MODES, "mode",
                        "mode must be PAPER or LIVE", "mode 必须是 PAPER 或 LIVE");
        if (Account.CATEGORY_OWN.equals(category) && MODE_LIVE.equals(mode)) {
            throw validation("OWN_ACCOUNT_PAPER_ONLY", "自有账户只能选择模拟");
        }
        if (MODE_LIVE.equals(mode) && !Account.CATEGORY_CRYPTO.equals(category)) {
            throw validation("LIVE_REQUIRES_CRYPTO", "只有币圈账户可以选实盘");
        }
        String name = requireName(request.name());
        BigDecimal cash = parseCash(request.cash());
        String notes = validateNotes(request.notes());
        BigDecimal feeRate = parseOptionalFeeRate(request.feeRate());

        String venue = null;
        if (Account.CATEGORY_CRYPTO.equals(category)) {
            venue = request.venue() == null || request.venue().isBlank()
                    ? null
                    : parseEnum(request.venue(), VENUES, "venue",
                            "venue must be BINANCE, OKX, OKX_DEMO, or DEEPCOIN",
                            "venue 必须是 BINANCE、OKX、OKX_DEMO 或 DEEPCOIN");
            if (venue == null) {
                throw validation("VENUE_REQUIRED", "币圈账户必须选择交易所");
            }
        } else if (request.venue() != null && !request.venue().isBlank()) {
            throw validation("VENUE_NOT_ALLOWED", "只有币圈账户需要选择交易所");
        }

        boolean live = MODE_LIVE.equals(mode);
        String network = null;
        if (live) {
            network = request.network() == null || request.network().isBlank()
                    ? NETWORK_MAINNET
                    : parseEnum(request.network(), NETWORKS, "network",
                            "network must be TESTNET or MAINNET", "network 必须是 TESTNET 或 MAINNET");
            if (request.authorization() == null
                    && (request.connectionPublicId() == null || request.connectionPublicId().isBlank())) {
                throw validation("AUTH_REQUIRED", "实盘账户必须填写交易所授权信息");
            }
        }

        String assetClass;
        if (Account.CATEGORY_OWN.equals(category)) {
            assetClass = request.assetClass() == null || request.assetClass().isBlank()
                    ? null
                    : parseEnum(request.assetClass(), ASSET_CLASSES, "assetClass",
                            "assetClass must be CN_STOCK or CRYPTO",
                            "assetClass 必须是 CN_STOCK 或 CRYPTO");
            if (assetClass == null) {
                throw validation("ASSET_CLASS_REQUIRED", "必须提供 assetClass（CN_STOCK 或 CRYPTO）");
            }
        } else {
            // CRYPTO 账户市场固定为加密货币：缺省即可，传了别的值直接拒绝
            if (request.assetClass() != null && !request.assetClass().isBlank()
                    && !"CRYPTO".equalsIgnoreCase(request.assetClass().trim())) {
                throw validation("ASSET_CLASS_FIXED", "币圈账户的市场固定为加密货币（CRYPTO）");
            }
            assetClass = "CRYPTO";
        }
        String currency = "CN_STOCK".equals(assetClass) ? "CNY" : "USDT";

        Instant now = Instant.now();
        Account account =
                new Account(UUID.randomUUID(), principal.getUserId(), mode, assetClass, currency,
                        cash, name, now);
        account.setCategory(category);
        account.setVenue(venue);
        account.setNotes(notes);
        account.setFeeRate(feeRate);
        account.setBalanceSource(live ? Account.BALANCE_SOURCE_MANUAL : Account.BALANCE_SOURCE_SYSTEM);
        account.setUpdatedAt(now);
        accountRepository.save(account);
        riskRuleRepository.save(new RiskRule(account.getId(), now));
        ledgerRepository.save(new AccountCashLedger(
                account.getId(), principal.getUserId(), AccountCashLedger.TYPE_INITIAL,
                cash, cash, "初始资金", now));

        if (live) {
            if (request.connectionPublicId() != null && !request.connectionPublicId().isBlank()) {
                bindExistingConnection(principal, account, venue, request.connectionPublicId());
            } else {
                createConnection(principal, account, venue, network,
                        request.authorization().apiKey(),
                        request.authorization().apiSecret(),
                        request.authorization().passphrase());
            }
        }
        return toView(account);
    }

    /** 复用已有连接建实盘账户（需求 §2.4）：必须本人、同交易所、未绑定其他账户。 */
    private void bindExistingConnection(
            AuthUserPrincipal principal, Account account, String venue, String connectionPublicIdRaw) {
        UUID connectionPublicId = parseUuid(connectionPublicIdRaw, "connectionPublicId");
        Connection connection = connectionRepository
                .findByPublicId(connectionPublicId)
                .orElseThrow(() -> validation("CONNECTION_NOT_FOUND", "所选交易所连接不存在"));
        if (!connection.getUserId().equals(principal.getUserId())) {
            throw new ApiException(ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN,
                    "Connection access denied").withMessageZh("无权使用该交易所连接");
        }
        if (!venue.equalsIgnoreCase(connection.getVenue())) {
            throw validation("VENUE_MISMATCH", "所选交易所连接的交易所与账户不一致");
        }
        if (connection.getAccountId() != null) {
            throw validation("CONNECTION_ALREADY_BOUND", "所选交易所连接已绑定其他账户");
        }
        connection.setAccountId(account.getId());
    }

    private void createConnection(
            AuthUserPrincipal principal,
            Account account,
            String venue,
            String network,
            String apiKeyRaw,
            String apiSecretRaw,
            String passphraseRaw) {
        String apiKey = requireText(apiKeyRaw, "apiKey");
        String apiSecret = requireText(apiSecretRaw, "apiSecret");
        String passphrase = passphraseRaw == null || passphraseRaw.isBlank()
                ? null
                : passphraseRaw.trim();
        if (requiresPassphrase(venue) && passphrase == null) {
            throw validation("PASSPHRASE_REQUIRED", venue + " 必须提供 passphrase");
        }
        Connection connection = new Connection(
                UUID.randomUUID(),
                principal.getUserId(),
                venue,
                network,
                account.getName(),
                CONNECTION_PERMISSIONS,
                "PENDING",
                null,
                null,
                Instant.now());
        connection.setAccountId(account.getId());
        connectionRepository.save(connection);
        secretRepository.save(new Secret(
                connection.getId(),
                secretCrypto.seal(apiKey),
                secretCrypto.seal(apiSecret),
                passphrase == null ? null : secretCrypto.seal(passphrase)));
    }

    // —— 查、改 ——

    @Transactional(readOnly = true)
    public AccountView get(AuthUserPrincipal principal, String publicId) {
        return toView(requireOwnedAccountStrict(principal, publicId));
    }

    /**
     * 改名称 / 备注 / 手续费率（需求 §4.2）：至少一项；冻结中允许。notes 与 feeRate 显式传
     * null（feeRate 也可传空串）清空，字段是否存在由 Controller 判定后传入命令。
     */
    @Transactional
    public AccountView patch(
            AuthUserPrincipal principal, String publicId, UpdateAccountMetaCommand command) {
        Account account = requireOwnedAccountStrict(principal, publicId);
        if (!command.changeName() && !command.changeNotes() && !command.changeFeeRate()) {
            throw validation("NOTHING_TO_UPDATE", "至少提供 name、notes 或 feeRate 一项");
        }
        if (command.changeName()) {
            String name = command.name();
            if (name == null || name.isBlank()) {
                throw validation("NAME_REQUIRED", "name 不能为空");
            }
            if (name.trim().length() > 64) {
                throw validation("NAME_TOO_LONG", "name 长度不能超过 64 个字符");
            }
            account.setName(name.trim());
        }
        if (command.changeNotes()) {
            String notes = command.notes();
            if (notes != null && notes.length() > 500) {
                throw validation("NOTES_TOO_LONG", "notes 长度不能超过 500 个字符");
            }
            account.setNotes(notes == null || notes.isBlank() ? null : notes.trim());
        }
        if (command.changeFeeRate()) {
            // null / 空串 = 清除（回到默认 0.0005）；否则按十进制校验
            account.setFeeRate(parseOptionalFeeRate(command.feeRate()));
        }
        account.setUpdatedAt(Instant.now());
        return toView(account);
    }

    // —— 冻结 / 解冻 ——

    /** 冻结（需求 §4.3）：仅 ACTIVE 可冻结；默认撤销 NEW 模拟挂单，实盘挂单不动。 */
    @Transactional
    public FreezeAccountResponse freeze(
            AuthUserPrincipal principal, String publicId, FreezeAccountRequest request) {
        Account account = requireOwnedAccountStrict(principal, publicId);
        // F-42：冻结会导入存量订阅并写 task.allocation_id 映射、撤单与改账户状态；必须在任何
        // 业务行锁/决策之前取得账户门。无待导入候选时由 lockImportGatesForFreeze 取账户门；
        // 有候选时调用 lockAll 隐式派生账户门（保持 r10b spy 在取门前暂停的兼容性）。
        tradeTaskService.lockImportGatesForFreeze(account.getUserId(), account);
        entityManager.flush();
        entityManager.clear();
        account = requireOwnedAccountStrict(principal, publicId);
        if (Account.STATUS_FROZEN.equals(account.getStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Account is already frozen")
                    .withMessageZh("账户已处于冻结状态，无需重复冻结");
        }
        // F-10：冻结清单查询与并发开启 / 恢复按账户串行（咨询锁在桶门之后）。
        // 取锁后刷新账户并复核冻结，防止等待期间另一冻结事务已提交。
        accountMembershipLock.lock(account.getId());
        accountMembershipLock.refresh(account);
        if (Account.STATUS_FROZEN.equals(account.getStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Account is already frozen")
                    .withMessageZh("账户已处于冻结状态，无需重复冻结");
        }
        // F-07：撤单前先按 id 升序锁定该账户全部开启中的交易行（第一处争用资源），
        // 与计划开仓事务串行化：执行先提交则其订单在此后的撤单查询中可见并被撤销；
        // 冻结先提交则执行在守卫处读到暂停状态并拒绝。
        List<com.tradepulse.trade.domain.TradeTask> lockedTasks = new java.util.ArrayList<>();
        for (com.tradepulse.trade.domain.TradeTask task : tradeTaskRepository
                .findByAccountIdAndEnabledTrue(account.getId()).stream()
                .sorted(java.util.Comparator.comparing(com.tradepulse.trade.domain.TradeTask::getId))
                .toList()) {
            try {
                tradeTaskLock.lock(task);
                lockedTasks.add(task);
            } catch (jakarta.persistence.EntityNotFoundException ex) {
                // 清单查询后该行已被并发删除：从待处理清单移除，不让冻结失败。
            }
        }
        // 锁后按刷新后的最新状态过滤：只暂停仍处于开启中的交易（关闭先提交则保持关闭且无暂停原因）。
        lockedTasks = lockedTasks.stream()
                .filter(com.tradepulse.trade.domain.TradeTask::isEnabled)
                .toList();
        // F-10（第 11 轮）：把该账户下仍处于运行状态、但尚无交易行的存量订阅在同一冻结事务内
        // 导入为「已暂停（ACCOUNT_FROZEN）」交易（IMPORTED + SUSPENDED 日志），解冻后仍需显式
        // 恢复。已在账户咨询锁内且此前只做只读查询；不取锁、不刷新账户、不建资金桶；异常上抛
        // 使整笔冻结回滚（全有或全无）。
        int importedSubscriptions =
                tradeTaskService.importRunningSubscriptionsOnFreeze(account.getUserId(), account);
        boolean cancelOpenOrders = request.cancelOpenOrders() == null || request.cancelOpenOrders();
        int cancelledOrders = 0;
        int liveOpenOrders = 0;
        Instant now = Instant.now();
        if (cancelOpenOrders) {
            for (Order order : orderRepository.findByAccountIdAndStatus(account.getId(), ORDER_STATUS_NEW)) {
                if (MODE_PAPER.equals(order.getMode())) {
                    // F-43：条件 CAS 只撤销仍为 NEW 的模拟单，不覆盖并发推进的状态。
                    if (orderRepository.cancelNewOrder(order.getId(), now) > 0) {
                        cancelledOrders++;
                    }
                } else {
                    liveOpenOrders++;
                }
            }
        }
        String reason = normalizeReason(request.reason());
        account.setStatus(Account.STATUS_FROZEN);
        account.setFrozenAt(now);
        account.setFrozenReason(reason);
        account.setUpdatedAt(now);
        StringBuilder detail = new StringBuilder("冻结账户");
        if (reason != null) {
            detail.append("：原因 ").append(reason);
        }
        detail.append("；撤销模拟挂单 ").append(cancelledOrders).append(" 笔");
        if (liveOpenOrders > 0) {
            detail.append("；实盘挂单 ").append(liveOpenOrders)
                    .append(" 笔未撤销，请到交易所手动撤单");
        }
        int suspendedTrades = suspendTradesOnFreeze(lockedTasks, now);
        // 第 11 轮（F-10）：操作记录的暂停交易数包含冻结事务内导入的存量订阅；M=0 时与第 10 轮
        // 文案完全一致（仅 N>0 时输出「暂停交易 N 个」）；M>0 时在总数后追加其中导入数。
        int totalSuspended = suspendedTrades + importedSubscriptions;
        if (totalSuspended > 0) {
            detail.append("；暂停交易 ").append(totalSuspended).append(" 个（解冻后不自动恢复）");
        }
        if (importedSubscriptions > 0) {
            detail.append("；其中冻结时导入存量订阅 ").append(importedSubscriptions).append(" 个");
        }
        auditService.record(account, PaperAudit.ACTION_FREEZE, detail.toString());
        return FreezeAccountResponse.of(toView(account), cancelledOrders, liveOpenOrders);
    }

    /**
     * 冻结联动（需求 §6 Q-7）：该账户下开启中的交易全部置为「已暂停（ACCOUNT_FROZEN）」并各写一条
     * SUSPENDED 日志；解冻后不自动恢复，由用户在交易管理批量恢复（resume-by-reason）。
     *
     * <p>既有交易仍直接用仓储更新（保持第 8 轮结论的行锁顺序：先交易行锁，再按 orders → accounts
     * 写）；第 11 轮起「冻结时导入存量订阅」经 {@link TradeTaskService} 完成，其不依赖账户服务，
     * 不构成循环依赖。
     */
    private int suspendTradesOnFreeze(
            List<com.tradepulse.trade.domain.TradeTask> lockedTasks, Instant now) {
        int suspended = 0;
        for (com.tradepulse.trade.domain.TradeTask task : lockedTasks) {
            if (com.tradepulse.trade.domain.TradeTask.REASON_ACCOUNT_FROZEN.equals(task.getSuspendedReason())) {
                continue;
            }
            task.setSuspendedReason(com.tradepulse.trade.domain.TradeTask.REASON_ACCOUNT_FROZEN);
            task.setUpdatedAt(now);
            tradeTaskRepository.save(task);
            tradeTaskLogRepository.save(com.tradepulse.trade.domain.TradeTaskLog.warn(
                    task.getId(), task.getUserId(), com.tradepulse.trade.domain.TradeTaskLog.EVENT_SUSPENDED,
                    "账户已冻结，交易暂停（原因 ACCOUNT_FROZEN）"));
            suspended++;
        }
        return suspended;
    }

    /** 解冻（需求 §4.3 / §4.6）：实盘账户要求授权校验通过（ACTIVE）。 */
    @Transactional
    public AccountView unfreeze(AuthUserPrincipal principal, String publicId) {
        Account account = requireOwnedAccountStrict(principal, publicId);
        // F-42：账户状态写者先取账户门，门后重读最新账户与连接状态。
        bucketGate.lockAccount(account.getId());
        entityManager.flush();
        entityManager.clear();
        account = requireOwnedAccountStrict(principal, publicId);
        if (!Account.STATUS_FROZEN.equals(account.getStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Account is not frozen")
                    .withMessageZh("账户未处于冻结状态");
        }
        if (AccountAuthStatus.isLiveCrypto(account)) {
            Connection connection = connectionRepository.findByAccountId(account.getId()).orElse(null);
            if (connection == null || !CONNECTION_STATUS_ACTIVE.equals(connection.getStatus())) {
                throw validation("AUTH_NOT_ACTIVE", "请先完成交易所授权校验，再解冻实盘账户");
            }
        }
        account.setStatus(Account.STATUS_ACTIVE);
        account.setFrozenAt(null);
        account.setFrozenReason(null);
        account.setUpdatedAt(Instant.now());
        auditService.record(account, PaperAudit.ACTION_UNFREEZE, "解冻账户");
        return toView(account);
    }

    // —— 金额 ——

    /** 入金 / 出金 / 重置（需求 §4.4）：每次写流水并审计；冻结拒绝；实盘只允许 RESET。 */
    @Transactional
    public AccountView cash(AuthUserPrincipal principal, String publicId, CashAdjustRequest request) {
        Account account = requireOwnedAccountStrict(principal, publicId);
        // F-42：修改现金与分配总额校验共享账户门，门后重读最新账户与分配合计。
        bucketGate.lockAccount(account.getId());
        entityManager.flush();
        entityManager.clear();
        account = requireOwnedAccountStrict(principal, publicId);
        if (Account.STATUS_FROZEN.equals(account.getStatus())) {
            throw validation("ACCOUNT_FROZEN", "账户已冻结，冻结期间不能调整金额，请先解冻");
        }
        String type = request.type() == null || request.type().isBlank()
                ? null
                : request.type().trim().toUpperCase(Locale.ROOT);
        if (type == null || !CASH_TYPES.contains(type)) {
            throw validation("TYPE_INVALID", "type 必须是 DEPOSIT、WITHDRAW 或 RESET");
        }
        if (MODE_LIVE.equals(account.getMode()) && !"RESET".equals(type)) {
            throw validation("LIVE_CASH_RESET_ONLY", "实盘账户余额以交易所为准，只能手动重设");
        }
        BigDecimal amount = parseAmount(type, request.amount());
        BigDecimal cash = account.getCash() == null ? BigDecimal.ZERO : account.getCash();
        BigDecimal balanceAfter;
        String action;
        String actionLabel;
        switch (type) {
            case "DEPOSIT" -> {
                balanceAfter = cash.add(amount);
                action = PaperAudit.ACTION_CASH_DEPOSIT;
                actionLabel = "入金";
            }
            case "WITHDRAW" -> {
                BigDecimal after = cash.subtract(amount);
                if (after.compareTo(BigDecimal.ZERO) < 0) {
                    throw validation("INSUFFICIENT_CASH", "余额不足：当前余额 "
                            + decimalString(cash) + "，无法出金 " + decimalString(amount));
                }
                BigDecimal allocated = allocatedOf(account);
                if (allocated.compareTo(after) > 0) {
                    throw validation("BELOW_ALLOCATED", "出金后余额低于已分配给策略的资金（已分配 "
                            + decimalString(allocated) + "），请先调低策略资金分配");
                }
                balanceAfter = after;
                action = PaperAudit.ACTION_CASH_WITHDRAW;
                actionLabel = "出金";
            }
            default -> {
                BigDecimal allocated = allocatedOf(account);
                if (allocated.compareTo(amount) > 0) {
                    throw validation("BELOW_ALLOCATED", "重置后余额低于已分配给策略的资金（已分配 "
                            + decimalString(allocated) + "），请先调低策略资金分配");
                }
                balanceAfter = amount;
                action = PaperAudit.ACTION_CASH_RESET;
                actionLabel = "重置余额";
            }
        }
        Instant now = Instant.now();
        String note = normalizeNote(request.note());
        account.setCash(balanceAfter);
        account.setUpdatedAt(now);
        ledgerRepository.save(new AccountCashLedger(
                account.getId(),
                account.getUserId(),
                type,
                balanceAfter.subtract(cash),
                balanceAfter,
                note,
                now));
        auditService.record(account, action, actionLabel + " " + decimalString(amount)
                + "，变动后余额 " + decimalString(balanceAfter));
        return toView(account);
    }

    /** 资金流水分页（需求 §4.4）：时间倒序。 */
    @Transactional(readOnly = true)
    public CashLedgerPageResponse cashLedger(
            AuthUserPrincipal principal, String publicId, int page, int size) {
        Account account = requireOwnedAccountStrict(principal, publicId);
        int safePage = Math.max(page, 0);
        int safeSize = Math.min(Math.max(size, 1), MAX_PAGE_SIZE);
        Page<AccountCashLedger> result = ledgerRepository.findByAccountId(
                account.getId(),
                PageRequest.of(safePage, safeSize, Sort.by(Sort.Direction.DESC, "createdAt", "id")));
        List<CashLedgerPageResponse.CashLedgerItem> items = result.getContent().stream()
                .map(row -> new CashLedgerPageResponse.CashLedgerItem(
                        row.getId(),
                        row.getType(),
                        decimalString(row.getAmount()),
                        decimalString(row.getBalanceAfter()),
                        row.getNote(),
                        row.getCreatedAt()))
                .toList();
        return new CashLedgerPageResponse(items, safePage, safeSize, result.getTotalElements());
    }

    // —— 授权 ——

    /**
     * 录入 / 更新交易所授权（需求 §3.7 / §4.2）：已绑定则更新该连接（重新加密三项、
     * 状态回 PENDING），未绑定则新建连接；平台固定申请交易+只读权限，不申请提现/划转。
     */
    @Transactional
    public AccountView updateAuthorization(
            AuthUserPrincipal principal, String publicId, AuthorizationUpdateRequest request) {
        Account account = requireOwnedAccountStrict(principal, publicId);
        if (!AccountAuthStatus.isLiveCrypto(account)) {
            throw validation("AUTH_ONLY_LIVE_CRYPTO", "只有实盘币圈账户可以配置交易所授权");
        }
        String venue = account.getVenue();
        String apiKey = requireText(request.apiKey(), "apiKey");
        String apiSecret = requireText(request.apiSecret(), "apiSecret");
        String passphrase = request.passphrase() == null || request.passphrase().isBlank()
                ? null
                : request.passphrase().trim();
        if (requiresPassphrase(venue) && passphrase == null) {
            throw validation("PASSPHRASE_REQUIRED", venue + " 必须提供 passphrase");
        }
        String network = request.network() == null || request.network().isBlank()
                ? null
                : parseEnum(request.network(), NETWORKS, "network",
                        "network must be TESTNET or MAINNET", "network 必须是 TESTNET 或 MAINNET");
        Instant now = Instant.now();
        Connection connection = connectionRepository.findByAccountId(account.getId()).orElse(null);
        if (connection == null) {
            connection = new Connection(
                    UUID.randomUUID(),
                    principal.getUserId(),
                    venue,
                    network == null ? NETWORK_MAINNET : network,
                    account.getName(),
                    CONNECTION_PERMISSIONS,
                    "PENDING",
                    null,
                    null,
                    now);
            connection.setAccountId(account.getId());
            connectionRepository.save(connection);
        } else {
            if (network != null) {
                connection.setNetwork(network);
            }
            connection.setStatus("PENDING");
            connection.setStatusReason(null);
            connection.setLastError(null);
            connection.setLastVerifiedAt(null);
            connectionRepository.save(connection);
        }
        Secret secret = secretRepository.findByConnectionId(connection.getId()).orElse(null);
        String apiKeyEnc = secretCrypto.seal(apiKey);
        String apiSecretEnc = secretCrypto.seal(apiSecret);
        String passphraseEnc = passphrase == null ? null : secretCrypto.seal(passphrase);
        if (secret == null) {
            secretRepository.save(new Secret(connection.getId(), apiKeyEnc, apiSecretEnc, passphraseEnc));
        } else {
            secret.setApiKeyEnc(apiKeyEnc);
            secret.setApiSecretEnc(apiSecretEnc);
            secret.setPassphraseEnc(passphraseEnc);
            secretRepository.save(secret);
        }
        account.setUpdatedAt(now);
        // 审计不含任何密钥内容
        auditService.record(
                account,
                PaperAudit.ACTION_AUTH_UPDATE,
                "更新交易所授权：" + venue + " / " + connection.getNetwork() + "，状态待校验");
        return toView(account);
    }

    /** 校验授权（需求 §3.8）：委托交易所连接的校验逻辑；深币暂不支持，保持 PENDING。 */
    @Transactional
    public AccountView verifyAuthorization(AuthUserPrincipal principal, String publicId) {
        Account account = requireOwnedAccountStrict(principal, publicId);
        if (!AccountAuthStatus.isLiveCrypto(account)) {
            throw validation("AUTH_ONLY_LIVE_CRYPTO", "只有实盘币圈账户可以配置交易所授权");
        }
        Connection connection = connectionRepository
                .findByAccountId(account.getId())
                .orElseThrow(() -> validation("AUTH_NOT_CONFIGURED", "尚未配置交易所授权，请先填写授权信息"));
        exchangeConnectionService.verifyConnection(connection);
        return toView(account);
    }

    // —— 内部 ——

    private BigDecimal allocatedOf(Account account) {
        BigDecimal allocated = allocationRepository.sumAllocatedByAccount(account.getId());
        return allocated == null ? BigDecimal.ZERO : allocated;
    }

    /** 需要 passphrase 的交易所（需求 §3.6）：深币与 OKX（含模拟盘）三项，币安两项。 */
    private static boolean requiresPassphrase(String venue) {
        return "DEEPCOIN".equals(venue) || (venue != null && venue.toUpperCase(Locale.ROOT).startsWith("OKX"));
    }

    private AccountView toView(Account account) {
        Connection connection = AccountAuthStatus.isLiveCrypto(account)
                ? connectionRepository.findByAccountId(account.getId()).orElse(null)
                : null;
        return new AccountView(
                account.getPublicId(),
                account.getName() == null ? "" : account.getName(),
                account.getCategory(),
                account.getMode(),
                account.getStatus(),
                account.getAssetClass(),
                account.getCurrency(),
                decimalString(account.getCash()),
                account.getVenue(),
                account.getBalanceSource(),
                account.getNotes(),
                account.isTestAccount(),
                account.getFrozenAt(),
                account.getFrozenReason(),
                AccountAuthStatus.statusOf(account, connection),
                connection == null ? null : connection.getLastVerifiedAt(),
                connection == null ? null : connection.getLastError(),
                connection == null ? null : connection.getStatusReason(),
                connection != null && CONNECTION_STATUS_ACTIVE.equals(connection.getStatus()),
                decimalString(allocatedOf(account)),
                account.getCreatedAt(),
                account.getUpdatedAt(),
                decimalString(account.getFeeRate()));
    }

    /** 与 PaperService.requireOwnedAccountStrict 同口径：不存在 404、非本人 403。 */
    private Account requireOwnedAccountStrict(AuthUserPrincipal principal, String publicId) {
        UUID id = parseUuid(publicId, "publicId");
        Account account = accountRepository
                .findByPublicId(id)
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Account not found")
                                        .withMessageZh("账户不存在"));
        if (!account.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Account access denied")
                    .withMessageZh("无权访问该账户");
        }
        return account;
    }

    private static String requireName(String raw) {
        if (raw == null || raw.isBlank()) {
            throw validation("NAME_REQUIRED", "必须提供 name（1-64 个字符）");
        }
        String name = raw.trim();
        if (name.length() > 64) {
            throw validation("NAME_TOO_LONG", "name 长度不能超过 64 个字符");
        }
        return name;
    }

    private static String validateNotes(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String notes = raw.trim();
        if (notes.length() > 500) {
            throw validation("NOTES_TOO_LONG", "notes 长度不能超过 500 个字符");
        }
        return notes;
    }

    private static String normalizeReason(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String reason = raw.trim();
        if (reason.length() > 255) {
            throw validation("REASON_TOO_LONG", "冻结原因长度不能超过 255 个字符");
        }
        return reason;
    }

    private static String normalizeNote(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String note = raw.trim();
        if (note.length() > 255) {
            throw validation("NOTE_TOO_LONG", "note 长度不能超过 255 个字符");
        }
        return note;
    }

    /** 创建金额：必填、> 0、最多 8 位小数。 */
    private static BigDecimal parseCash(String raw) {
        BigDecimal value = parseDecimal(raw, "cash", "必须提供 cash（大于 0，最多 8 位小数）");
        if (value.compareTo(BigDecimal.ZERO) <= 0) {
            throw validation("CASH_MUST_BE_POSITIVE", "cash 必须 > 0");
        }
        if (value.stripTrailingZeros().scale() > MAX_CASH_SCALE) {
            throw validation("CASH_TOO_MANY_DECIMALS", "cash 最多 8 位小数");
        }
        return value;
    }

    /**
     * 账户手续费率（A02）：null / 空串 = 未设置（清除）；否则必须是十进制字符串，
     * 0 ≤ feeRate &lt; 1 且最多 8 位小数。全部失败都返回 400 并带中文文案。
     */
    private static BigDecimal parseOptionalFeeRate(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        BigDecimal value;
        try {
            value = new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw validation("FEE_RATE_INVALID", "feeRate 必须是十进制数字字符串");
        }
        if (value.compareTo(MIN_FEE_RATE) < 0) {
            throw validation("FEE_RATE_INVALID", "feeRate 必须大于等于 0");
        }
        if (value.compareTo(MAX_FEE_RATE_EXCLUSIVE) >= 0) {
            throw validation("FEE_RATE_INVALID", "feeRate 必须小于 1");
        }
        if (value.stripTrailingZeros().scale() > MAX_FEE_RATE_SCALE) {
            throw validation("FEE_RATE_TOO_MANY_DECIMALS", "feeRate 最多 8 位小数");
        }
        return value;
    }

    /** 调整金额：DEPOSIT / WITHDRAW > 0；RESET >= 0。 */
    private static BigDecimal parseAmount(String type, String raw) {
        BigDecimal value = parseDecimal(raw, "amount", "必须提供 amount");
        if ("RESET".equals(type)) {
            if (value.compareTo(BigDecimal.ZERO) < 0) {
                throw validation("AMOUNT_INVALID", "RESET 的 amount 必须 >= 0");
            }
        } else if (value.compareTo(BigDecimal.ZERO) <= 0) {
            throw validation("AMOUNT_INVALID", "DEPOSIT / WITHDRAW 的 amount 必须 > 0");
        }
        return value;
    }

    private static BigDecimal parseDecimal(String raw, String field, String missingMessageZh) {
        if (raw == null || raw.isBlank()) {
            throw validation(field.toUpperCase(Locale.ROOT) + "_REQUIRED", missingMessageZh);
        }
        try {
            return new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw validation(field.toUpperCase(Locale.ROOT) + "_INVALID",
                    field + " 必须是十进制数字字符串");
        }
    }

    private static String requireText(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw validation(field.toUpperCase(Locale.ROOT) + "_REQUIRED", "必须提供 " + field);
        }
        return raw.trim();
    }

    private static String parseEnum(
            String raw, Set<String> allowed, String field, String message, String messageZh) {
        String value = requireText(raw, field).toUpperCase(Locale.ROOT);
        if (!allowed.contains(value)) {
            throw validation(field.toUpperCase(Locale.ROOT) + "_INVALID", messageZh + "（收到 "
                    + raw.trim() + "）");
        }
        return value;
    }

    private static ApiException validation(String code, String messageZh) {
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, code)
                .withMessageZh(messageZh);
    }

    private static UUID parseUuid(String raw, String field) {
        try {
            return UUID.fromString(raw.trim());
        } catch (Exception ex) {
            throw validation("UUID_INVALID", field + " 必须是 UUID");
        }
    }

    private static String decimalString(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }
}
