package com.tradepulse.book.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.function.Function;
import java.util.stream.Collectors;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.book.domain.Book;
import com.tradepulse.book.domain.BookMember;
import com.tradepulse.book.dto.request.BookMemberRequest;
import com.tradepulse.book.dto.request.CreateBookRequest;
import com.tradepulse.book.dto.request.ReplaceMembersRequest;
import com.tradepulse.book.dto.request.UpdateBookRequest;
import com.tradepulse.book.dto.response.BookDetailResponse;
import com.tradepulse.book.dto.response.BookListResponse;
import com.tradepulse.book.dto.response.BookMemberResponse;
import com.tradepulse.book.dto.response.BookSignalListResponse;
import com.tradepulse.book.dto.response.BookSignalResponse;
import com.tradepulse.book.repo.BookMemberRepository;
import com.tradepulse.book.repo.BookRepository;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.support.MoneyFormats;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

import org.springframework.data.domain.PageRequest;

@Service
@RequiredArgsConstructor
public class StrategyBookService {

    private static final Set<String> FUSION_POLICIES =
            Set.of("WEIGHT", "PRIORITY", "VOTE", "SAME_DIRECTION_SUM", "CONFLICT_DROP");
    private static final String MODE_PAPER = "PAPER";
    private static final String MODE_LIVE = "LIVE";
    private static final String VENUE_BINANCE = "BINANCE";
    private static final String NETWORK_TESTNET = "TESTNET";
    private static final String NETWORK_MAINNET = "MAINNET";
    private static final String CONNECTION_ACTIVE = "ACTIVE";

    private final BookRepository bookRepository;
    private final BookMemberRepository bookMemberRepository;
    private final StrategyRepository strategyRepository;
    private final AccountRepository accountRepository;
    private final ConnectionRepository connectionRepository;
    private final SignalRepository signalRepository;
    private final OrderRepository orderRepository;

    @Value("${tradepulse.exchange.allow-mainnet:false}")
    private boolean allowMainnet;

    @Transactional
    public BookDetailResponse create(AuthUserPrincipal principal, CreateBookRequest request) {
        String name = requireName(request.name());
        String assetClass = parseAssetClass(request.assetClass());
        String fusionPolicy = parseFusionPolicy(request.fusionPolicy());
        List<ResolvedMember> members = resolveMembers(principal.getUserId(), assetClass, request.members());

        Instant now = Instant.now();
        Book book =
                new Book(UUID.randomUUID(), principal.getUserId(), name, assetClass, fusionPolicy, now, now);
        bookRepository.save(book);
        persistMembers(book.getId(), members);
        return toDetail(book, members);
    }

    @Transactional(readOnly = true)
    public BookListResponse list(AuthUserPrincipal principal) {
        List<Book> books = bookRepository.findByUserIdOrderByUpdatedAtDesc(principal.getUserId());
        if (books.isEmpty()) {
            return new BookListResponse(List.of());
        }
        List<Long> bookIds = books.stream().map(Book::getId).toList();
        Map<Long, List<BookMember>> membersByBook =
                bookMemberRepository.findByBookIdInOrderBySortOrderAscIdAsc(bookIds).stream()
                        .collect(Collectors.groupingBy(BookMember::getBookId));
        Set<Long> strategyIds =
                membersByBook.values().stream()
                        .flatMap(List::stream)
                        .map(BookMember::getStrategyId)
                        .collect(Collectors.toSet());
        Map<Long, Strategy> strategies = loadStrategies(strategyIds);
        List<BookDetailResponse> items =
                books.stream()
                        .map(
                                book ->
                                        toDetail(
                                                book,
                                                toResolved(
                                                        membersByBook.getOrDefault(book.getId(), List.of()),
                                                        strategies)))
                        .toList();
        return new BookListResponse(items);
    }

    @Transactional(readOnly = true)
    public BookDetailResponse get(AuthUserPrincipal principal, String publicId) {
        Book book = requireAccessible(principal, publicId);
        return toDetail(book, loadResolvedMembers(book.getId()));
    }

