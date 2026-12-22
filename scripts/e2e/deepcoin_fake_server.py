#!/usr/bin/env python3
"""本地假 Deepcoin HTTP 服务（仅绑定回环，不访问外网）。

用于第 20 轮离线协议验证：
- 私有路径（``/deepcoin/account/*``、``/deepcoin/trade/*``）逐请求校验方法、
  路径、四个 ``DC-ACCESS-*`` 头、测试 Key / Passphrase，并用测试 Secret 重算
  HMAC-SHA256（常量时间比较）；不匹配按官方错误码返回（50103/50104/50105/
  50106/50107/50111/50112/50113 等）。
- ``/deepcoin/market/instruments`` 为公开接口，不验签。
- 下单/撤单可按脚本返回 accept/reject/timeout/disconnect/http500/部分成交/
  全成；维护内部订单簿与成交列表；支持 ``fill_order``、``cancel_order``、
  ``set_positions``、``set_leverage`` 控制方法。
- 第 28 轮新增触发单（trigger order）模拟：创建/挂单/历史/撤单四条路由与
  ``tick(last)`` 触发语义（LONG/SHORT × 止损/止盈），触发生成同 ordId 的普通
  市价单与成交并可经 ``/deepcoin/trade/fills`` 查询；支持 ``clOrdId`` 回显开关
  （``set_trigger_echo_client_order_id(False)``）与脚本化故障注入。
- ``requests_seen`` 只记录方法 + 路径 + 去敏后的 body，绝不记录请求头。

可导入::

    from deepcoin_fake_server import FakeDeepcoinServer
    server = FakeDeepcoinServer().start()
    print(server.base_url)
    server.shutdown()

或命令行::

    python scripts/e2e/deepcoin_fake_server.py --port 0
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import ipaddress
import json
import re
import socket
import threading
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

# 测试专用假凭据（仓库中不存在真实凭据）。
TEST_API_KEY = "r20-test-key"
TEST_API_SECRET = "r20-test-secret-key"
TEST_PASSPHRASE = "r20-test-passphrase"

_ISO_MS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
_CLIENT_ORDER_ID_RE = re.compile(r"^[A-Za-z0-9]{1,20}$")
_SENSITIVE_KEYS = {"apikey", "api_key", "secret", "api_secret", "passphrase", "signature", "authorization"}


def _decimal_str(value: Any) -> str:
    dec = Decimal(str(value))
    if not dec.is_finite():
        return "0"
    text = format(dec, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        return "0"
    return text


def _now_ms() -> int:
    return int(time.time() * 1000)


def _ord_sort_key(value: Any) -> tuple[int, Any]:
    text = str(value or "")
    if text.isdigit():
        return (0, int(text))
    return (1, text)


def _iso_now() -> str:
    moment = datetime.now(timezone.utc)
    millis = moment.microsecond // 1000
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + f".{millis:03d}Z"


def _sign(secret: str, timestamp: str, method: str, request_path: str, raw_body: str) -> str:
    prehash = f"{timestamp}{method.upper()}{request_path}{raw_body or ''}"
    digest = hmac.new(
        secret.encode("utf-8"), prehash.encode("utf-8"), hashlib.sha256
    ).digest()
    return base64.b64encode(digest).decode("ascii")


def _sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if str(key).lower() in _SENSITIVE_KEYS:
                out[key] = "***"
            else:
                out[key] = _sanitize(item)
        return out
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    return value


def _host_is_loopback(host: str) -> bool:
    text = str(host or "").strip().lower()
    if text in ("localhost",):
        return True
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


def _default_instruments() -> list[dict[str, Any]]:
    return [
        {
            "instType": "SWAP",
            "instId": "BTC-USDT-SWAP",
            "uly": "BTC-USDT",
            "baseCcy": "BTC",
            "quoteCcy": "USDT",
            "ctVal": "0.001",
            "ctValCcy": "BTC",
            "listTime": "1600000000000",
            "lever": "125",
            "tickSz": "0.1",
            "lotSz": "1",
            "minSz": "1",
            "ctType": "linear",
            "alias": "BTC-USDT-SWAP",
            "state": "live",
            "maxLmtSz": "200000",
            "maxMktSz": "200000",
        },
        {
            "instType": "SWAP",
            "instId": "ETH-USDT-SWAP",
            "uly": "ETH-USDT",
            "baseCcy": "ETH",
            "quoteCcy": "USDT",
            "ctVal": "0.1",
            "ctValCcy": "ETH",
            "listTime": "1600000000000",
            "lever": "125",
            "tickSz": "0.01",
            "lotSz": "1",
            "minSz": "1",
            "ctType": "linear",
            "alias": "ETH-USDT-SWAP",
            "state": "live",
            "maxLmtSz": "100000",
            "maxMktSz": "100000",
        },
    ]


def _trigger_hit_rule(
    side: str, pos_side: str, trigger_price: Any, last: Any, leg_type: str | None
) -> bool:
    """与适配器 trigger_hit 同规则的触发判断（优先复用适配器实现）。"""
    try:
        from tradepulse_runtime.execution_engine.deepcoin import trigger_hit

        return bool(
            trigger_hit(side, pos_side, trigger_price, last, leg_type=leg_type)
        )
    except Exception:  # noqa: BLE001 - standalone fallback
        trigger = Decimal(str(trigger_price))
        price = Decimal(str(last))
        kind = str(leg_type or "").upper()
        long_pos = str(pos_side).lower() == "long"
        if kind in ("STOP_LOSS", "SL"):
            return price <= trigger if long_pos else price >= trigger
        if kind in ("TAKE_PROFIT", "TP"):
            return price >= trigger if long_pos else price <= trigger
        return price <= trigger if str(side).lower() == "sell" else price >= trigger


class FakeDeepcoinServer:
    """线程化本地假 Deepcoin；所有状态访问由内部锁保护。"""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        *,
        api_key: str = TEST_API_KEY,
        api_secret: str = TEST_API_SECRET,
        passphrase: str = TEST_PASSPHRASE,
        control_api: bool = False,
    ):
        if control_api and not _host_is_loopback(host):
            raise ValueError("control API requires a loopback host")
        self.control_api = bool(control_api)
        self.host = host
        self.api_key = api_key
        self.api_secret = api_secret
        self.passphrase = passphrase
        self.uid: dict[str, Any] = {"uid": "r20-test-uid"}
        self.balances: list[dict[str, Any]] = [
            {
                "ccy": "USDT",
                "bal": "100000",
                "frozenBal": "0",
                "availBal": "100000",
                "unrealizedProfit": "0",
                "equity": "100000",
            }
        ]
        self.positions: list[dict[str, Any]] = []
        self.leverage: dict[str, dict[str, Any]] = {
            "BTC-USDT-SWAP": {
                "instId": "BTC-USDT-SWAP",
                "lever": "5",
                "mgnMode": "cross",
                "mrgPosition": "merge",
            },
            "ETH-USDT-SWAP": {
                "instId": "ETH-USDT-SWAP",
                "lever": "5",
                "mgnMode": "cross",
                "mrgPosition": "merge",
            },
        }
        self.instruments: list[dict[str, Any]] = _default_instruments()
        self.orders: dict[str, dict[str, Any]] = {}
        self.orders_by_cl: dict[str, str] = {}
        self.fills: list[dict[str, Any]] = []
        self.requests_seen: list[dict[str, Any]] = []
        # 触发单（R28-2）：挂单与历史共用一份记录，_status=open|triggered|cancelled。
        self.trigger_orders: dict[str, dict[str, Any]] = {}
        self.trigger_orders_by_cl: dict[str, str] = {}
        self.trigger_behavior = "accept"
        self.trigger_behaviors: dict[str, str] = {}
        self.trigger_behavior_queue: list[str] = []
        self.trigger_cancel_behavior = "accept"
        self.trigger_cancel_behaviors: dict[str, str] = {}
        self.trigger_cancel_behavior_queue: list[str] = []
        self.trigger_echo_client_order_id = True

        # 下单脚本：默认 accept；可按 clOrdId 覆盖或按队列顺序消费。
        self.order_behavior = "accept"
        self.order_behaviors: dict[str, str] = {}
        self.behavior_queue: list[str] = []
        # 撤单脚本
        self.cancel_behavior = "accept"
        self.cancel_behaviors: dict[str, str] = {}
        self.cancel_behavior_queue: list[str] = []
        self.timeout_hold_sec = 1.0
        self.fee_rate = Decimal("0.0003")
        self.default_price = {
            "BTC-USDT-SWAP": Decimal("100000"),
            "ETH-USDT-SWAP": Decimal("3000"),
        }

        self._next_ord_id = 1000
        self._next_trade_id = 1
        self._next_bill_id = 1
        self._lock = threading.RLock()
        self._httpd = ThreadingHTTPServer((host, port), _Handler)
        self._httpd.daemon_threads = True
        self._httpd.fake = self  # type: ignore[attr-defined]
        self._thread: threading.Thread | None = None

    # -- 生命周期 ---------------------------------------------------------

    @property
    def base_url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def start(self) -> "FakeDeepcoinServer":
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._httpd.serve_forever,
                name="fake-deepcoin",
                daemon=True,
            )
            self._thread.start()
        return self

    def serve_forever(self) -> None:
        self._httpd.serve_forever()

    def shutdown(self) -> None:
        try:
            self._httpd.shutdown()
        finally:
            try:
                self._httpd.server_close()
            finally:
                if self._thread is not None:
                    self._thread.join(timeout=5)
                    self._thread = None

    def __enter__(self) -> "FakeDeepcoinServer":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()

    # -- 测试辅助/控制方法 ------------------------------------------------

    def clear_requests(self) -> None:
        with self._lock:
            self.requests_seen.clear()

    def set_order_behavior(self, behavior: str, cl_ord_id: str | None = None) -> None:
        with self._lock:
            if cl_ord_id:
                self.order_behaviors[str(cl_ord_id)] = behavior
            else:
                self.order_behavior = behavior

    def set_cancel_behavior(self, behavior: str, cl_ord_id: str | None = None) -> None:
        with self._lock:
            if cl_ord_id:
                self.cancel_behaviors[str(cl_ord_id)] = behavior
            else:
                self.cancel_behavior = behavior

    def set_trigger_behavior(
        self,
        behavior: str,
        cl_ord_id: str | None = None,
        *,
        code: str | None = None,
        msg: str | None = None,
    ) -> None:
        """触发单创建脚本：accept/reject[:sCode[:msg]]/http500/disconnect/timeout。"""
        text = str(behavior)
        if text == "reject" and code is not None:
            text = f"reject:{code}" + (f":{msg}" if msg else "")
        with self._lock:
            if cl_ord_id:
                self.trigger_behaviors[str(cl_ord_id)] = text
            else:
                self.trigger_behavior = text

    def set_trigger_cancel_behavior(
        self,
        behavior: str,
        ord_id: str | None = None,
        *,
        code: str | None = None,
        msg: str | None = None,
    ) -> None:
        text = str(behavior)
        if text == "reject" and code is not None:
            text = f"reject:{code}" + (f":{msg}" if msg else "")
        with self._lock:
            if ord_id:
                self.trigger_cancel_behaviors[str(ord_id)] = text
            else:
                self.trigger_cancel_behavior = text

    def set_trigger_echo_client_order_id(self, enabled: bool) -> None:
        """控制挂单/历史响应是否回显 clOrdId（模拟未验证的响应形态）。"""
        with self._lock:
            self.trigger_echo_client_order_id = bool(enabled)

    def set_trigger_leg_type(self, ord_id: str, leg_type: str | None) -> None:
        """覆盖触发单的腿类型（STOP_LOSS/TAKE_PROFIT）；默认从 clOrdId 推断。"""
        with self._lock:
            trig = self.trigger_orders.get(str(ord_id))
            if trig is None:
                raise KeyError(f"trigger order not found: {ord_id}")
            trig["_leg_type"] = leg_type

    def trigger_pending(self, inst_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            rows = [self._public_trigger_pending(trig) for trig in self.trigger_orders.values() if trig["_status"] == "open"]
        if inst_id:
            rows = [row for row in rows if row["instId"] == inst_id]
        rows.sort(key=lambda item: _ord_sort_key(item["ordId"]))
        return rows

    def trigger_history(self, inst_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            rows = [self._public_trigger_history(trig) for trig in self.trigger_orders.values() if trig["_status"] != "open"]
        if inst_id:
            rows = [row for row in rows if row["instId"] == inst_id]
        rows.sort(key=lambda item: _ord_sort_key(item["ordId"]), reverse=True)
        return rows

    def cancel_trigger_order(self, ord_id: str) -> dict[str, Any] | None:
        """控制方法：模拟外部撤销一个仍在挂的触发单；返回历史行或 None。"""
        with self._lock:
            trig = self.trigger_orders.get(str(ord_id))
            if trig is None or trig["_status"] != "open":
                return None
            trig["_status"] = "cancelled"
            trig["triggerTime"] = 0
            trig["uTime"] = _now_ms()
            return self._public_trigger_history(trig)

    def tick(
        self,
        last: Any,
        inst_id: str | None = None,
        contracts: Any = None,
    ) -> list[dict[str, Any]]:
        """按最新价 ``last`` 检查所有挂着的触发单并触发生成成交。

        ``contracts`` 为空按触发单全部数量成交；传入正整数可模拟部分成交
        （生成同 ordId 的普通单，剩余数量可继续用 ``fill_order`` 成交）。
        """
        triggered: list[dict[str, Any]] = []
        with self._lock:
            for trig in list(self.trigger_orders.values()):
                if trig["_status"] != "open":
                    continue
                if inst_id and trig["instId"] != inst_id:
                    continue
                leg_type = self._trigger_leg_type(trig)
                if not _trigger_hit_rule(
                    trig["side"], trig["posSide"], trig["triggerPx"], last, leg_type
                ):
                    continue
                fill_contracts = (
                    Decimal(str(trig["sz"]))
                    if contracts is None
                    else Decimal(str(contracts))
                )
                if (
                    not fill_contracts.is_finite()
                    or fill_contracts <= 0
                    or fill_contracts != fill_contracts.to_integral_value()
                ):
                    raise ValueError("contracts must be a positive integer")
                if fill_contracts > Decimal(str(trig["sz"])):
                    raise ValueError("contracts exceeds trigger order size")
                triggered.append(
                    self._trigger_trigger_order_locked(trig, fill_contracts, last)
                )
        return triggered

    def set_positions(self, positions: list[dict[str, Any]]) -> None:
        with self._lock:
            self.positions = [dict(item) for item in positions]

    def set_leverage(
        self,
        inst_id: str,
        lever: Any,
        mgn_mode: str = "cross",
        mrg_position: str = "merge",
    ) -> None:
        with self._lock:
            self.leverage[str(inst_id)] = {
                "instId": str(inst_id),
                "lever": _decimal_str(lever),
                "mgnMode": str(mgn_mode),
                "mrgPosition": str(mrg_position),
            }

    def fill_order(
        self,
        cl_ord_id: str,
        contracts: Any,
        px: Any = None,
        fee: Any = None,
        fee_ccy: str = "USDT",
    ) -> dict[str, Any]:
        with self._lock:
            return self._fill_order_locked(str(cl_ord_id), contracts, px, fee, fee_ccy)

    def _fill_order_locked(
        self,
        cl_ord_id: str,
        contracts: Any,
        px: Any = None,
        fee: Any = None,
        fee_ccy: str = "USDT",
    ) -> dict[str, Any]:
        ord_id = self.orders_by_cl.get(cl_ord_id)
        if ord_id is None:
            # 兼容直接按 ordId 控制（ordId 不是 clOrdId 时也能定位）。
            if cl_ord_id in self.orders:
                ord_id = cl_ord_id
            else:
                raise KeyError(f"order not found: {cl_ord_id}")
        order = self.orders[ord_id]
        fill_contracts = Decimal(str(contracts))
        if not fill_contracts.is_finite() or fill_contracts <= 0:
            raise ValueError("contracts must be positive")
        if fill_contracts != fill_contracts.to_integral_value():
            raise ValueError("contracts must be an integer")
        if px is None:
            if order["ordType"] == "limit" and order.get("_px_dec") is not None:
                fill_px = order["_px_dec"]
            else:
                fill_px = self.default_price.get(
                    order["instId"], Decimal("100000")
                )
        else:
            fill_px = Decimal(str(px))
        if fill_px <= 0:
            raise ValueError("px must be positive")
        if fee is None:
            instrument = self._instrument(order["instId"])
            ct_val = Decimal(str(instrument["ctVal"])) if instrument else Decimal("1")
            notional = fill_contracts * ct_val * fill_px
            fill_fee = (notional * self.fee_rate).quantize(
                Decimal("0.00000001"), rounding=ROUND_HALF_UP
            )
        else:
            fill_fee = Decimal(str(fee))
        now = _now_ms()
        trade_id = str(self._next_trade_id)
        self._next_trade_id += 1
        bill_id = f"B{self._next_bill_id}"
        self._next_bill_id += 1
        old_acc = Decimal(str(order["accFillSz"]))
        old_avg = Decimal(str(order["avgPx"])) if old_acc > 0 else Decimal("0")
        new_acc = old_acc + fill_contracts
        with _decimal_context():
            new_avg = (
                (old_acc * old_avg + fill_contracts * fill_px) / new_acc
                if new_acc > 0
                else Decimal("0")
            )
        fill = {
            "instType": "SWAP",
            "instId": order["instId"],
            "tradeId": trade_id,
            "ordId": ord_id,
            "clOrdId": order["clOrdId"],
            "billId": bill_id,
            "tag": "",
            "fillPx": _decimal_str(fill_px),
            "fillSz": _decimal_str(fill_contracts),
            "side": order["side"],
            "posSide": order["posSide"],
            "execType": "T",
            "feeCcy": fee_ccy,
            "fee": _decimal_str(fill_fee),
            "ts": now,
        }
        self.fills.append(fill)
        order["accFillSz"] = _decimal_str(new_acc)
        order["avgPx"] = _decimal_str(new_avg)
        order["fillPx"] = _decimal_str(fill_px)
        order["fillSz"] = _decimal_str(fill_contracts)
        order["tradeId"] = trade_id
        order["feeCcy"] = fee_ccy
        order["fee"] = _decimal_str(fill_fee)
        order["fillTime"] = str(now)
        order["uTime"] = now
        order_size = Decimal(str(order["sz"]))
        order["state"] = "filled" if new_acc >= order_size else "partially_filled"
        return dict(fill)

    def cancel_order(self, ord_id: str) -> dict[str, Any] | None:
        with self._lock:
            order = self.orders.get(str(ord_id))
            if order is None:
                return None
            if order["state"] in ("live", "partially_filled"):
                order["state"] = "canceled"
                order["uTime"] = _now_ms()
            return self._public_order(order)

    # -- 控制 API（R29，仅回环；未开启 --control-api 时路由 404） -------------

    def _default_balances(self) -> list[dict[str, Any]]:
        return [
            {
                "ccy": "USDT",
                "bal": "100000",
                "frozenBal": "0",
                "availBal": "100000",
                "unrealizedProfit": "0",
                "equity": "100000",
            }
        ]

    def control_state(self) -> dict[str, Any]:
        with self._lock:
            orders = [
                self._public_order(order)
                for order in sorted(
                    self.orders.values(),
                    key=lambda item: _ord_sort_key(item["ordId"]),
                )
            ]
            trigger_orders = [
                self._public_trigger_pending(trig)
                for trig in self.trigger_orders.values()
                if trig["_status"] == "open"
            ]
            trigger_orders.sort(key=lambda item: _ord_sort_key(item["ordId"]))
            trigger_history = [
                self._public_trigger_history(trig)
                for trig in self.trigger_orders.values()
                if trig["_status"] != "open"
            ]
            trigger_history.sort(
                key=lambda item: _ord_sort_key(item["ordId"]), reverse=True
            )
            return {
                "ok": True,
                "orders": orders,
                "triggerOrders": trigger_orders,
                "triggerHistory": trigger_history,
                "fills": [dict(item) for item in self.fills],
                "positions": [dict(item) for item in self.positions],
                "balances": [dict(item) for item in self.balances],
                "requestsSeen": [dict(item) for item in self.requests_seen],
            }

    def control_reset(self) -> None:
        with self._lock:
            self.orders.clear()
            self.orders_by_cl.clear()
            self.fills.clear()
            self.requests_seen.clear()
            self.trigger_orders.clear()
            self.trigger_orders_by_cl.clear()
            self.trigger_behavior = "accept"
            self.trigger_behaviors.clear()
            self.trigger_behavior_queue.clear()
            self.trigger_cancel_behavior = "accept"
            self.trigger_cancel_behaviors.clear()
            self.trigger_cancel_behavior_queue.clear()
            self.trigger_echo_client_order_id = True
            self.order_behavior = "accept"
            self.order_behaviors.clear()
            self.behavior_queue.clear()
            self.cancel_behavior = "accept"
            self.cancel_behaviors.clear()
            self.cancel_behavior_queue.clear()
            self.timeout_hold_sec = 1.0
            self.positions = []
            self.balances = self._default_balances()
            self.leverage = {
                "BTC-USDT-SWAP": {
                    "instId": "BTC-USDT-SWAP",
                    "lever": "5",
                    "mgnMode": "cross",
                    "mrgPosition": "merge",
                },
                "ETH-USDT-SWAP": {
                    "instId": "ETH-USDT-SWAP",
                    "lever": "5",
                    "mgnMode": "cross",
                    "mrgPosition": "merge",
                },
            }
            self._next_ord_id = 1000
            self._next_trade_id = 1
            self._next_bill_id = 1

    def _handle_control(
        self, method: str, path: str, payload: Any
    ) -> tuple[int, dict[str, Any]]:
        body = payload if isinstance(payload, dict) else {}
        if method == "GET" and path == "/__control/state":
            return 200, self.control_state()
        if method != "POST":
            return 404, {"ok": False, "error": "NOT_FOUND"}
        if path == "/__control/reset":
            self.control_reset()
            return 200, {"ok": True}
        if path == "/__control/positions":
            positions = body.get("positions")
            if not isinstance(positions, list):
                return 400, {"ok": False, "error": "positions must be a list"}
            self.set_positions(positions)
            return 200, {"ok": True, "count": len(positions)}
        if path == "/__control/balances":
            balances = body.get("balances")
            if not isinstance(balances, list):
                return 400, {"ok": False, "error": "balances must be a list"}
            with self._lock:
                self.balances = [dict(item) for item in balances if isinstance(item, dict)]
                count = len(self.balances)
            return 200, {"ok": True, "count": count}
        if path == "/__control/leverage":
            if "leverage" not in body:
                return 400, {"ok": False, "error": "leverage required"}
            lever = body.get("leverage")
            inst_id = body.get("instId")
            with self._lock:
                target_ids = (
                    [str(inst_id)] if inst_id else list(self.leverage.keys())
                )
            for target in target_ids:
                self.set_leverage(target, lever)
            return 200, {
                "ok": True,
                "leverage": _decimal_str(lever),
                "instIds": target_ids,
            }
        if path == "/__control/order-behavior":
            behavior = body.get("behavior")
            scope = str(body.get("scope") or "order")
            cl_ord_id = body.get("clOrdId")
            if not isinstance(behavior, str) or not behavior.strip():
                return 400, {"ok": False, "error": "behavior required"}
            if cl_ord_id is not None and not isinstance(cl_ord_id, str):
                return 400, {"ok": False, "error": "clOrdId must be string or null"}
            if scope == "order":
                self.set_order_behavior(behavior, cl_ord_id or None)
            elif scope == "trigger":
                self.set_trigger_behavior(behavior, cl_ord_id or None)
            elif scope == "cancel":
                self.set_cancel_behavior(behavior, cl_ord_id or None)
            elif scope == "cancel-trigger":
                with self._lock:
                    if cl_ord_id:
                        self.trigger_cancel_behaviors[str(cl_ord_id)] = behavior
                    else:
                        self.trigger_cancel_behavior = behavior
            else:
                return 400, {"ok": False, "error": "invalid scope"}
            return 200, {
                "ok": True,
                "scope": scope,
                "clOrdId": cl_ord_id,
                "behavior": behavior,
            }
        if path == "/__control/fill-order":
            cl_ord_id = body.get("clOrdId")
            ord_id = body.get("ordId")
            if not cl_ord_id and not ord_id:
                return 400, {"ok": False, "error": "clOrdId or ordId required"}
            if "contracts" not in body:
                return 400, {"ok": False, "error": "contracts required"}
            key = str(cl_ord_id or ord_id)
            try:
                fill = self.fill_order(
                    key,
                    body.get("contracts"),
                    body.get("px"),
                    body.get("fee"),
                    str(body.get("feeCcy") or "USDT"),
                )
            except (KeyError, ValueError) as ex:
                return 400, {"ok": False, "error": str(ex)}
            return 200, {"ok": True, "fill": fill}
        if path == "/__control/tick":
            if "last" not in body:
                return 400, {"ok": False, "error": "last required"}
            try:
                triggered = self.tick(
                    body.get("last"),
                    body.get("instId"),
                    body.get("contracts"),
                )
            except ValueError as ex:
                return 400, {"ok": False, "error": str(ex)}
            return 200, {"ok": True, "triggered": triggered}
        if path == "/__control/cancel-trigger-order":
            ord_id = body.get("ordId")
            if not ord_id:
                return 400, {"ok": False, "error": "ordId required"}
            row = self.cancel_trigger_order(str(ord_id))
            return 200, {
                "ok": True,
                "cancelled": row is not None,
                "triggerOrder": row,
            }
        if path == "/__control/echo-client-order-id":
            enabled = body.get("enabled")
            if not isinstance(enabled, bool):
                return 400, {"ok": False, "error": "enabled must be boolean"}
            self.set_trigger_echo_client_order_id(enabled)
            return 200, {"ok": True, "enabled": enabled}
        return 404, {"ok": False, "error": "NOT_FOUND"}

    # -- 内部记录/查询 ----------------------------------------------------

    def _record(self, method: str, path: str, payload: Any) -> None:
        with self._lock:
            self.requests_seen.append(
                {
                    "method": method,
                    "path": path,
                    "body": _sanitize(payload) if payload is not None else None,
                }
            )

    def _instrument(self, inst_id: str) -> dict[str, Any] | None:
        for item in self.instruments:
            if item.get("instId") == inst_id:
                return item
        return None

    def _public_order(self, order: dict[str, Any]) -> dict[str, Any]:
        return {
            "instType": "SWAP",
            "instId": order["instId"],
            "ordId": order["ordId"],
            "clOrdId": order["clOrdId"],
            "tag": "",
            "px": order["px"],
            "sz": order["sz"],
            "ordType": order["ordType"],
            "side": order["side"],
            "posSide": order["posSide"],
            "tdMode": "cross",
            "mrgPosition": "merge",
            "state": order["state"],
            "accFillSz": order["accFillSz"],
            "avgPx": order["avgPx"],
            "fillPx": order.get("fillPx", ""),
            "fillSz": order.get("fillSz", "0"),
            "tradeId": order.get("tradeId", ""),
            "feeCcy": order.get("feeCcy", "USDT"),
            "fee": order.get("fee", "0"),
            "fillTime": order.get("fillTime", ""),
            "cTime": str(order["cTime"]),
            "uTime": str(order["uTime"]),
        }

    def _trigger_leg_type(self, trig: dict[str, Any]) -> str | None:
        explicit = trig.get("_leg_type")
        if explicit:
            return str(explicit).upper()
        cl = str(trig.get("clOrdId") or "")
        if len(cl) == 14 and cl.startswith("TPP") and cl[10] in ("S", "T"):
            return "STOP_LOSS" if cl[10] == "S" else "TAKE_PROFIT"
        return None

    def _public_trigger_pending(self, trig: dict[str, Any]) -> dict[str, Any]:
        row: dict[str, Any] = {
            "instType": "SWAP",
            "instId": trig["instId"],
            "ordId": trig["ordId"],
            "triggerPx": trig["triggerPx"],
            "ordPx": "0",
            "sz": trig["sz"],
            "ordType": trig.get("ordType", "market"),
            "side": trig["side"],
            "posSide": trig["posSide"],
            "tdMode": trig.get("tdMode", "cross"),
            "triggerOrderType": "Conditional",
            "triggerPxType": "last",
            "lever": str(self.leverage.get(trig["instId"], {}).get("lever", "5")),
            "cTime": str(trig["cTime"]),
            "uTime": str(trig["uTime"]),
        }
        if self.trigger_echo_client_order_id:
            row["clOrdId"] = trig["clOrdId"]
        return row

    def _public_trigger_history(self, trig: dict[str, Any]) -> dict[str, Any]:
        row: dict[str, Any] = {
            "instType": "SWAP",
            "instId": trig["instId"],
            "ordId": trig["ordId"],
            "px": str(trig.get("_fillPx") or "0"),
            "sz": trig["sz"],
            "triggerPx": trig["triggerPx"],
            "triggerPxType": "last",
            "ordType": trig.get("ordType", "market"),
            "side": trig["side"],
            "posSide": trig["posSide"],
            "tdMode": trig.get("tdMode", "cross"),
            "lever": str(self.leverage.get(trig["instId"], {}).get("lever", "5")),
            "triggerTime": str(int(trig.get("triggerTime") or 0)),
            "uTime": str(trig["uTime"]),
            "cTime": str(trig["cTime"]),
            "errorCode": "0",
            "errorMsg": "",
        }
        if self.trigger_echo_client_order_id:
            row["clOrdId"] = trig["clOrdId"]
        return row

    def _trigger_trigger_order_locked(
        self, trig: dict[str, Any], fill_contracts: Decimal, last: Any
    ) -> dict[str, Any]:
        """触发单个触发单：生成同 ordId/clOrdId 的普通市价单并成交。"""
        ord_id = trig["ordId"]
        cl = trig["clOrdId"]
        fill_px = Decimal(str(last))
        now = _now_ms()
        order = {
            "instId": trig["instId"],
            "ordId": ord_id,
            "clOrdId": cl,
            "side": trig["side"],
            "posSide": trig["posSide"],
            "ordType": "market",
            "tdMode": trig.get("tdMode", "cross"),
            "mrgPosition": trig.get("mrgPosition", "merge"),
            "sz": trig["sz"],
            "px": "0",
            "_px_dec": None,
            "state": "live",
            "accFillSz": "0",
            "avgPx": "0",
            "fillPx": "",
            "fillSz": "0",
            "tradeId": "",
            "feeCcy": "USDT",
            "fee": "0",
            "fillTime": "",
            "cTime": now,
            "uTime": now,
        }
        self.orders[ord_id] = order
        self.orders_by_cl[cl] = ord_id
        fill = self._fill_order_locked(cl, fill_contracts, fill_px)
        trig["_status"] = "triggered"
        trig["triggerTime"] = now
        trig["_fillPx"] = _decimal_str(fill_px)
        trig["uTime"] = now
        return {
            "ordId": ord_id,
            "clOrdId": cl,
            "triggerPx": trig["triggerPx"],
            "fill": dict(fill),
            "order": self._public_order(order),
        }

    def _ok(self, data: Any) -> tuple[str, int, dict[str, Any]]:
        return ("json", 200, {"code": "0", "msg": "", "data": data})

    def _s_code_reject(self, cl_ord_id: str, code: str, msg: str) -> tuple[str, int, dict[str, Any]]:
        return self._ok(
            {
                "ordId": "",
                "clOrdId": cl_ord_id,
                "tag": "",
                "sCode": code,
                "sMsg": msg,
            }
        )

    # -- 鉴权 -------------------------------------------------------------

    def _verify_auth(
        self,
        method: str,
        full_path: str,
        raw_body: bytes,
        headers: Any,
    ) -> tuple[str, str, int] | None:
        key = headers.get("DC-ACCESS-KEY")
        sign = headers.get("DC-ACCESS-SIGN")
        timestamp = headers.get("DC-ACCESS-TIMESTAMP")
        passphrase = headers.get("DC-ACCESS-PASSPHRASE")
        if not key:
            return ("50103", "KEY header is empty", 401)
        if not passphrase:
            return ("50104", "PASSPHRASE header is empty", 401)
        if not sign:
            return ("50106", "SIGN header is empty", 401)
        if not timestamp:
            return ("50107", "TIMESTAMP header is empty", 401)
        if key != self.api_key:
            return ("50113", "Invalid KEY", 401)
        if passphrase != self.passphrase:
            return ("50105", "Invalid passphrase", 401)
        if not _ISO_MS_RE.fullmatch(str(timestamp)):
            return ("50112", "Invalid timestamp", 401)
        body_text = raw_body.decode("utf-8", errors="replace") if raw_body else ""
        expected = _sign(self.api_secret, str(timestamp), method, full_path, body_text)
        if not hmac.compare_digest(expected, str(sign)):
            return ("50111", "Invalid signature", 401)
        return None

    # -- 路由 -------------------------------------------------------------

    def _route_private(
        self,
        method: str,
        path: str,
        parsed: Any,
        payload: Any,
        raw_body: bytes,
        headers: Any,
    ) -> tuple[str, Any]:
        qs = parse_qs(parsed.query, keep_blank_values=True)

        def q(name: str) -> str | None:
            values = qs.get(name)
            return values[0] if values else None

        if method == "GET" and path == "/deepcoin/account/uid":
            return self._ok(self.uid)
        if method == "GET" and path == "/deepcoin/account/balances":
            with self._lock:
                data = [dict(item) for item in self.balances]
            ccy = q("ccy")
            if ccy:
                data = [item for item in data if item.get("ccy") == ccy]
            return self._ok(data)
        if method == "GET" and path == "/deepcoin/account/positions":
            with self._lock:
                data = [dict(item) for item in self.positions]
            inst_id = q("instId")
            if inst_id:
                data = [item for item in data if item.get("instId") == inst_id]
            return self._ok(data)
        if method == "GET" and path == "/deepcoin/account/leverage-info":
            inst_id = q("instId") or ""
            with self._lock:
                info = self.leverage.get(inst_id)
            if info is None:
                return self._ok(
                    {
                        "instId": inst_id,
                        "lever": "5",
                        "mgnMode": q("mgnMode") or "cross",
                        "mrgPosition": q("mrgPosition") or "merge",
                    }
                )
            return self._ok(dict(info))
        if path == "/deepcoin/trade/order":
            if method != "POST":
                return ("json", 405, {"code": "50115", "msg": "Invalid request type"})
            return self._handle_place(payload)
        if method == "GET" and path == "/deepcoin/trade/orderByID":
            return self._ok(self._find_orders(q("instId"), q("ordId")))
        if method == "GET" and path == "/deepcoin/trade/finishOrderByID":
            return self._ok(self._find_orders(q("instId"), q("ordId")))
        if method == "GET" and path == "/deepcoin/trade/v2/orders-pending":
            with self._lock:
                inst_id = q("instId")
                ord_id = q("ordId")
                index_raw = q("index")
                limit_raw = q("limit")
                try:
                    index = max(1, int(index_raw)) if index_raw else 1
                except ValueError:
                    index = 1
                try:
                    limit = int(limit_raw) if limit_raw else 100
                except ValueError:
                    limit = 100
                limit = max(1, min(limit, 100))
                seen_ord_ids: set[str] = set()
                matching = []
                for order in self.orders.values():
                    if order["state"] not in ("live", "partially_filled"):
                        continue
                    if inst_id and order["instId"] != inst_id:
                        continue
                    if ord_id and order["ordId"] != ord_id:
                        continue
                    if order["ordId"] in seen_ord_ids:
                        continue
                    seen_ord_ids.add(order["ordId"])
                    matching.append(order)
                matching.sort(key=lambda item: _ord_sort_key(item["ordId"]))
                start = (index - 1) * limit
                data = [
                    self._public_order(order)
                    for order in matching[start : start + limit]
                ]
            return self._ok(data)
        if method == "GET" and path == "/deepcoin/trade/fills":
            inst_id = q("instId")
            ord_id = q("ordId")
            begin = q("begin")
            end = q("end")
            before = q("before")
            begin_ms = int(begin) if begin and begin.isdigit() else None
            end_ms = int(end) if end and end.isdigit() else None
            before_ms = int(before) if before and before.isdigit() else None
            limit_raw = q("limit")
            try:
                limit = int(limit_raw) if limit_raw else 100
            except ValueError:
                limit = 100
            limit = max(1, min(limit, 100))
            with self._lock:
                matched = []
                for fill in self.fills:
                    if inst_id and fill["instId"] != inst_id:
                        continue
                    if ord_id and fill["ordId"] != ord_id:
                        continue
                    ts = int(fill["ts"])
                    if begin_ms is not None and ts < begin_ms:
                        continue
                    if end_ms is not None and ts > end_ms:
                        continue
                    if before_ms is not None and ts > before_ms:
                        continue
                    matched.append(fill)
                matched.sort(
                    key=lambda item: (
                        int(item["ts"]),
                        _ord_sort_key(item.get("tradeId")),
                    )
                )
                data = [dict(fill) for fill in matched[:limit]]
            return self._ok(data)
        if method == "GET" and path == "/deepcoin/trade/orders-history":
            inst_id = q("instId")
            ord_id = q("ordId")
            state = q("state")
            after = q("after")
            limit_raw = q("limit")
            try:
                limit = int(limit_raw) if limit_raw else 100
            except ValueError:
                limit = 100
            limit = max(1, min(limit, 100))
            with self._lock:
                data = []
                for order in self.orders.values():
                    if state:
                        if order["state"] != state:
                            continue
                    elif order["state"] not in ("filled", "canceled"):
                        continue
                    if inst_id and order["instId"] != inst_id:
                        continue
                    if ord_id and order["ordId"] != ord_id:
                        continue
                    if after:
                        if _ord_sort_key(order["ordId"]) >= _ord_sort_key(after):
                            continue
                    data.append(self._public_order(order))
                data.sort(
                    key=lambda item: _ord_sort_key(str(item.get("ordId") or "")),
                    reverse=True,
                )
                data = data[:limit]
            return self._ok(data)
        if path == "/deepcoin/trade/cancel-order":
            if method != "POST":
                return ("json", 405, {"code": "50115", "msg": "Invalid request type"})
            return self._handle_cancel(payload)
        if path == "/deepcoin/trade/trigger-order":
            if method != "POST":
                return ("json", 405, {"code": "50115", "msg": "Invalid request type"})
            return self._handle_trigger_place(payload)
        if method == "GET" and path == "/deepcoin/trade/trigger-orders-pending":
            inst_id = q("instId")
            ord_id = q("ordId")
            index_raw = q("index")
            limit_raw = q("limit")
            try:
                index = max(1, int(index_raw)) if index_raw else 1
            except ValueError:
                index = 1
            try:
                limit = int(limit_raw) if limit_raw else 100
            except ValueError:
                limit = 100
            limit = max(1, min(limit, 100))
            with self._lock:
                matching = []
                for trig in self.trigger_orders.values():
                    if trig["_status"] != "open":
                        continue
                    if inst_id and trig["instId"] != inst_id:
                        continue
                    if ord_id and trig["ordId"] != ord_id:
                        continue
                    matching.append(trig)
                matching.sort(key=lambda item: _ord_sort_key(item["ordId"]))
                start = (index - 1) * limit
                data = [
                    self._public_trigger_pending(trig)
                    for trig in matching[start : start + limit]
                ]
            return self._ok(data)
        if method == "GET" and path == "/deepcoin/trade/trigger-orders-history":
            inst_id = q("instId")
            ord_id = q("ordId")
            after = q("after")
            limit_raw = q("limit")
            try:
                limit = int(limit_raw) if limit_raw else 100
            except ValueError:
                limit = 100
            limit = max(1, min(limit, 100))
            with self._lock:
                data = []
                for trig in self.trigger_orders.values():
                    if trig["_status"] == "open":
                        continue
                    if inst_id and trig["instId"] != inst_id:
                        continue
                    if ord_id and trig["ordId"] != ord_id:
                        continue
                    if after:
                        if _ord_sort_key(trig["ordId"]) >= _ord_sort_key(after):
                            continue
                    data.append(self._public_trigger_history(trig))
                data.sort(
                    key=lambda item: _ord_sort_key(str(item.get("ordId") or "")),
                    reverse=True,
                )
                data = data[:limit]
            return self._ok(data)
        if path == "/deepcoin/trade/cancel-trigger-order":
            if method != "POST":
                return ("json", 405, {"code": "50115", "msg": "Invalid request type"})
            return self._handle_trigger_cancel(payload)
        return ("json", 404, {"code": "404", "msg": "Not Found"})

    def _instruments_response(self, parsed: Any) -> dict[str, Any]:
        qs = parse_qs(parsed.query, keep_blank_values=True)
        inst_id = (qs.get("instId") or [None])[0]
        with self._lock:
            data = [dict(item) for item in self.instruments]
        if inst_id:
            data = [item for item in data if item.get("instId") == inst_id]
        return {"code": "0", "msg": "", "data": data}

    def _find_orders(self, inst_id: str | None, ord_id: str | None) -> list[dict[str, Any]]:
        if not ord_id:
            return []
        with self._lock:
            order = self.orders.get(str(ord_id))
            if order is None:
                return []
            if inst_id and order["instId"] != inst_id:
                return []
            return [self._public_order(order)]

    # -- 下单 -------------------------------------------------------------

    @staticmethod
    def _parse_reject(
        behavior: str, default_code: str, default_msg: str
    ) -> tuple[str, str]:
        parts = str(behavior).split(":", 2)
        code = parts[1] if len(parts) > 1 and parts[1] else default_code
        msg = parts[2] if len(parts) > 2 and parts[2] else default_msg
        return code, msg

    def _timeout_hold_sec(self, behavior: str) -> float:
        text_value = str(behavior)
        if text_value.startswith("timeout:"):
            suffix = text_value.split(":", 1)[1].strip()
            if suffix and suffix.lower() != "none":
                try:
                    value = float(suffix)
                except ValueError:
                    value = None
                if value is not None and value >= 0:
                    return value
        return float(self.timeout_hold_sec)

    def _select_order_behavior(self, cl_ord_id: str) -> str:
        if cl_ord_id in self.order_behaviors:
            return self.order_behaviors[cl_ord_id]
        if self.behavior_queue:
            return self.behavior_queue.pop(0)
        return self.order_behavior

    def _handle_place(self, payload: Any) -> tuple[str, Any]:
        if not isinstance(payload, dict):
            return ("json", 400, {"code": "51000", "msg": "Invalid request body"})
        inst_id = str(payload.get("instId") or "")
        cl_ord_id = str(payload.get("clOrdId") or "")
        if not cl_ord_id:
            with self._lock:
                self._next_ord_id += 1
                cl_ord_id = f"FAKE{self._next_ord_id}"
        if not _CLIENT_ORDER_ID_RE.fullmatch(cl_ord_id):
            return self._s_code_reject(cl_ord_id, "51000", "invalid clOrdId")
        with self._lock:
            if cl_ord_id in self.orders_by_cl:
                return self._s_code_reject(cl_ord_id, "52001", "duplicate clOrdId")
            behavior = self._select_order_behavior(cl_ord_id)
            if behavior == "http500":
                return (
                    "raw",
                    500,
                    "text/plain; charset=utf-8",
                    b"Internal Server Error",
                )
            if behavior.startswith("reject"):
                code, msg = self._parse_reject(
                    behavior, "51008", "Insufficient balance"
                )
                return self._s_code_reject(cl_ord_id, code, msg)
            if behavior == "disconnect":
                # 连接在请求处理前被直接关闭：不建单、不返回任何字节。
                return ("disconnect", None)
            instrument = self._instrument(inst_id)
            if instrument is None:
                return self._s_code_reject(cl_ord_id, "51000", "Unknown instrument")
            side = str(payload.get("side") or "")
            pos_side = str(payload.get("posSide") or "")
            ord_type = str(payload.get("ordType") or "")
            td_mode = str(payload.get("tdMode") or "")
            mrg_position = str(payload.get("mrgPosition") or "")
            px_raw = payload.get("px")
            try:
                sz = Decimal(str(payload.get("sz")))
            except (InvalidOperation, ValueError):
                return self._s_code_reject(cl_ord_id, "51000", "invalid sz")
            if (
                side not in ("buy", "sell")
                or pos_side not in ("long", "short")
                or ord_type not in ("market", "limit")
                or td_mode != "cross"
                or mrg_position != "merge"
                or not sz.is_finite()
                or sz <= 0
                or sz != sz.to_integral_value()
            ):
                return self._s_code_reject(cl_ord_id, "51000", "invalid order parameters")
            px_dec: Decimal | None = None
            if ord_type == "limit":
                try:
                    px_dec = Decimal(str(px_raw))
                except (InvalidOperation, ValueError):
                    return self._s_code_reject(cl_ord_id, "51000", "invalid px")
                if not px_dec.is_finite() or px_dec <= 0:
                    return self._s_code_reject(cl_ord_id, "51000", "invalid px")
                px_text = _decimal_str(px_dec)
            else:
                px_text = "0"

            self._next_ord_id += 1
            ord_id = str(self._next_ord_id)
            now = _now_ms()
            order = {
                "instId": inst_id,
                "ordId": ord_id,
                "clOrdId": cl_ord_id,
                "side": side,
                "posSide": pos_side,
                "ordType": ord_type,
                "tdMode": td_mode,
                "mrgPosition": mrg_position,
                "sz": _decimal_str(sz),
                "px": px_text,
                "_px_dec": px_dec,
                "state": "live",
                "accFillSz": "0",
                "avgPx": "0",
                "fillPx": "",
                "fillSz": "0",
                "tradeId": "",
                "feeCcy": "USDT",
                "fee": "0",
                "fillTime": "",
                "cTime": now,
                "uTime": now,
            }
            self.orders[ord_id] = order
            self.orders_by_cl[cl_ord_id] = ord_id
            if behavior == "accept_then_partial":
                fill_sz = Decimal("1") if sz > 1 else sz
                self._fill_order_locked(cl_ord_id, fill_sz, px_dec)
            elif behavior == "accept_then_fill":
                self._fill_order_locked(cl_ord_id, sz, px_dec)

        if behavior == "timeout" or behavior.startswith("timeout:"):
            return ("timeout", self._timeout_hold_sec(behavior))
        return self._ok(
            {
                "ordId": ord_id,
                "clOrdId": cl_ord_id,
                "tag": "",
                "sCode": "0",
                "sMsg": "",
            }
        )

    # -- 撤单 -------------------------------------------------------------

    def _select_cancel_behavior(self, key: str, *aliases: str) -> str:
        for candidate in (key, *aliases):
            if candidate and candidate in self.cancel_behaviors:
                return self.cancel_behaviors[candidate]
        if self.cancel_behavior_queue:
            return self.cancel_behavior_queue.pop(0)
        return self.cancel_behavior

    def _handle_cancel(self, payload: Any) -> tuple[str, Any]:
        if not isinstance(payload, dict):
            return ("json", 400, {"code": "51000", "msg": "Invalid request body"})
        inst_id = str(payload.get("instId") or "")
        ord_id = str(payload.get("ordId") or "")
        cl_ord_id = str(payload.get("clOrdId") or "")
        with self._lock:
            target_id = ord_id
            if not target_id and cl_ord_id:
                target_id = self.orders_by_cl.get(cl_ord_id, "")
            order = self.orders.get(target_id) if target_id else None
            key = ord_id or cl_ord_id or target_id
            behavior = self._select_cancel_behavior(
                key,
                cl_ord_id,
                str(order.get("clOrdId") or "") if order else "",
            )
            if behavior == "http500":
                return (
                    "raw",
                    500,
                    "text/plain; charset=utf-8",
                    b"Internal Server Error",
                )
            if behavior == "timeout" or behavior.startswith("timeout:"):
                return ("timeout", self._timeout_hold_sec(behavior))
            if behavior == "disconnect":
                return ("disconnect", None)
            if order is None:
                return self._ok(
                    {
                        "ordId": ord_id,
                        "clOrdId": cl_ord_id,
                        "sCode": "51004",
                        "sMsg": "Order not found",
                    }
                )
            if inst_id and order["instId"] != inst_id:
                return self._ok(
                    {
                        "ordId": target_id,
                        "clOrdId": order["clOrdId"],
                        "sCode": "51000",
                        "sMsg": "instId mismatch",
                    }
                )
            if behavior.startswith("reject"):
                code, msg = self._parse_reject(
                    behavior, "51400", "Order cannot be canceled"
                )
                return self._ok(
                    {
                        "ordId": target_id,
                        "clOrdId": order["clOrdId"],
                        "sCode": code,
                        "sMsg": msg,
                    }
                )
            if order["state"] in ("filled", "canceled"):
                return self._ok(
                    {
                        "ordId": target_id,
                        "clOrdId": order["clOrdId"],
                        "sCode": "51400",
                        "sMsg": "Order cannot be canceled",
                    }
                )
            order["state"] = "canceled"
            order["uTime"] = _now_ms()
            return self._ok(
                {
                    "ordId": target_id,
                    "clOrdId": order["clOrdId"],
                    "sCode": "0",
                    "sMsg": "",
                }
            )


    # -- 触发单（R28-2） --------------------------------------------------

    def _select_trigger_behavior(self, cl_ord_id: str) -> str:
        if cl_ord_id in self.trigger_behaviors:
            return self.trigger_behaviors[cl_ord_id]
        if self.trigger_behavior_queue:
            return self.trigger_behavior_queue.pop(0)
        return self.trigger_behavior

    def _select_trigger_cancel_behavior(self, key: str, *aliases: str) -> str:
        for candidate in (key, *aliases):
            if candidate and candidate in self.trigger_cancel_behaviors:
                return self.trigger_cancel_behaviors[candidate]
        if self.trigger_cancel_behavior_queue:
            return self.trigger_cancel_behavior_queue.pop(0)
        return self.trigger_cancel_behavior

    @staticmethod
    def _parse_trigger_reject(behavior: str) -> tuple[str, str]:
        parts = str(behavior).split(":", 2)
        code = parts[1] if len(parts) > 1 and parts[1] else "51008"
        msg = parts[2] if len(parts) > 2 and parts[2] else "trigger order rejected"
        return code, msg

    def _handle_trigger_place(self, payload: Any) -> tuple[str, Any]:
        if not isinstance(payload, dict):
            return ("json", 400, {"code": "51000", "msg": "Invalid request body"})
        inst_id = str(payload.get("instId") or "")
        cl_ord_id = str(payload.get("clOrdId") or "")
        if not cl_ord_id:
            with self._lock:
                self._next_ord_id += 1
                cl_ord_id = f"TRG{self._next_ord_id}"
        if not _CLIENT_ORDER_ID_RE.fullmatch(cl_ord_id):
            return self._s_code_reject(cl_ord_id, "51000", "invalid clOrdId")
        with self._lock:
            if (
                cl_ord_id in self.orders_by_cl
                or cl_ord_id in self.trigger_orders_by_cl
            ):
                return self._s_code_reject(cl_ord_id, "52001", "duplicate clOrdId")
            behavior = self._select_trigger_behavior(cl_ord_id)
            if behavior == "http500":
                return (
                    "raw",
                    500,
                    "text/plain; charset=utf-8",
                    b"Internal Server Error",
                )
            if behavior == "disconnect":
                return ("disconnect", None)
            if behavior.startswith("reject"):
                code, msg = self._parse_trigger_reject(behavior)
                return self._s_code_reject(cl_ord_id, code, msg)
            instrument = self._instrument(inst_id)
            if instrument is None:
                return self._s_code_reject(cl_ord_id, "51000", "Unknown instrument")
            side = str(payload.get("side") or "")
            pos_side = str(payload.get("posSide") or "")
            order_type = str(payload.get("orderType") or "")
            td_mode = str(payload.get("tdMode") or "")
            mrg_position = str(payload.get("mrgPosition") or "")
            try:
                sz = Decimal(str(payload.get("sz")))
            except (InvalidOperation, ValueError):
                return self._s_code_reject(cl_ord_id, "51000", "invalid sz")
            try:
                trigger_px = Decimal(str(payload.get("triggerPrice")))
            except (InvalidOperation, ValueError):
                return self._s_code_reject(cl_ord_id, "51000", "invalid triggerPrice")
            if (
                side not in ("buy", "sell")
                or pos_side not in ("long", "short")
                or order_type != "market"
                or td_mode != "cross"
                or mrg_position != "merge"
                or not sz.is_finite()
                or sz <= 0
                or sz != sz.to_integral_value()
                or not trigger_px.is_finite()
                or trigger_px <= 0
            ):
                return self._s_code_reject(
                    cl_ord_id, "51000", "invalid trigger order parameters"
                )
            if "productGroup" in payload and str(payload.get("productGroup")) != "Swap":
                return self._s_code_reject(cl_ord_id, "51000", "invalid productGroup")
            if "isCrossMargin" in payload and int(payload.get("isCrossMargin") or 0) != 1:
                return self._s_code_reject(cl_ord_id, "51000", "invalid isCrossMargin")
            self._next_ord_id += 1
            ord_id = str(self._next_ord_id)
            now = _now_ms()
            trig = {
                "instId": inst_id,
                "ordId": ord_id,
                "clOrdId": cl_ord_id,
                "side": side,
                "posSide": pos_side,
                "sz": _decimal_str(sz),
                "triggerPx": _decimal_str(trigger_px),
                "ordType": "market",
                "tdMode": td_mode,
                "mrgPosition": mrg_position,
                "cTime": now,
                "uTime": now,
                "triggerTime": 0,
                "_status": "open",
                "_leg_type": None,
            }
            self.trigger_orders[ord_id] = trig
            self.trigger_orders_by_cl[cl_ord_id] = ord_id
        if behavior == "timeout" or behavior.startswith("timeout:"):
            return ("timeout", self._timeout_hold_sec(behavior))
        return self._ok(
            {
                "ordId": ord_id,
                "clOrdId": cl_ord_id,
                "tag": "",
                "sCode": "0",
                "sMsg": "",
            }
        )

    def _handle_trigger_cancel(self, payload: Any) -> tuple[str, Any]:
        if not isinstance(payload, dict):
            return ("json", 400, {"code": "51000", "msg": "Invalid request body"})
        inst_id = str(payload.get("instId") or "")
        ord_id = str(payload.get("ordId") or "")
        with self._lock:
            trig = self.trigger_orders.get(ord_id)
            behavior = self._select_trigger_cancel_behavior(
                ord_id,
                str(trig.get("clOrdId") or "") if trig else "",
            )
            if behavior == "http500":
                return (
                    "raw",
                    500,
                    "text/plain; charset=utf-8",
                    b"Internal Server Error",
                )
            if behavior == "timeout" or behavior.startswith("timeout:"):
                return ("timeout", self._timeout_hold_sec(behavior))
            if behavior == "disconnect":
                return ("disconnect", None)
            if behavior.startswith("reject"):
                code, msg = self._parse_trigger_reject(behavior)
                return self._ok(
                    {
                        "ordId": ord_id,
                        "clOrdId": trig["clOrdId"] if trig else "",
                        "sCode": code,
                        "sMsg": msg,
                    }
                )
            if trig is None:
                return self._ok(
                    {
                        "ordId": ord_id,
                        "clOrdId": "",
                        "sCode": "24",
                        "sMsg": "OrderNotFound:1",
                    }
                )
            if inst_id and trig["instId"] != inst_id:
                return self._ok(
                    {
                        "ordId": ord_id,
                        "clOrdId": trig["clOrdId"],
                        "sCode": "51000",
                        "sMsg": "instId mismatch",
                    }
                )
            if trig["_status"] != "open":
                return self._ok(
                    {
                        "ordId": ord_id,
                        "clOrdId": trig["clOrdId"],
                        "sCode": "24",
                        "sMsg": "OrderNotFound:1",
                    }
                )
            trig["_status"] = "cancelled"
            trig["triggerTime"] = 0
            trig["uTime"] = _now_ms()
            return self._ok(
                {
                    "ordId": ord_id,
                    "clOrdId": trig["clOrdId"],
                    "sCode": "0",
                    "sMsg": "",
                }
            )


class _decimal_context:
    """高精度 Decimal 上下文（避免默认 28 位精度造成均价截断抖动）。"""

    def __enter__(self):
        from decimal import localcontext

        self._ctx = localcontext()
        self._inner = self._ctx.__enter__()
        self._inner.prec = 50
        return self._inner

    def __exit__(self, *exc: Any):
        return self._ctx.__exit__(*exc)


class _Handler(BaseHTTPRequestHandler):
    server_version = "FakeDeepcoin/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        return

    def do_GET(self) -> None:  # noqa: N802
        self._handle("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._handle("POST")

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_raw(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _apply_action(self, result: tuple[str, Any]) -> None:
        kind = result[0]
        if kind == "json":
            _, status, body = result
            self._send_json(int(status), body)
            return
        if kind == "raw":
            _, status, content_type, body = result
            self._send_raw(int(status), str(content_type), body)
            return
        if kind == "timeout":
            hold = float(result[1] or 0.0)
            if hold > 0:
                time.sleep(hold)
            self.close_connection = True
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            return
        # disconnect
        self.close_connection = True
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def _handle(self, method: str) -> None:
        fake: FakeDeepcoinServer = self.server.fake  # type: ignore[attr-defined]
        parsed = urlparse(self.path)
        path = parsed.path
        length = int(self.headers.get("Content-Length") or 0)
        raw_body = self.rfile.read(length) if length > 0 else b""
        payload: Any = None
        if raw_body:
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                payload = None
        if path.startswith("/__control/"):
            if not getattr(fake, "control_api", False) or not _host_is_loopback(
                str(self.client_address[0] or "")
            ):
                self._send_json(404, {"code": "404", "msg": "Not Found"})
                return
            status, body = fake._handle_control(method, path, payload)
            self._send_json(int(status), body)
            return
        fake._record(method, path, payload)
        if path == "/deepcoin/market/instruments":
            if method != "GET":
                self._send_json(405, {"code": "50115", "msg": "Invalid request type"})
                return
            self._send_json(200, fake._instruments_response(parsed))
            return
        if path.startswith("/deepcoin/account/") or path.startswith("/deepcoin/trade/"):
            err = fake._verify_auth(method, self.path, raw_body, self.headers)
            if err is not None:
                code, msg, status = err
                self._send_json(status, {"code": code, "msg": msg})
                return
            result = fake._route_private(method, path, parsed, payload, raw_body, self.headers)
            self._apply_action(result)
            return
        self._send_json(404, {"code": "404", "msg": "Not Found"})


def start_server(
    host: str = "127.0.0.1", port: int = 0, *, control_api: bool = False
) -> FakeDeepcoinServer:
    """便捷函数：创建并启动后台线程假服务。"""
    return FakeDeepcoinServer(
        host=host, port=port, control_api=control_api
    ).start()


# 兼容别名
DeepcoinFakeServer = FakeDeepcoinServer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local fake Deepcoin HTTP server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument(
        "--control-api",
        action="store_true",
        help="启用仅回环的控制 API（/__control/*）；默认关闭",
    )
    args = parser.parse_args(argv)
    if args.control_api and not _host_is_loopback(args.host):
        print(
            "--control-api requires a loopback --host (127.0.0.1/localhost/::1)",
            flush=True,
        )
        return 2
    server = FakeDeepcoinServer(
        host=args.host, port=args.port, control_api=args.control_api
    )
    print(f"fake Deepcoin listening on {server.base_url}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            server._httpd.server_close()
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
