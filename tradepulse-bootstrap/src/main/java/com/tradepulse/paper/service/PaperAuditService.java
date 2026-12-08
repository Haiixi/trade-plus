package com.tradepulse.paper.service;

import java.util.List;
import java.util.UUID;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.PaperAudit;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.dto.response.PaperAuditListResponse;
import com.tradepulse.paper.dto.response.PaperAuditResponse;
import com.tradepulse.paper.repo.PaperAuditRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 模拟盘清理审计（需求 §16.6）：测试账户标记与强制删除的写入与查询。
 *
 * <p>审计用独立表（paper_audits，V45）：execution_audits 随账户级联删除、无法回溯；
 * 本表以 account_public_id 快照引用账户，账户删除后行保留。系统没有管理员角色，
 * 因此查询只限当前用户自己的审计。
 */
@Service
@RequiredArgsConstructor
public class PaperAuditService {

    private static final int MAX_SIZE = 100;
    private static final int DETAIL_MAX_LENGTH = 1000;

    private final PaperAuditRepository auditRepository;

    /** 写一条审计：账户名快照取自当前账户，detail 超长截断到列宽。 */
    @Transactional
    public void record(Account account, String action, String detail) {
        auditRepository.save(PaperAudit.of(
                account.getUserId(),
                account.getPublicId(),
                account.getName() == null ? "" : account.getName(),
                action,
                truncate(detail)));
    }

    /** 强制删除持仓的审计明细：标的、数量、均价、删除前现金。 */
    @Transactional
    public void recordPositionForceDelete(Account account, Position position) {
        record(
                account,
                PaperAudit.ACTION_POSITION_FORCE_DELETE,
                "强制删除持仓：标的 " + position.getInstrumentId()
                        + "，数量 " + decimal(position.getQuantity())
                        + "，均价 " + decimal(position.getAvgPrice())
                        + "，删除前现金 " + decimal(account.getCash()));
    }

    /** 连同持仓删除账户的账户级审计明细：账户名、现金、持仓条数、订单条数。 */
    @Transactional
    public void recordAccountForceDelete(Account account, int positionCount, long orderCount) {
        record(
                account,
                PaperAudit.ACTION_ACCOUNT_FORCE_DELETE,
                "连同持仓删除账户：账户名 " + (account.getName() == null ? "" : account.getName())
                        + "，现金 " + decimal(account.getCash())
                        + "，持仓 " + positionCount + " 条"
                        + "，订单 " + orderCount + " 条");
    }

    /** 审计分页查询：只返回当前用户的，按时间倒序（id 为稳定次序），size 上限 100。 */
    @Transactional(readOnly = true)
    public PaperAuditListResponse list(
            AuthUserPrincipal principal, String accountPublicId, int page, int size) {
        UUID filter = null;
        if (accountPublicId != null && !accountPublicId.isBlank()) {
            filter = parseUuid(accountPublicId.trim());
        }
        int safePage = Math.max(page, 0);
        int safeSize = Math.min(Math.max(size, 1), MAX_SIZE);
        PageRequest pageRequest = PageRequest.of(
                safePage, safeSize, Sort.by(Sort.Direction.DESC, "createdAt", "id"));
        Page<PaperAudit> result = filter == null
                ? auditRepository.findByUserId(principal.getUserId(), pageRequest)
                : auditRepository.findByUserIdAndAccountPublicId(principal.getUserId(), filter, pageRequest);
        List<PaperAuditResponse> items = result.getContent().stream()
                .map(a -> new PaperAuditResponse(
                        a.getId(),
                        a.getAccountPublicId(),
                        a.getAccountName(),
                        a.getAction(),
                        a.getDetail(),
                        a.getCreatedAt()))
                .toList();
        return new PaperAuditListResponse(items, safePage, safeSize, result.getTotalElements());
    }

    private static String truncate(String detail) {
        if (detail == null) {
            return null;
        }
        return detail.length() <= DETAIL_MAX_LENGTH ? detail : detail.substring(0, DETAIL_MAX_LENGTH);
    }

    private static String decimal(java.math.BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }

    private static UUID parseUuid(String raw) {
        try {
            return UUID.fromString(raw);
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "accountPublicId must be a UUID")
                    .withMessageZh("accountPublicId 必须是 UUID");
        }
    }
}
