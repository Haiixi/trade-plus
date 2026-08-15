package com.tradepulse.book.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.book.domain.Book;

public interface BookRepository extends JpaRepository<Book, Long> {

    Optional<Book> findByPublicId(UUID publicId);

    List<Book> findByUserIdOrderByUpdatedAtDesc(Long userId);
}
