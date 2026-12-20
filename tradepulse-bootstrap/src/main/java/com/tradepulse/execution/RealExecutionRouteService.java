package com.tradepulse.execution;

import java.util.Locale;

import org.springframework.stereotype.Service;

import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.trade.domain.TradeTask;

import lombok.RequiredArgsConstructor;

/**
 * 真实执行路由（R20，规格 §4.3 第 3 组）：返回可用 Deepcoin 连接或稳定原因码。
 * 校验顺序：缺失 → 属主 → 账户 → 交易所 → 网络 → 状态；只读，不修改连接。
 */
@Service
@RequiredArgsConstructor
public class RealExecutionRouteService {

    public static final String CODE_MISSING = "ROUTE_CONNECTION_MISSING";
    public static final String CODE_NOT_OWNED = "ROUTE_CONNECTION_NOT_OWNED";
    public static final String CODE_ACCOUNT_MISMATCH = "ROUTE_CONNECTION_ACCOUNT_MISMATCH";
    public static final String CODE_VENUE = "ROUTE_CONNECTION_VENUE";
    public static final String CODE_NETWORK = "ROUTE_CONNECTION_NETWORK";
    public static final String CODE_NOT_ACTIVE = "ROUTE_CONNECTION_NOT_ACTIVE";

    private static final String VENUE_DEEPCOIN = "DEEPCOIN";
    private static final String NETWORK_MAINNET = "MAINNET";
    private static final String STATUS_ACTIVE = "ACTIVE";

    private final ConnectionRepository connectionRepository;

    /** 交易的执行连接（REAL 交易）：校验属主/同账户/DEEPCOIN/MAINNET/ACTIVE。 */
    public RouteOutcome routeOf(TradeTask task) {
        if (task == null) {
            return RouteOutcome.fail(CODE_MISSING, "缺少执行连接");
        }
        if (task.getExecutionConnectionId() == null) {
            return RouteOutcome.fail(CODE_MISSING, "真实执行必须绑定执行连接");
        }
        Connection connection = connectionRepository.findById(task.getExecutionConnectionId()).orElse(null);
        if (connection == null) {
            return RouteOutcome.fail(CODE_MISSING, "执行连接不存在");
        }
        return validate(connection, task.getUserId(), task.getAccountId());
    }

    /** 按连接 id 校验（新建交易前资格预估 / 账户级预估使用）。 */
    public RouteOutcome routeOfConnectionId(Long connectionId, Long ownerUserId, Long accountId) {
        if (connectionId == null) {
            return RouteOutcome.fail(CODE_MISSING, "未选择执行连接");
        }
        Connection connection = connectionRepository.findById(connectionId).orElse(null);
        if (connection == null) {
            return RouteOutcome.fail(CODE_MISSING, "执行连接不存在");
        }
        return validate(connection, ownerUserId, accountId);
    }

    /** 对已取出的连接做同一组结构校验。 */
    public RouteOutcome validate(Connection connection, Long ownerUserId, Long accountId) {
        if (connection == null) {
            return RouteOutcome.fail(CODE_MISSING, "执行连接不存在");
        }
        if (ownerUserId == null || !ownerUserId.equals(connection.getUserId())) {
            return RouteOutcome.fail(CODE_NOT_OWNED, "执行连接不属于当前交易属主");
        }
        if (connection.getAccountId() == null || accountId == null
                || !accountId.equals(connection.getAccountId())) {
            return RouteOutcome.fail(CODE_ACCOUNT_MISMATCH, "执行连接绑定的账户与交易账户不一致");
        }
        if (!VENUE_DEEPCOIN.equalsIgnoreCase(trim(connection.getVenue()))) {
            return RouteOutcome.fail(CODE_VENUE, "执行连接的交易所必须是 DEEPCOIN");
        }
        if (!NETWORK_MAINNET.equalsIgnoreCase(trim(connection.getNetwork()))) {
            return RouteOutcome.fail(CODE_NETWORK, "执行连接的网络必须是 MAINNET");
        }
        if (!STATUS_ACTIVE.equalsIgnoreCase(trim(connection.getStatus()))) {
            return RouteOutcome.fail(CODE_NOT_ACTIVE, "执行连接尚未通过校验（状态须为 ACTIVE）");
        }
        return RouteOutcome.ok(connection);
    }

    private static String trim(String raw) {
        return raw == null ? "" : raw.trim().toUpperCase(Locale.ROOT);
    }
}
