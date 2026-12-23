"""R29 脚本/替身单元测试（无 PG、无外网）：

- ``scripts/e2e/deepcoin_fake_server.py`` 控制 API（默认关闭/仅回环/状态与行为注入）；
- ``scripts/e2e/ac7_acceptance_check.py --preflight`` 的真实配置/静态分析判定。
"""

from __future__ import annotations

from decimal import Decimal

import httpx
import pytest

from support import SCRIPTS_E2E, load_fake_deepcoin
from tradepulse_runtime.execution_engine import deepcoin
from tradepulse_runtime.execution_engine.deepcoin import (
    Accepted,
    DeepcoinClient,
    DeepcoinCredentials,
    Rejected,
    Unknown,
)

import ac7_acceptance_check as ac7  # type: ignore[import-not-found]

fake_mod = load_fake_deepcoin()
FakeDeepcoinServer = fake_mod.FakeDeepcoinServer

CREDS = DeepcoinCredentials("r20-test-key", "r20-test-secret-key", "r20-test-passphrase")


@pytest.fixture(autouse=True)
def _fast_throttle(monkeypatch):
    monkeypatch.setattr(deepcoin, "MIN_INTERVAL_SEC", 0.0)
    deepcoin.reset_throttle()
    yield
    deepcoin.reset_throttle()


def _client(server, *, timeout: float = 2.0) -> DeepcoinClient:
    return DeepcoinClient(
        httpx.Client(timeout=timeout),
        base_url=server.base_url,
        creds=CREDS,
    )


def _post_control(server, path: str, payload: dict) -> httpx.Response:
    return httpx.post(server.base_url + path, json=payload, timeout=2.0)


def _get_control(server, path: str) -> httpx.Response:
    return httpx.get(server.base_url + path, timeout=2.0)


def _order_payload(cl: str = "TPR29ORDER000000001", sz: str = "2") -> dict:
    return deepcoin.build_order_payload(
        "BINANCE:SWAP:BTC-USDT",
        "LONG",
        "OPEN",
        "MARKET",
        contracts=sz,
        cl_ord_id=cl,
    )


def _trigger_payload(cl: str, *, sz: str = "2", trigger: str = "90000") -> dict:
    return deepcoin.build_trigger_order_payload(
        "BTC-USDT-SWAP",
        "sell",
        "long",
        int(sz),
        trigger,
        client_order_id=cl,
        tick_sz="0.1",
    )


# ---------------------------------------------------------------------------
# 控制 API
# ---------------------------------------------------------------------------


def test_control_api_disabled_returns_404():
    with FakeDeepcoinServer() as server:
        response = _get_control(server, "/__control/state")
    assert response.status_code == 404


def test_control_api_enabled_state_and_config_endpoints():
    with FakeDeepcoinServer(control_api=True) as server:
        state = _get_control(server, "/__control/state")
        assert state.status_code == 200
        body = state.json()
        assert body["ok"] is True
        for key in (
            "orders",
            "triggerOrders",
            "triggerHistory",
            "fills",
            "positions",
            "balances",
            "requestsSeen",
        ):
            assert isinstance(body[key], list)

        resp = _post_control(
            server,
            "/__control/positions",
            {"positions": [{"instId": "BTC-USDT-SWAP", "posSide": "long", "pos": "1"}]},
        )
        assert resp.status_code == 200 and resp.json()["ok"] is True
        resp = _post_control(
            server,
            "/__control/balances",
            {"balances": [{"ccy": "USDT", "bal": "42", "availBal": "42", "equity": "42"}]},
        )
        assert resp.status_code == 200 and resp.json()["count"] == 1
        resp = _post_control(server, "/__control/leverage", {"leverage": 7})
        assert resp.status_code == 200 and resp.json()["leverage"] == "7"
        body = _get_control(server, "/__control/state").json()
        assert body["positions"][0]["pos"] == "1"
        assert body["balances"][0]["bal"] == "42"
        assert server.leverage["BTC-USDT-SWAP"]["lever"] == "7"
        assert body["requestsSeen"] == []


