package com.tradepulse.book.domain;

import java.math.BigDecimal;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import jakarta.persistence.UniqueConstraint;
import lombok.AccessLevel;
import lombok.Getter;
import lombok.NoArgsConstructor;
import lombok.Setter;

@Entity
@Table(
        name = "strategy_book_members",
        uniqueConstraints = @UniqueConstraint(columnNames = {"book_id", "strategy_id"}))
@Getter
@Setter
@NoArgsConstructor(access = AccessLevel.PROTECTED)
public class BookMember {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "book_id", nullable = false)
    private Long bookId;

    @Column(name = "strategy_id", nullable = false)
    private Long strategyId;

    @Column(name = "sort_order", nullable = false)
    private int sortOrder;

    @Column(nullable = false, precision = 18, scale = 8)
    private BigDecimal weight;

    public BookMember(Long bookId, Long strategyId, int sortOrder, BigDecimal weight) {
        this.bookId = bookId;
        this.strategyId = strategyId;
        this.sortOrder = sortOrder;
        this.weight = weight;
    }
}
