package com.tradepulse.book.repo;

import java.util.Collection;
import java.util.List;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.book.domain.BookMember;

public interface BookMemberRepository extends JpaRepository<BookMember, Long> {

    List<BookMember> findByBookIdOrderBySortOrderAscIdAsc(Long bookId);

    List<BookMember> findByBookIdInOrderBySortOrderAscIdAsc(Collection<Long> bookIds);

    void deleteByBookId(Long bookId);
    void deleteByStrategyId(Long strategyId);
}
