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
import com.tradepulse.book.repo.BookMemberRepository;
import com.tradepulse.book.repo.BookRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.support.MoneyFormats;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class StrategyBookService {

    private static final Set<String> FUSION_POLICIES =
            Set.of("WEIGHT", "PRIORITY", "VOTE", "SAME_DIRECTION_SUM", "CONFLICT_DROP");

    private final BookRepository bookRepository;
    private final BookMemberRepository bookMemberRepository;
    private final StrategyRepository strategyRepository;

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

    @Transactional
    public void delete(AuthUserPrincipal principal, String publicId) {
        Book book = requireAccessible(principal, publicId);
        bookRepository.delete(book);
    }

    private Book requireAccessible(AuthUserPrincipal principal, String publicIdRaw) {
        UUID publicId = parseUuid(publicIdRaw);
        Book book =
                bookRepository
                        .findByPublicId(publicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Book not found"));
        if (!book.getUserId().equals(principal.getUserId())) {
            throw new ApiException(ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Book access denied");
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
                        "duplicate strategyPublicId in members");
            }
            Strategy strategy =
                    strategyRepository
                            .findByPublicId(strategyPublicId)
                            .orElseThrow(
                                    () ->
                                            new ApiException(
                                                    ErrorCode.VALIDATION_ERROR,
                                                    HttpStatus.BAD_REQUEST,
                                                    "Strategy not found"));
            if (!strategy.getUserId().equals(userId)) {
                throw new ApiException(
                        ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Strategy access denied");
            }
            if (!bookAssetClass.equals(strategy.getAssetClass())) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "member assetClass must match book");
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

    private static BookDetailResponse toDetail(Book book, List<ResolvedMember> members) {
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
        return new BookDetailResponse(
                book.getPublicId(),
                book.getName(),
                book.getAssetClass(),
                book.getFusionPolicy(),
                memberResponses,
                book.getCreatedAt(),
                book.getUpdatedAt());
    }

    private static String requireName(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "name is required");
        }
        String name = raw.trim();
        if (name.length() > 128) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "name must be <= 128 characters");
        }
        return name;
    }

    private static String parseAssetClass(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "assetClass is required");
        }
        try {
            return AssetClass.valueOf(raw.trim().toUpperCase(Locale.ROOT)).name();
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "assetClass must be CN_STOCK or CRYPTO");
        }
    }

    private static String parseFusionPolicy(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "fusionPolicy is required");
        }
        String policy = raw.trim().toUpperCase(Locale.ROOT);
        if (!FUSION_POLICIES.contains(policy)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "fusionPolicy must be WEIGHT|PRIORITY|VOTE|SAME_DIRECTION_SUM|CONFLICT_DROP");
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
                        ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "weight must be > 0");
            }
            return weight;
        } catch (NumberFormatException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "weight must be a number");
        }
    }

    private static UUID parseUuid(String raw) {
        try {
            return UUID.fromString(raw.trim());
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "publicId must be a UUID");
        }
    }

    private record ResolvedMember(Strategy strategy, int sortOrder, BigDecimal weight) {}
}