    @Transactional(readOnly = true)
    public BookSignalListResponse listSignals(
            AuthUserPrincipal principal, String publicId, Integer limit) {
        Book book = requireAccessible(principal, publicId);
        int pageSize = 50;
        if (limit != null && limit > 0) {
            pageSize = Math.min(limit, 200);
        }
        List<BookSignalResponse> items =
                signalRepository
                        .findByBookIdOrderByBarTimeDesc(book.getId(), PageRequest.of(0, pageSize))
                        .stream()
                        .map(BookSignalResponse::from)
                        .toList();
        return new BookSignalListResponse(items);
    }

    @Transactional
    public BookDetailResponse update(
            AuthUserPrincipal principal, String publicId, UpdateBookRequest request) {
        Book book = requireAccessible(principal, publicId);
        if (request.name() != null) {
            book.setName(requireName(request.name()));
        }
        if (request.fusionPolicy() != null) {
            book.setFusionPolicy(parseFusionPolicy(request.fusionPolicy()));
        }
        applyExecutionPatch(principal, book, request);
        book.setUpdatedAt(Instant.now());
        return toDetail(book, loadResolvedMembers(book.getId()));
    }

    @Transactional
    public BookDetailResponse replaceMembers(
            AuthUserPrincipal principal, String publicId, ReplaceMembersRequest request) {
        Book book = requireAccessible(principal, publicId);
        List<ResolvedMember> members =
                resolveMembers(principal.getUserId(), book.getAssetClass(), request.members());
        bookMemberRepository.deleteByBookId(book.getId());
        bookMemberRepository.flush();
        persistMembers(book.getId(), members);
        book.setUpdatedAt(Instant.now());
        return toDetail(book, members);
    }

    /** 删除组合：先解绑引用它的订单（orders.book_id 无外键，行保留不留悬空 id），融合信号随外键级联消失。 */
    @Transactional
    public void delete(AuthUserPrincipal principal, String publicId) {
        Book book = requireAccessible(principal, publicId);
        orderRepository.clearBook(book.getId());
        bookRepository.delete(book);
    }