def test_control_api_order_behavior_scope_order_and_trigger():
    with FakeDeepcoinServer(control_api=True) as server:
        client = _client(server)
        resp = _post_control(
            server,
            "/__control/order-behavior",
            {"clOrdId": None, "behavior": "reject:44", "scope": "order"},
        )
        assert resp.status_code == 200
        result = client.place_order(_order_payload())
        assert isinstance(result, Rejected)
        assert result.code == "44"

        resp = _post_control(
            server,
            "/__control/order-behavior",
            {"clOrdId": None, "behavior": "accept", "scope": "order"},
        )
        assert resp.status_code == 200
        accepted = client.place_order(_order_payload("TPR29ORDER000000002"))
        assert isinstance(accepted, Accepted)

        resp = _post_control(
            server,
            "/__control/order-behavior",
            {
                "clOrdId": "TPP0000007S001",
                "behavior": "reject:31",
                "scope": "trigger",
            },
        )
        assert resp.status_code == 200
        trigger = client.place_trigger_order(
            _trigger_payload("TPP0000007S001")
        )
        assert isinstance(trigger, Rejected) and trigger.code == "31"

        resp = _post_control(
            server,
            "/__control/order-behavior",
            {"clOrdId": None, "behavior": "http500", "scope": "trigger"},
        )
        assert resp.status_code == 200
        trigger500 = client.place_trigger_order(
            _trigger_payload("TPP0000007S002")
        )
        assert isinstance(trigger500, Unknown)
        assert trigger500.reason == "HTTP_500"

        resp = _post_control(
            server,
            "/__control/order-behavior",
            {"clOrdId": None, "behavior": "accept", "scope": "trigger"},
        )
        assert resp.status_code == 200


def test_control_api_fill_tick_cancel_trigger_echo_and_reset():
    with FakeDeepcoinServer(control_api=True) as server:
        client = _client(server)
        accepted = client.place_order(_order_payload("TPR29ORDER000000003", sz="2"))
        assert isinstance(accepted, Accepted)
        resp = _post_control(
            server,
            "/__control/fill-order",
            {
                "clOrdId": "TPR29ORDER000000003",
                "contracts": 1,
                "px": "101000",
                "fee": "0.0303",
                "feeCcy": "USDT",
            },
        )
        assert resp.status_code == 200 and resp.json()["ok"] is True
        state = _get_control(server, "/__control/state").json()
        assert len(state["fills"]) == 1
        assert state["fills"][0]["fillPx"] == "101000"
        assert state["orders"][0]["state"] == "partially_filled"

        trigger = client.place_trigger_order(
            _trigger_payload("TPP0000007S001", sz="2", trigger="90000")
        )
        assert isinstance(trigger, Accepted)
        tick = _post_control(
            server,
            "/__control/tick",
            {"last": "90000", "instId": "BTC-USDT-SWAP", "contracts": 1},
        )
        assert tick.status_code == 200
        triggered = tick.json()["triggered"]
        assert len(triggered) == 1
        state = _get_control(server, "/__control/state").json()
        assert state["triggerOrders"] == []
        assert len(state["triggerHistory"]) == 1
        assert state["triggerHistory"][0]["triggerTime"] != "0"

        # 第二个触发单外部撤销
        trigger2 = client.place_trigger_order(
            _trigger_payload("TPP0000007T001", sz="1", trigger="110000")
        )
        assert isinstance(trigger2, Accepted)
        cancel = _post_control(
            server,
            "/__control/cancel-trigger-order",
            {"ordId": trigger2.venue_order_id},
        )
        assert cancel.status_code == 200 and cancel.json()["cancelled"] is True
        state = _get_control(server, "/__control/state").json()
        assert any(row["ordId"] == trigger2.venue_order_id for row in state["triggerHistory"])

        # 回显开关
        resp = _post_control(
            server, "/__control/echo-client-order-id", {"enabled": False}
        )
        assert resp.status_code == 200
        trigger3 = client.place_trigger_order(
            _trigger_payload("TPP0000007S003", sz="1", trigger="95000")
        )
        assert isinstance(trigger3, Accepted)
        state = _get_control(server, "/__control/state").json()
        row3 = next(
            row for row in state["triggerOrders"] if row["ordId"] == trigger3.venue_order_id
        )
        assert "clOrdId" not in row3

        # 控制请求不进入 requestsSeen
        assert all(
            not str(item["path"]).startswith("/__control/")
            for item in state["requestsSeen"]
        )

        reset = _post_control(server, "/__control/reset", {})
        assert reset.status_code == 200
        state = _get_control(server, "/__control/state").json()
        assert state["orders"] == []
        assert state["fills"] == []
        assert state["triggerOrders"] == []
        assert state["triggerHistory"] == []
        assert state["requestsSeen"] == []
        assert state["positions"] == []
        # reset 后行为恢复 accept
        client2 = _client(server)
        assert isinstance(
            client2.place_order(_order_payload("TPR29ORDER000000004")), Accepted
        )


