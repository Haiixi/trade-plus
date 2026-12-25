#!/usr/bin/env python3
"""R3-4 离线全流程模拟：用替身后端执行 paper_lifecycle_check.py 的 run() 全路径。

不连任何真实服务。替身按后端/runner 的实际语义实现：
- 订阅在开启前 PAUSED/OFF，开启后 ACTIVE/PAPER（ExecutionConfigResponse 六字段）；
- 行情入库后仅当订阅 ACTIVE 时 runner 才按 SMA3（n=3）判断 close > sma 产生 BUY 信号；
- 计划轮询器按「bar 收盘年龄 > 300s → SIGNAL_STALE」「bar 收盘早于任务生效 → 不建计划」
  过滤；新鲜且晚于生效才建计划 / FILLED 订单 / 成交 / 持仓 / 桶统计 / 现金变动。

目的：在无隔离栈条件下验证脚本自身可跑通、时间线与全部断言自洽、证据 JSON 结构完整。
注意：这是替身模拟，不替代主会话的真实端到端验收。
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import time as real_time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlparse

REPO = Path(__file__).resolve().parents[5]
SCRIPT = REPO / "scripts" / "e2e" / "paper_lifecycle_check.py"


def load_module():
    spec = importlib.util.spec_from_file_location("paper_lifecycle_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_instant(text: str) -> datetime:
    value = text[:-1] + "+00:00" if text.endswith("Z") else text
    return datetime.fromisoformat(value).astimezone(timezone.utc)


class Clock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def utc_now(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now = self.now + timedelta(seconds=seconds)

    def wait_until(self, moment: datetime, label: str) -> None:
        if moment > self.now:
            self.now = moment


class FakeTime:
    """模块级 time 替身：sleep 推进假时钟，monotonic 用真实时钟避免死循环。"""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock

    def sleep(self, seconds: float) -> None:
        self.clock.advance(seconds)

    def monotonic(self) -> float:
        return real_time.monotonic()

    def time(self) -> float:
        return self.clock.now.timestamp()


class Backend:
    """最小后端 + runner + poller 语义替身。"""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.account_id = "account-1"
        self.strategy_id = None
        self.strategy_source = ""
        self.task_id = "task-1"
        self.allocation_id = None
        self.subscription_id = "sub-1"
        self.subscription_status = "PAUSED"
        self.subscription_execution = {"mode": "OFF"}
        self.enabled_at: datetime | None = None
        self.cash = Decimal("10000")
        self.candles: dict[datetime, dict] = {}
        self.signals: list[dict] = []
        self.plans: list[dict] = []
        self.orders: list[dict] = []
        self.fills: list[dict] = []
        self.positions: list[dict] = []
        self.instrument_id = None
        self.interval = "5m"
        self._fill_seq = 0
        self.ingest_notifications: list[str] = []
        # 反例场景开关（见 apply_scenario）
        self.scenario_reset_close: int | None = None
        self.scenario_duplicate_on_repost = False
        self.scenario_keep_paused = False
        self.scenario_position_bucket: str | None = None
        self._reposting = False

    # —— 行情 + runner + poller ——

    def ingest(self, candles: list[dict]) -> tuple[int, dict]:
        changed = 0
        for candle in candles:
            if self.instrument_id is None:
                self.instrument_id = f"BINANCE:SPOT:{candle['symbol']}"
            open_time = parse_instant(candle["openTime"])
            key = (candle["close"], candle["open"], candle["high"], candle["low"])
            existing = self.candles.get(open_time)
            if existing is not None and existing["payload"] == key:
                if self.scenario_duplicate_on_repost and self.fills:
                    # 复投后重复成交：模拟未去重导致第二条成交落库
                    self._duplicate_fill()
                continue
            self.candles[open_time] = {
                "openTime": candle["openTime"],
                "close": Decimal(candle["close"]),
                "payload": key,
            }
            if (
                self.scenario_reset_close is not None
                and Decimal(candle["close"]) == Decimal("90")
            ):
                # 缺陷注入：阈值复位 bar 改为 111（仍处于 MA 上方），复现「无复位段」回归
                self.candles[open_time]["close"] = Decimal(self.scenario_reset_close)
            changed += 1
            self._runner_on_bar(open_time)
        return changed, {
            "received": len(candles),
            "changed": changed,
            "unchanged": len(candles) - changed,
            "checkpoints": self._checkpoint_items(),
        }

    def _runner_on_bar(self, open_time: datetime) -> None:
        """runner：订阅 ACTIVE 才计算；SMA3 取截至该 bar 的最近 3 根收盘。"""
        if self.subscription_status != "ACTIVE" or not self.strategy_id:
            return
        closed = sorted(moment for moment in self.candles if moment <= open_time)
        if len(closed) < 3:
            return
        window = [self.candles[moment]["close"] for moment in closed[-3:]]
        sma = sum(window) / Decimal(len(window))
        close = self.candles[open_time]["close"]
        if close <= sma:
            return
        stop = (close * Decimal("0.93")).quantize(Decimal("1e-8"))
        target = (close * Decimal("1.21")).quantize(Decimal("1e-8"))
        signal = {
            "id": len(self.signals) + 1,
            "instrumentId": self.instrument_id,
            "interval": self.interval,
            "side": "BUY",
            "strength": "0.6",
            "barTime": iso(open_time),
            "barClosedAt": open_time + timedelta(minutes=5),
            "payload": {"sma": float(sma), "stop": str(stop), "target": str(target)},
            "createdAt": iso(self.clock.now),
        }
        self.signals.append(signal)
        self._poller(signal)

    def _poller(self, signal: dict) -> None:
        """SignalPlanPoller：先判陈旧，再判任务生效边界，然后建计划/订单/成交/持仓。"""
        bar_closed_at = signal["barClosedAt"]
        if (self.clock.now - bar_closed_at).total_seconds() > 300:
            signal["pollerSkip"] = "SIGNAL_STALE"
            return
        if self.enabled_at is None or bar_closed_at < self.enabled_at:
            signal["pollerSkip"] = "SIGNAL_BEFORE_TASK_ENABLED"
            return
        if self.plans:
            signal["pollerSkip"] = "DAILY_SIGNAL_LIMIT"
            return
        qty = Decimal("1.2755102")
        entry = self.candles[bar_closed_at - timedelta(minutes=5)]["close"]
        stop = Decimal(str(signal["payload"]["stop"]))
        target = Decimal(str(signal["payload"]["target"]))
        margin = (qty * entry / Decimal(2)).quantize(Decimal("1e-8"))
        self._fill_seq += 1
        order_public_id = f"order-{self._fill_seq}"
        plan = {
            "publicId": f"plan-{self._fill_seq}",
            "qty": format(qty, "f"),
            "orderPublicId": order_public_id,
            "entry": format(entry, "f"),
            "stop": format(stop, "f"),
            "target": format(target, "f"),
            "status": "FILLED",
            "executionMode": "AUTO",
            "executionNote": None,
        }
        order = {
            "publicId": order_public_id,
            "instrumentId": self.instrument_id,
            "side": "BUY",
            "quantity": format(qty, "f"),
            "price": format(entry, "f"),
            "status": "FILLED",
            "autoExecuted": True,
            "margin": format(margin, "f"),
            "signal": {
                "id": signal["id"],
                "side": signal["side"],
                "barTime": signal["barTime"],
            },
        }
        fill = {
            "id": self._fill_seq,
            "orderPublicId": order_public_id,
            "instrumentId": self.instrument_id,
            "side": "BUY",
            "quantity": format(qty, "f"),
            "price": format(entry, "f"),
            "fee": "0",
            "createdAt": iso(self.clock.now),
        }
        position = {
            "instrumentId": self.instrument_id,
            "quantity": format(qty, "f"),
            "avgPrice": format(entry, "f"),
            "side": "LONG",
            "leverage": 2,
            "margin": format(margin, "f"),
            "allocationPublicId": self.allocation_id,
        }
        if self.scenario_position_bucket is not None:
            position["allocationPublicId"] = self.scenario_position_bucket
        self.plans.append(plan)
        self.orders.append(order)
        self.fills.append(fill)
        self.positions.append(position)
        self.cash = self.cash - margin

    def _duplicate_fill(self) -> None:
        """反例：复投同一 bar 又落一条成交（未去重）。"""
        source = self.fills[0]
        self._fill_seq += 1
        duplicate = dict(source, id=self._fill_seq, createdAt=iso(self.clock.now))
        self.fills.append(duplicate)
        self.cash = self.cash - Decimal(source["price"]) * Decimal(source["quantity"]) / Decimal(2)

    def _checkpoint_items(self) -> list[dict]:
        latest = max(self.candles) if self.candles else None
        return [
            {
                "symbol": "BTCUSDT",
                "instrumentId": "BINANCE:SPOT:BTCUSDT",
                "interval": self.interval,
                "latestOpenTime": iso(latest) if latest else None,
                "missingBarsIn72h": 0,
                "lagSeconds": 0,
            }
        ]

    def checkpoint_for(self, symbol: str) -> list[dict]:
        if symbol == "BTCUSDT":
            return self._checkpoint_items()
        latest = max(self.candles) if self.candles else None
        return [
            {
                "symbol": symbol,
                "instrumentId": self.instrument_id,
                "interval": self.interval,
                "latestOpenTime": iso(latest) if latest else None,
                "missingBarsIn72h": 0,
                "lagSeconds": 0,
            }
        ]

    # —— HTTP 替身 ——

    def api_call(self, method: str, path: str, payload=None) -> tuple[int, object]:
        if path == "/api/v1/auth/register":
            return 201, {
                "accessToken": "token",
                "refreshToken": "refresh",
                "expiresIn": 3600,
            }
        if method == "POST" and path == "/api/v1/accounts":
            return 201, {
                "publicId": self.account_id,
                "category": "CRYPTO",
                "mode": "PAPER",
                "venue": "BINANCE",
                "cash": "10000",
            }
        if method == "POST" and path == "/api/v1/custom-indicators":
            return 201, {
                "publicId": "indicator-1",
                "status": "ACTIVE",
                "overlay": True,
                "warmup": 3,
                "lastError": None,
            }
        if method == "POST" and path == "/api/v1/strategies":
            self.strategy_id = "strategy-1"
            self.strategy_source = payload["sourceText"]
            return 201, {
                "publicId": self.strategy_id,
                "status": "ACTIVE",
                "latestVersion": {
                    "versionNo": 1,
                    "sourceText": self.strategy_source,
                },
            }
        if method == "POST" and path == "/api/v1/trade-tasks":
            return 201, {
                "publicId": self.task_id,
                "enabled": False,
                "status": "OFF",
                "ordersCount": 0,
                "allocationPublicId": None,
                "createdAt": iso(self.clock.now),
            }
        if method == "POST" and path == f"/api/v1/trade-tasks/{self.task_id}/enable":
            self.allocation_id = "bucket-1"
            self.enabled_at = self.clock.now + timedelta(seconds=1)
            if not self.scenario_keep_paused:
                self.subscription_status = "ACTIVE"
                self.subscription_execution = {
                    "mode": "PAPER",
                    "accountPublicId": self.account_id,
                    "qty": None,
                    "connectionPublicId": None,
                    "allocationPublicId": self.allocation_id,
                    "maxNotional": None,
                }
            return 200, {
                "ok": True,
                "task": {
                    "publicId": self.task_id,
                    "enabled": True,
                    "status": "RUNNING",
                    "allocationPublicId": self.allocation_id,
                    "updatedAt": iso(self.enabled_at),
                },
            }
        raise AssertionError(f"unexpected call {method} {path}")

    def api_get(self, path: str):
        parsed = urlparse(path)
        route, query = parsed.path, parse_qs(parsed.query)
        if route == f"/api/v1/accounts/{self.account_id}":
            return {"cash": format(self.cash, "f")}
        if route == "/api/v1/strategy-subscriptions":
            return {
                "items": [
                    {
                        "publicId": self.subscription_id,
                        "strategyPublicId": self.strategy_id,
                        "strategyName": "sma-cross",
                        "assetClass": "CRYPTO",
                        "instrumentId": self.instrument_id,
                        "interval": self.interval,
                        "status": self.subscription_status,
                        "execution": self.subscription_execution,
                        "createdAt": iso(self.clock.now),
                        "updatedAt": iso(self.clock.now),
                    }
                ]
            }
        if route == f"/api/v1/trade-tasks/{self.task_id}":
            return {
                "publicId": self.task_id,
                "status": "RUNNING",
                "enabled": True,
                "allocationPublicId": self.allocation_id,
                "ordersCount": len(self.orders),
                "allocatedAmount": "1000",
                "fees": "0",
                "createdAt": iso(self.clock.now),
            }
        if route == f"/api/v1/strategy-allocations/{self.allocation_id}/stats":
            used = Decimal("0")
            for position in self.positions:
                used += Decimal(position["quantity"]) * Decimal(position["avgPrice"])
            return {
                "publicId": self.allocation_id,
                "allocatedAmount": "1000",
                "usedAmount": format(used, "f"),
                "availableAmount": format(Decimal("1000") - used, "f"),
                "ordersCount": len(self.orders),
            }
        if route == "/api/v1/signals":
            items = []
            for signal in reversed(self.signals):
                items.append(
                    {
                        "id": signal["id"],
                        "strategyPublicId": self.strategy_id,
                        "bookPublicId": None,
                        "sourceName": "sma-cross",
                        "instrumentId": signal["instrumentId"],
                        "interval": signal["interval"],
                        "side": signal["side"],
                        "strength": signal["strength"],
                        "barTime": signal["barTime"],
                        "payload": signal["payload"],
                        "createdAt": signal["createdAt"],
                    }
                )
            return {"items": items[: int(query.get("limit", ["50"])[0])]}
        if route.startswith(f"/api/v1/trade-tasks/{self.task_id}/"):
            tab = route.rsplit("/", 1)[-1]
            mapping = {
                "signals": [
                    {
                        "id": signal["id"],
                        "instrumentId": signal["instrumentId"],
                        "interval": signal["interval"],
                        "side": signal["side"],
                        "strength": signal["strength"],
                        "barTime": signal["barTime"],
                        "stop": signal["payload"]["stop"],
                        "target": signal["payload"]["target"],
                        "reason": None,
                        "createdAt": signal["createdAt"],
                    }
                    for signal in reversed(self.signals)
                ],
                "plans": list(reversed(self.plans)),
                "orders": list(reversed(self.orders)),
                "fills": list(reversed(self.fills)),
                "positions": self.positions,
                "shadow-orders": [],
            }
            items = mapping[tab]
            return {"items": items, "page": 0, "size": 50, "total": len(items)}
        raise AssertionError(f"unexpected GET {path}")


class FakeApiClient:
    def __init__(self, base: str, timeout_sec: float = 30.0) -> None:
        self.backend = CURRENT_BACKEND
        self.base = base

    def register(self, email: str, password: str) -> tuple[int, dict]:
        return self.backend.api_call("POST", "/api/v1/auth/register", {})

    def call(self, method: str, path: str, payload=None) -> tuple[int, object]:
        return self.backend.api_call(method, path, payload)

    def get(self, path: str):
        return self.backend.api_get(path)

    def post(self, path: str, payload=None):
        return self.call("POST", path, payload)[1]


class FakeIngestClient:
    def __init__(self, base: str, secret: str, timeout_sec: float = 30.0) -> None:
        self.backend = CURRENT_BACKEND

    def checkpoints(self, symbols: list[str]) -> tuple[int, dict]:
        return 200, {"items": self.backend.checkpoint_for(symbols[0])}

    def candles(self, candles: list[dict]) -> tuple[int, dict]:
        changed, payload = self.backend.ingest(candles)
        return 200, payload


CURRENT_BACKEND: Backend | None = None


def main() -> int:
    global CURRENT_BACKEND
    scenario = os.environ.get("R3_4_SCENARIO", "").strip()
    module = load_module()
    real_now = datetime.now(timezone.utc)
    block = real_now.replace(second=0, microsecond=0)
    block = block - timedelta(minutes=block.minute % 5)
    clock = Clock(block + timedelta(seconds=60))
    backend = Backend(clock)
    if scenario:
        apply_scenario(backend, scenario)
    CURRENT_BACKEND = backend

    module.utc_now = clock.utc_now
    module.wait_until = clock.wait_until
    module.time = FakeTime(clock)
    module.ApiClient = FakeApiClient
    module.IngestClient = FakeIngestClient

    os.environ["TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET"] = "sim-secret"
    os.environ["API_BASE"] = "http://sim.local"
    os.environ.pop("JAVA_LOG_PATH", None)
    os.environ["WAIT_TIMEOUT_SEC"] = "5"

    with tempfile.TemporaryDirectory() as out_dir:
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            exit_code = module.main(["--skip-boundary-wait", "--out", out_dir])
        output = stdout.getvalue()
        evidence_files = list(Path(out_dir).glob("paper_lifecycle_*.json"))
        if not evidence_files:
            print("[FAIL] 未写出证据 JSON")
            print(output[-2000:])
            return 1
        evidence = json.loads(evidence_files[0].read_text(encoding="utf-8"))

    print(f"== 模拟运行摘要（scenario={scenario or 'baseline'}）==")
    print(f"exit_code={exit_code} checks={len(evidence['checks'])} "
          f"failed={sum(1 for c in evidence['checks'] if not c['ok'])}")
    print(f"stages={[(s['stage'], s['signals'], s['plans'], s['orders'], s['fills']) for s in evidence['stages']]}")
    print(f"objects.subscriptionPublicId={evidence['objects'].get('subscriptionPublicId')}")
    print(f"objects.rOpen={evidence['objects'].get('rOpen')}")
    print(f"subscription={json.dumps(evidence['subscription'], ensure_ascii=False)[:400]}")
    print(f"beforeRepost={json.dumps(evidence['repost']['beforeRepost'], ensure_ascii=False)}")
    print(f"afterRepost={json.dumps(evidence['repost']['afterRepost'], ensure_ascii=False)}")
    print(f"signalPayloads={json.dumps(evidence['signalPayloads'], ensure_ascii=False)}")
    failed = [c["name"] for c in evidence["checks"] if not c["ok"]]
    if failed:
        print("failed checks:", failed)
    ok = exit_code == 0 and not failed and evidence["ok"]
    print(f"RESULT: {'PASS' if ok else 'FAIL'}")
    if scenario:
        # 反例场景：期望非 0 退出且失败项命中场景对应的新增断言。
        # no-threshold-reset 会让 R 也产生信号，最早在 S 阶段的 signals=2 计数断言即暴露，
        # 因此接受两个等价入口：S 阶段计数（R 多出信号）或 R 段零信号断言。
        expected_fragments = EXPECTED_FAILURE[scenario]
        hit = any(
            fragment in name for fragment in expected_fragments for name in failed
        )
        print(
            f"NEGATIVE-CHECK: {'PASS' if (exit_code != 0 and hit) else 'FAIL'} "
            f"(expect failure containing any of {expected_fragments!r})"
        )
        return 0 if exit_code != 0 and hit else 1
    return 0 if ok else 1


def apply_scenario(backend: "Backend", scenario: str) -> None:
    """按场景注入缺陷：用于证明新增断言能抓住对应回归。"""
    if scenario == "no-threshold-reset":
        # R 不做阈值复位（close=111 继续在 SMA 上方）→ R 自身产生 BUY 信号，
        # 信号计数会在 S 阶段就超过 2，或 R 段断言失败。
        backend.scenario_reset_close = 111
    elif scenario == "repost-duplicate-fill":
        # 复投阶段重复成交：after 快照成交总量/条数变化，应命中复投前后成交总量比较。
        backend.scenario_duplicate_on_repost = True
    elif scenario == "subscription-stays-paused":
        backend.scenario_keep_paused = True
    elif scenario == "bucket-mismatch":
        # 持仓桶归属错误：应命中「持仓 allocationPublicId == 交易资金桶」。
        backend.scenario_position_bucket = "bucket-other"
    else:
        raise SystemExit(f"unknown scenario {scenario}")


EXPECTED_FAILURE = {
    "no-threshold-reset": ("R 阈值复位段", "S 信号已写入（signals=2）"),
    "repost-duplicate-fill": ("复投前后成交总量",),
    "subscription-stays-paused": ("开启后订阅为 ACTIVE",),
    "bucket-mismatch": ("持仓 allocationPublicId == 交易资金桶",),
}


if __name__ == "__main__":
    sys.exit(main())