    /**
     * 单独移除一个组合成员（需求 Q2 / R6 / D2）：属主判定与 delete/replaceMembers 同口径
     * （未知组合 404、他人组合 403、非法 UUID 400）；成员不在组合里 → 404。
     * 与 replaceMembers 一致允许移除最后一个成员（组合可空）。
     */
    @Transactional
    public void removeMember(
            AuthUserPrincipal principal, String bookPublicId, String strategyPublicIdRaw) {
        Book book = requireAccessible(principal, bookPublicId);
        UUID strategyPublicId = parseUuid(strategyPublicIdRaw);
        Strategy strategy =
                strategyRepository
                        .findByPublicId(strategyPublicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Member not found")
                                                .withMessageZh("成员不存在"));
        int removed =
                bookMemberRepository.deleteByBookIdAndStrategyId(book.getId(), strategy.getId());
        if (removed == 0) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Member not found")
                    .withMessageZh("成员不存在");
        }
        book.setUpdatedAt(Instant.now());
    }

    private Book requireAccessible(AuthUserPrincipal principal, String publicIdRaw) {
        UUID publicId = parseUuid(publicIdRaw);
        Book book =
                bookRepository
                        .findByPublicId(publicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Book not found")
                                                .withMessageZh("组合不存在"));
        if (!book.getUserId().equals(principal.getUserId())) {
            throw new ApiException(ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Book access denied")
                    .withMessageZh("无权访问该组合");
        }
        return book;
    }

    private List<ResolvedMember> resolveMembers(
            Long userId, String bookAssetClass, List<BookMemberRequest> requests) {
        if (requests == null || requests.isEmpty()) {
            return List.of();
        }
        Set<UUID> seen = new HashSet<>();
        List<ResolvedMember> resolved = new ArrayList<>();
        for (int i = 0; i < requests.size(); i++) {
            BookMemberRequest item = requests.get(i);
            UUID strategyPublicId = parseUuid(item.strategyPublicId());
            if (!seen.add(strategyPublicId)) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "duplicate strategyPublicId in members")
                        .withMessageZh("members 中存在重复的 strategyPublicId");
            }
            Strategy strategy =
                    strategyRepository
                            .findByPublicId(strategyPublicId)
                            .orElseThrow(
                                    () ->
                                            new ApiException(
                                                    ErrorCode.VALIDATION_ERROR,
                                                    HttpStatus.BAD_REQUEST,
                                                    "Strategy not found")
                                                    .withMessageZh("策略不存在"));
            if (!strategy.getUserId().equals(userId)) {
                throw new ApiException(
                        ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Strategy access denied")
                        .withMessageZh("无权访问该策略");
            }
            if (!bookAssetClass.equals(strategy.getAssetClass())) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "member assetClass must match book")
                        .withMessageZh("成员的 assetClass 必须与组合一致");
            }
            int sortOrder = item.sortOrder() != null ? item.sortOrder() : i;
            resolved.add(new ResolvedMember(strategy, sortOrder, parseWeight(item.weight())));
        }
        resolved.sort(
                (a, b) -> {
                    int cmp = Integer.compare(a.sortOrder(), b.sortOrder());
                    if (cmp != 0) {
                        return cmp;
                    }
                    return a.strategy().getPublicId().compareTo(b.strategy().getPublicId());
                });
        return List.copyOf(resolved);
    }

    private void persistMembers(Long bookId, List<ResolvedMember> members) {
        for (ResolvedMember member : members) {
            bookMemberRepository.save(
                    new BookMember(bookId, member.strategy().getId(), member.sortOrder(), member.weight()));
        }
    }

    private List<ResolvedMember> loadResolvedMembers(Long bookId) {
        List<BookMember> members = bookMemberRepository.findByBookIdOrderBySortOrderAscIdAsc(bookId);
        Map<Long, Strategy> strategies =
                loadStrategies(members.stream().map(BookMember::getStrategyId).collect(Collectors.toSet()));
        return toResolved(members, strategies);
    }

    private static List<ResolvedMember> toResolved(
            List<BookMember> members, Map<Long, Strategy> strategies) {
        List<ResolvedMember> resolved = new ArrayList<>();
        for (BookMember member : members) {
            Strategy strategy = strategies.get(member.getStrategyId());
            if (strategy != null) {
                resolved.add(new ResolvedMember(strategy, member.getSortOrder(), member.getWeight()));
            }
        }
        return resolved;
    }

    private Map<Long, Strategy> loadStrategies(Set<Long> strategyIds) {
        if (strategyIds.isEmpty()) {
            return Map.of();
        }
        return strategyRepository.findAllById(strategyIds).stream()
                .collect(Collectors.toMap(Strategy::getId, Function.identity()));
    }

    private BookDetailResponse toDetail(Book book, List<ResolvedMember> members) {
        List<BookMemberResponse> memberResponses =
                members.stream()
                        .map(
                                member ->
                                        new BookMemberResponse(
                                                member.strategy().getPublicId(),
                                                member.strategy().getName(),
                                                member.sortOrder(),
                                                MoneyFormats.toPlain(member.weight())))
                        .toList();
        UUID accountPublicId =
                book.getAccountId() == null
                        ? null
                        : accountRepository
                                .findById(book.getAccountId())
                                .map(Account::getPublicId)
                                .orElse(null);
        UUID connectionPublicId =
                book.getConnectionId() == null
                        ? null
                        : connectionRepository
                                .findById(book.getConnectionId())
                                .map(Connection::getPublicId)
                                .orElse(null);
        String executionMode = book.getExecutionMode() == null ? MODE_PAPER : book.getExecutionMode();
        return new BookDetailResponse(
                book.getPublicId(),
                book.getName(),
                book.getAssetClass(),
                book.getFusionPolicy(),
                memberResponses,
                book.isExecutionEnabled(),
                accountPublicId,
                executionMode,
                connectionPublicId,
                book.getCreatedAt(),
                book.getUpdatedAt());
    }

    private void applyExecutionPatch(
            AuthUserPrincipal principal, Book book, UpdateBookRequest request) {
        if (request.accountPublicId() != null) {
            if (request.accountPublicId().isBlank()) {
                book.setAccountId(null);
            } else {
                book.setAccountId(requireOwnedAccount(principal, book, request.accountPublicId()).getId());
            }
        }
        if (request.executionMode() != null) {
            book.setExecutionMode(parseExecutionMode(request.executionMode()));
        }
        if (request.connectionPublicId() != null) {
            if (request.connectionPublicId().isBlank()) {
                book.setConnectionId(null);
            } else {
                book.setConnectionId(
                        requireLiveConnection(principal, book, request.connectionPublicId()).getId());
            }
        }
        if (request.executionEnabled() != null) {
            book.setExecutionEnabled(request.executionEnabled());
        }
        if (MODE_PAPER.equals(book.getExecutionMode()) || !book.isExecutionEnabled()) {
            if (MODE_PAPER.equals(book.getExecutionMode())) {
                book.setConnectionId(null);
            }
        }
        validateExecutionState(principal, book);
    }

    private void validateExecutionState(AuthUserPrincipal principal, Book book) {
        if (!book.isExecutionEnabled()) {
            return;
        }
        if (book.getAccountId() == null) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "accountPublicId is required when execution is enabled")
                    .withMessageZh("启用自动执行时必须提供 accountPublicId");
        }
        Account account =
                accountRepository
                        .findById(book.getAccountId())
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.VALIDATION_ERROR,
                                                HttpStatus.BAD_REQUEST,
                                                "Account not found or access denied")
                                                .withMessageZh("账户不存在或无权访问"));
        if (!account.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "Account not found or access denied")
                    .withMessageZh("账户不存在或无权访问");
        }
        if (!book.getAssetClass().equals(account.getAssetClass())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "Account assetClass must match book")
                    .withMessageZh("账户的 assetClass 必须与组合一致");
        }
        if (MODE_LIVE.equals(book.getExecutionMode())) {
            if (book.getConnectionId() == null) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "connectionPublicId is required for LIVE mode")
                        .withMessageZh("LIVE 下单环境必须提供 connectionPublicId");
            }
            Connection connection =
                    connectionRepository
                            .findById(book.getConnectionId())
                            .orElseThrow(
                                    () ->
                                            new ApiException(
                                                    ErrorCode.VALIDATION_ERROR,
                                                    HttpStatus.BAD_REQUEST,
                                                    "Exchange connection not found")
                                                    .withMessageZh("交易所连接不存在"));
            assertLiveConnection(principal, account, connection);
        }
    }

    private Account requireOwnedAccount(
            AuthUserPrincipal principal, Book book, String accountPublicIdRaw) {
        UUID accountPublicId = parseUuid(accountPublicIdRaw);
        Account account =
                accountRepository
                        .findByPublicIdAndUserId(accountPublicId, principal.getUserId())
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.VALIDATION_ERROR,
                                                HttpStatus.BAD_REQUEST,
                                                "Account not found or access denied")
                                                .withMessageZh("账户不存在或无权访问"));
        if (!book.getAssetClass().equals(account.getAssetClass())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "Account assetClass must match book")
                    .withMessageZh("账户的 assetClass 必须与组合一致");
        }
        return account;
    }

    private Connection requireLiveConnection(
            AuthUserPrincipal principal, Book book, String connectionPublicIdRaw) {
        Account account = null;
        if (book.getAccountId() != null) {
            account = accountRepository.findById(book.getAccountId()).orElse(null);
        }
        if (account == null) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "accountPublicId is required for LIVE mode")
                    .withMessageZh("LIVE 下单环境必须提供 accountPublicId");
        }
        UUID connectionPublicId = parseUuid(connectionPublicIdRaw);
        Connection connection =
                connectionRepository
                        .findByPublicId(connectionPublicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.VALIDATION_ERROR,
                                                HttpStatus.BAD_REQUEST,
                                                "Exchange connection not found")
                                                .withMessageZh("交易所连接不存在"));
        assertLiveConnection(principal, account, connection);
        return connection;
    }

    private void assertLiveConnection(
            AuthUserPrincipal principal, Account account, Connection connection) {
        if (!AssetClass.CRYPTO.name().equals(account.getAssetClass())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE orders require a CRYPTO account")
                    .withMessageZh("LIVE 下单需要 CRYPTO 账户");
        }
        if (!connection.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN,
                    HttpStatus.FORBIDDEN,
                    "Exchange connection access denied")
                    .withMessageZh("无权访问该交易所连接");
        }
        if (!CONNECTION_ACTIVE.equalsIgnoreCase(connection.getStatus())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "Exchange connection must be ACTIVE")
                    .withMessageZh("交易所连接必须为 ACTIVE");
        }
        if (!isLiveCryptoVenue(connection.getVenue())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE currently supports BINANCE or OKX")
                    .withMessageZh("LIVE 目前仅支持 BINANCE 或 OKX");
        }
        String network =
                connection.getNetwork() == null ? "" : connection.getNetwork().toUpperCase(Locale.ROOT);
        if (NETWORK_MAINNET.equals(network) && !allowMainnet) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "MAINNET is not allowed")
                    .withMessageZh("不允许使用 MAINNET");
        }
        if (!NETWORK_TESTNET.equals(network)
                && !(NETWORK_MAINNET.equals(network) && allowMainnet)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "LIVE connection network must be TESTNET")
                    .withMessageZh("LIVE 连接的网络必须为 TESTNET");
        }
    }

    private static boolean isLiveCryptoVenue(String venue) {
        if (venue == null || venue.isBlank()) {
            return false;
        }
        String upper = venue.toUpperCase(Locale.ROOT);
        return VENUE_BINANCE.equals(upper) || upper.startsWith("OKX");
    }

    private static String parseExecutionMode(String raw) {
        if (raw == null || raw.isBlank()) {
            return MODE_PAPER;
        }
        String mode = raw.trim().toUpperCase(Locale.ROOT);
        if (!MODE_PAPER.equals(mode) && !MODE_LIVE.equals(mode)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "executionMode must be PAPER or LIVE")
                    .withMessageZh("executionMode 必须是 PAPER 或 LIVE");
        }
        return mode;
    }

    private static String requireName(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "name is required")
                    .withMessageZh("必须提供 name");
        }
        String name = raw.trim();
        if (name.length() > 128) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "name must be <= 128 characters")
                    .withMessageZh("name 长度不能超过 128 个字符");
        }
        return name;
    }

    private static String parseAssetClass(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "assetClass is required")
                    .withMessageZh("必须提供 assetClass");
        }
        try {
            return AssetClass.valueOf(raw.trim().toUpperCase(Locale.ROOT)).name();
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "assetClass must be CN_STOCK or CRYPTO")
                    .withMessageZh("assetClass 必须是 CN_STOCK 或 CRYPTO");
        }
    }

    private static String parseFusionPolicy(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "fusionPolicy is required")
                    .withMessageZh("必须提供 fusionPolicy");
        }
        String policy = raw.trim().toUpperCase(Locale.ROOT);
        if (!FUSION_POLICIES.contains(policy)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "fusionPolicy must be WEIGHT|PRIORITY|VOTE|SAME_DIRECTION_SUM|CONFLICT_DROP")
                    .withMessageZh("fusionPolicy 必须是 WEIGHT|PRIORITY|VOTE|SAME_DIRECTION_SUM|CONFLICT_DROP");
        }
        return policy;
    }

    private static BigDecimal parseWeight(String raw) {
        if (raw == null || raw.isBlank()) {
            return BigDecimal.ONE;
        }
        try {
            BigDecimal weight = new BigDecimal(raw.trim());
            if (weight.signum() <= 0) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "weight must be > 0")
                        .withMessageZh("weight 必须 > 0");
            }
            return weight;
        } catch (NumberFormatException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "weight must be a number")
                    .withMessageZh("weight 必须是数字");
        }
    }

    private static UUID parseUuid(String raw) {
        try {
            return UUID.fromString(raw.trim());
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "publicId must be a UUID")
                    .withMessageZh("publicId 必须是 UUID");
        }
    }

    private record ResolvedMember(Strategy strategy, int sortOrder, BigDecimal weight) {}
}