def test_control_api_requires_loopback_host():
    with pytest.raises(ValueError):
        FakeDeepcoinServer(host="0.0.0.0", control_api=True)
    assert fake_mod.main(["--control-api", "--host", "0.0.0.0"]) == 2
    assert fake_mod._host_is_loopback("127.0.0.1") is True
    assert fake_mod._host_is_loopback("::1") is True
    assert fake_mod._host_is_loopback("localhost") is True
    assert fake_mod._host_is_loopback("10.0.0.1") is False


# ---------------------------------------------------------------------------
# ac7 --preflight
# ---------------------------------------------------------------------------


def _set_required_env(monkeypatch) -> None:
    for name in ac7.REQUIRED_ENV_NAMES:
        value = "dummy-value"
        if name == "TRADEPULSE_DEEPCOIN_BASE_URL":
            value = "http://127.0.0.1:9999"
        elif name == "TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED":
            value = "false"
        monkeypatch.setenv(name, value)
    # F-89：TRADEPULSE_ALLOW_MAINNET 未设置即 FAIL；基线显式设为合法 false。
    monkeypatch.setenv("TRADEPULSE_ALLOW_MAINNET", "false")
    for name in (
        "TRADEPULSE_PROTECTION_SCAN_ARMED",
        "TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED",
        "TRADEPULSE_LIVE_TRADING",
        "TRADEPULSE_EXCHANGE_ALLOW_MAINNET",
        "TRADEPULSE_LADDER_ALLOW_BOOK_LIVE",
    ):
        monkeypatch.delenv(name, raising=False)


def test_preflight_disarmed_passes_and_never_prints_secret(capsys, monkeypatch):
    _set_required_env(monkeypatch)
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 0
    assert "[PASS] write_path.disarmed_by_design" in out
    assert "[PASS] network.none" in out
    assert "internal_token_empty: false" in out
    assert "credentials_env_present=true" in out
    assert "loopback=true" in out
    assert "dummy-value" not in out
    assert "127.0.0.1" not in out


def test_preflight_real_switch_on_fails_disarmed_check(capsys, monkeypatch):
    _set_required_env(monkeypatch)
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true")
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] write_path.disarmed_by_design" in out
    assert "[FAIL] armed.expect_disarmed" in out


@pytest.mark.parametrize(
    "name",
    [
        "TRADEPULSE_PROTECTION_SCAN_ARMED",
        "TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED",
        "TRADEPULSE_ALLOW_MAINNET",
    ],
)
def test_preflight_protection_or_mainnet_switch_on_fails_disarmed(
    capsys, monkeypatch, name
):
    _set_required_env(monkeypatch)
    monkeypatch.setenv(name, "true")
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] write_path.disarmed_by_design" in out


