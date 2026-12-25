package com.tradepulse.book.repo;

import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.book.domain.Book;

public interface BookRepository extends JpaRepository<Book, Long> {

    Optional<Book> findByPublicId(UUID publicId);

    List<Book> findByUserIdOrderByUpdatedAtDesc(Long userId);

    /** 绑定指定交易所连接的组合（连接删除时先停用执行，避免库级 SET NULL 违反 CHECK）。 */
    List<Book> findByConnectionId(Long connectionId);

    /** 绑定指定模拟账户的组合（账户删除时先停用执行，避免库级 SET NULL 违反 CHECK）。 */
    List<Book> findByAccountId(Long accountId);
}
