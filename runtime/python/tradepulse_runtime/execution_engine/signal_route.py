"""Signal execution route selection (需求 §15.3 / D7).

信号下单链路二选一：
- ``plan``（默认）：信号 → 仓位计算 → 计划 → 自动执行，在 Java 后端实现
  （按信号游标轮询，复用仓位计算器与 autoExecute）；Python 执行引擎不再
  按固定数量为信号直接建单，只负责订单撮合与直接下单。
- ``legacy``：旧的「按订阅 / 策略 execution_json 固定数量为信号直接建单」
  行为，仅用于回滚 / 兼容；与后端计划链路同时启用会对同一信号重复下单。
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

ROUTE_ENV_VAR = "TRADEPULSE_SIGNAL_EXECUTION_ROUTE"
ROUTE_PLAN = "plan"
ROUTE_LEGACY = "legacy"
_VALID_ROUTES = (ROUTE_PLAN, ROUTE_LEGACY)

# 已告警过的非法取值：同一进程对同一个非法值只告警一次。
_WARNED_INVALID: set[str] = set()


def signal_execution_route() -> str:
    """返回当前信号执行路由：``ROUTE_PLAN``（默认）或 ``ROUTE_LEGACY``。

    每次调用都读取环境变量（便于测试用 monkeypatch 切换；开销可忽略）。
    取值去首尾空格并转小写；未设置 / 空为默认 ``plan``；非法取值按
    ``plan`` 处理，并对同一个非法值只告警一次。
    """
    raw = os.environ.get(ROUTE_ENV_VAR)
    value = (raw or "").strip().lower()
    if not value:
        return ROUTE_PLAN
    if value in _VALID_ROUTES:
        return value
    if value not in _WARNED_INVALID:
        _WARNED_INVALID.add(value)
        logger.warning(
            "invalid %s=%r; treating as %r (valid values: %s)",
            ROUTE_ENV_VAR,
            raw,
            ROUTE_PLAN,
            "/".join(_VALID_ROUTES),
        )
    return ROUTE_PLAN