def test_preflight_reads_yaml_defaults_and_parses_protection_keys(
    capsys, monkeypatch, tmp_path
):
    _set_required_env(monkeypatch)
    yml = tmp_path / "application.yml"
    yml.write_text(
        """
tradepulse:
  deepcoin:
    real-submit-armed: ${TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED:true}
    read-timeout-ms: 5000
  protection:
    default-fallback-mode: FULL_CLOSE
    max-retries: 3
    scan-armed: ${TRADEPULSE_PROTECTION_SCAN_ARMED:true}
    auto-fallback-armed: ${TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED:false}
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(ac7, "APPLICATION_YML_PATH", yml)
    values = ac7.read_application_yaml_defaults(yml)
    assert values["tradepulse.deepcoin.real-submit-armed"] == "true"
    assert values["tradepulse.protection.default-fallback-mode"] == "FULL_CLOSE"
    assert values["tradepulse.protection.max-retries"] == "3"
    assert values["tradepulse.protection.scan-armed"] == "true"
    assert values["tradepulse.protection.auto-fallback-armed"] == "false"
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] write_path.disarmed_by_design" in out
    assert "yaml_default=true" in out
    assert "default-fallback-mode=FULL_CLOSE" in out
    assert "max-retries=3" in out


def test_preflight_network_none_comes_from_static_source_analysis(
    capsys, monkeypatch, tmp_path
):
    _set_required_env(monkeypatch)
    assert ac7.analyze_network_imports("import json\nimport os\n") == []
    assert ac7.analyze_network_imports("import socket\n") == ["socket"]
    assert ac7.analyze_network_imports(
        "from urllib.parse import urlparse\nimport httpx\n"
    ) == ["httpx", "urllib.parse"]
    fake_source = tmp_path / "fake_ac7.py"
    fake_source.write_text("import socket\n", encoding="utf-8")
    monkeypatch.setattr(ac7, "SCRIPT_SOURCE_PATH", fake_source)
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] network.none" in out
    assert "socket" in out


def test_preflight_internal_token_empty_reports_boolean_only(capsys, monkeypatch):
    _set_required_env(monkeypatch)
    monkeypatch.delenv("TRADEPULSE_INTERNAL_TOKEN", raising=False)
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1  # required env missing -> env row fails
    assert "internal_token_empty: true" in out
    assert "[FAIL] env.TRADEPULSE_INTERNAL_TOKEN" in out


# ---------------------------------------------------------------------------
# R30 F-88 / F-89 / F-83 / F-90 预检与文案
# ---------------------------------------------------------------------------


def test_preflight_live_trading_unset_defaults_off(capsys, monkeypatch):
    _set_required_env(monkeypatch)
    monkeypatch.delenv("TRADEPULSE_LIVE_TRADING", raising=False)
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 0
    assert "[PASS] write_path.disarmed_by_design" in out
    assert "live_trading=false" in out


@pytest.mark.parametrize("value", ["1", "true", "TRUE"])
def test_preflight_live_trading_on_fails_disarmed(capsys, monkeypatch, value):
    _set_required_env(monkeypatch)
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", value)
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] write_path.disarmed_by_design" in out
    assert "live_trading=true" in out


def test_preflight_live_trading_invalid_value_fails_without_echo(
    capsys, monkeypatch
):
    _set_required_env(monkeypatch)
    monkeypatch.setenv("TRADEPULSE_LIVE_TRADING", "enabled-maybe-marker")
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] config.switch_values" in out
    assert "TRADEPULSE_LIVE_TRADING" in out
    assert "enabled-maybe-marker" not in out


@pytest.mark.parametrize(
    "name",
    ["TRADEPULSE_EXCHANGE_ALLOW_MAINNET", "TRADEPULSE_LADDER_ALLOW_BOOK_LIVE"],
)
def test_preflight_java_live_switches_on_fail_disarmed(capsys, monkeypatch, name):
    _set_required_env(monkeypatch)
    monkeypatch.setenv(name, "true")
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] write_path.disarmed_by_design" in out


def test_preflight_yaml_exchange_and_ladder_defaults_true_fail_disarmed(
    capsys, monkeypatch, tmp_path
):
    _set_required_env(monkeypatch)
    yml = tmp_path / "application.yml"
    yml.write_text(
        "tradepulse:\n"
        "  exchange:\n"
        "    allow-mainnet: true\n"
        "  ladder:\n"
        "    allow-book-live: true\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(ac7, "APPLICATION_YML_PATH", yml)
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] write_path.disarmed_by_design" in out
    assert "exchange_allow_mainnet=true" in out
    assert "ladder_allow_book_live=true" in out


def test_preflight_invalid_existing_switch_value_fails_without_echo(
    capsys, monkeypatch
):
    _set_required_env(monkeypatch)
    monkeypatch.setenv("TRADEPULSE_PROTECTION_SCAN_ARMED", "armed-marker")
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] config.switch_values" in out
    assert "TRADEPULSE_PROTECTION_SCAN_ARMED" in out
    assert "armed-marker" not in out


def test_preflight_missing_application_yml_fails_closed(
    capsys, monkeypatch, tmp_path
):
    _set_required_env(monkeypatch)
    missing = tmp_path / "secret-path-marker" / "application.yml"
    monkeypatch.setattr(ac7, "APPLICATION_YML_PATH", missing)
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] config.application_yml.readable" in out
    assert "FileNotFoundError" in out
    assert "secret-path-marker" not in out


def test_preflight_application_yml_unexpected_exception_fails_closed_without_leak(
    capsys, monkeypatch
):
    _set_required_env(monkeypatch)

    def boom(path=None):
        raise RuntimeError("leaked-secret-value /sensitive/path/application.yml")

    monkeypatch.setattr(ac7, "read_application_yaml_defaults", boom)
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] config.application_yml.readable" in out
    assert "RuntimeError" in out
    assert "leaked-secret-value" not in out
    assert "/sensitive/path" not in out


def test_preflight_source_read_oserror_fails_closed(
    capsys, monkeypatch, tmp_path
):
    _set_required_env(monkeypatch)
    missing = tmp_path / "missing-source-marker.py"
    monkeypatch.setattr(ac7, "SCRIPT_SOURCE_PATH", missing)
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] network.none" in out
    assert "FileNotFoundError" in out
    assert "missing-source-marker" not in out


def test_preflight_unexpected_exception_fails_closed_without_leak(
    capsys, monkeypatch
):
    _set_required_env(monkeypatch)

    def boom(name):
        raise RuntimeError("unexpected-secret-marker /sensitive/path")

    monkeypatch.setattr(ac7, "_env_set", boom)
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] preflight.fail_closed" in out
    assert "RuntimeError" in out
    assert "unexpected-secret-marker" not in out
    assert "/sensitive/path" not in out


def test_preflight_allow_mainnet_unset_fails(capsys, monkeypatch):
    _set_required_env(monkeypatch)
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] config.allow_mainnet_valid" in out
    assert "unset or empty" in out


@pytest.mark.parametrize("value", ["maybe-mainnet-marker", "yes", "True", "False"])
def test_preflight_allow_mainnet_invalid_fails_without_echo(
    capsys, monkeypatch, value
):
    _set_required_env(monkeypatch)
    monkeypatch.setenv("TRADEPULSE_ALLOW_MAINNET", value)
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] config.allow_mainnet_valid" in out
    assert "invalid boolean" in out
    assert value not in out


@pytest.mark.parametrize("value", ["false", "0"])
def test_preflight_allow_mainnet_valid_false_passes(capsys, monkeypatch, value):
    _set_required_env(monkeypatch)
    monkeypatch.setenv("TRADEPULSE_ALLOW_MAINNET", value)
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 0
    assert "[PASS] config.allow_mainnet_valid" in out
    assert "[PASS] write_path.disarmed_by_design" in out


def test_preflight_allow_mainnet_true_armed_send_allowed(capsys, monkeypatch):
    _set_required_env(monkeypatch)
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true")
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_BASE_URL", "https://api.deepcoin.com")
    monkeypatch.setenv("TRADEPULSE_ALLOW_MAINNET", "true")
    rc = ac7.run_preflight("armed")
    out = capsys.readouterr().out
    assert rc == 0
    assert "[PASS] write_path.send_allowed" in out
    assert "[PASS] config.allow_mainnet_valid" in out
    assert "api.deepcoin.com" not in out


@pytest.mark.parametrize(
    "switch",
    ["TRADEPULSE_PROTECTION_SCAN_ARMED", "TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED"],
)
def test_preflight_protection_switch_without_main_switch_fails(
    capsys, monkeypatch, switch
):
    _set_required_env(monkeypatch)
    monkeypatch.setenv(switch, "true")
    rc = ac7.run_preflight("disarmed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] protection.switch_requires_main_switch" in out


def test_preflight_protection_switch_with_main_switch_passes(capsys, monkeypatch):
    _set_required_env(monkeypatch)
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true")
    monkeypatch.setenv("TRADEPULSE_PROTECTION_SCAN_ARMED", "true")
    rc = ac7.run_preflight("armed")
    out = capsys.readouterr().out
    assert rc == 0
    assert "[PASS] protection.switch_requires_main_switch" in out
    assert "[PASS] write_path.send_allowed" in out


def test_preflight_protection_switch_non_loopback_without_mainnet_fails(
    capsys, monkeypatch
):
    _set_required_env(monkeypatch)
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true")
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_BASE_URL", "https://example.invalid")
    monkeypatch.setenv("TRADEPULSE_ALLOW_MAINNET", "false")
    monkeypatch.setenv("TRADEPULSE_PROTECTION_SCAN_ARMED", "true")
    rc = ac7.run_preflight("armed")
    out = capsys.readouterr().out
    assert rc == 1
    assert "[FAIL] protection.switch_requires_main_switch" in out
    assert "send_allowed_would_be=false" in out
    assert "skipped_not_armed=1" in out
    assert "example.invalid" not in out


def test_preflight_protection_switch_loopback_without_mainnet_passes(
    capsys, monkeypatch
):
    _set_required_env(monkeypatch)
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true")
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_BASE_URL", "http://127.0.0.1:9999")
    monkeypatch.setenv("TRADEPULSE_ALLOW_MAINNET", "false")
    monkeypatch.setenv("TRADEPULSE_PROTECTION_SCAN_ARMED", "true")
    rc = ac7.run_preflight("armed")
    out = capsys.readouterr().out
    assert rc == 0
    assert "[PASS] protection.switch_requires_main_switch" in out
    assert "send_allowed_would_be=true" in out


def test_preflight_protection_switch_non_loopback_with_mainnet_passes(
    capsys, monkeypatch
):
    _set_required_env(monkeypatch)
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true")
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_BASE_URL", "https://example.invalid")
    monkeypatch.setenv("TRADEPULSE_ALLOW_MAINNET", "true")
    monkeypatch.setenv("TRADEPULSE_PROTECTION_SCAN_ARMED", "true")
    rc = ac7.run_preflight("armed")
    out = capsys.readouterr().out
    assert rc == 0
    assert "[PASS] protection.switch_requires_main_switch" in out
    assert "send_allowed_would_be=true" in out
    assert "example.invalid" not in out


def test_plan_text_has_v71_v72_minimal_privileges_and_correct_table_name(capsys):
    assert ac7.main(["--plan"]) == 0
    out = capsys.readouterr().out
    assert "V71+V72" in out
    assert "V71；" not in out
    assert "protection_protections" not in out
    assert "position_protections" in out
    assert "position_protections 仅 SELECT, UPDATE" in out
    assert "四表无 DELETE" in out


def test_deepcoin_trigger_payload_docstring_marks_clordid_unverified():
    doc = deepcoin.build_trigger_order_payload.__doc__ or ""
    assert "CCXT 字段 + clOrdId" in doc
    assert "真实交易所是否接受未验证" in doc
    assert "恰为" not in doc
