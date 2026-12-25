package com.tradepulse.account.repo;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.account.domain.AccountCashLedger;

public interface AccountCashLedgerRepository extends JpaRepository<AccountCashLedger, Long> {

    /** 账户流水分页（时间倒序由 Pageable 传入）。 */
    Page<AccountCashLedger> findByAccountId(Long accountId, Pageable pageable);
}
