"""参数模型扩展（bool / enum / color + 双语文案 + MAX_PARAMS 64）的单元测试。

对应计划 P0：LuxAlgo SMC 的 52 项设置里有大量开关、下拉与颜色，我们的 META 之前只允许 int/float。
"""

from __future__ import annotations

import pytest

from tradepulse_runtime.chart_compute import (
    ChartError,
    _resolve_params,
    run_session,
    validate_source,
)

PARAM_SCRIPT = '''
META = {
    "schemaVersion": 2,
    "kind": "indicator",
    "name": "param demo",
    "overlay": False,
    "warmup": 1,
    "params": [
        {"key": "showLevels", "type": "bool", "default": False,
         "labels": {"zh": "显示水平线", "en": "Show levels"}},
        {"key": "style", "type": "enum", "options": ["Colored", "Monochrome"], "default": "Colored",
         "labels": {"zh": "样式", "en": "Style"},
         "optionLabels": {"Colored": {"zh": "彩色", "en": "Colored"},
                          "Monochrome": {"zh": "单色", "en": "Monochrome"}}},
        {"key": "bullColor", "type": "color", "default": "#00b883",
         "labels": {"zh": "多头颜色", "en": "Bullish color"}},
        {"key": "length", "type": "int", "default": 3, "min": 1, "max": 10},
    ],
    "series": [{"id": "v", "kind": "line", "visible": True, "color": "#FF0000", "width": 1}],
    "fills": [],
    "events": [],
    "capabilities": ["line"],
}

def init(params):
    return {"n": 0}

def step(ctx, state):
    params = ctx["params"]
    value = 1.0 if params["showLevels"] else 0.0
    if params["style"] == "Monochrome":
        value += 10.0
    state["n"] += 1
    ops = [{"op": "point", "layer": "v", "value": value, "segment": None}]
    return {"state": state, "ops": ops}
'''


def _bars(count: int = 2) -> list[dict[str, str]]:
    return [
        {
            "openTime": f"2026-01-01T00:0{i}:00Z",
            "closeTime": f"2026-01-01T00:0{i + 1}:00Z",
            "open": "100",
            "high": "101",
            "low": "99",
            "close": "100",
            "volume": "1",
        }
        for i in range(count)
    ]


def _meta() -> dict:
    result = validate_source(PARAM_SCRIPT)
    assert result["status"] == "OK", result.get("error")
    return result["meta"]


def test_meta_accepts_bool_enum_color_with_bilingual_labels() -> None:
    params = {p["key"]: p for p in _meta()["params"]}
    assert params["showLevels"]["type"] == "bool"
    assert params["showLevels"]["default"] is False
    assert params["showLevels"]["labels"] == {"zh": "显示水平线", "en": "Show levels"}
    assert params["style"]["options"] == ["Colored", "Monochrome"]
    assert params["style"]["optionLabels"]["Monochrome"] == {"zh": "单色", "en": "Monochrome"}
    assert params["bullColor"]["default"] == "#00B883"
    assert params["bullColor"]["labels"]["en"] == "Bullish color"
    # 数值参数的原有约束不受影响
    assert params["length"]["min"] == 1 and params["length"]["max"] == 10


@pytest.mark.parametrize(
    "params, needle",
    [
        ([{"key": "b", "type": "bool", "default": 1}], "must be a boolean"),
        ([{"key": "e", "type": "enum", "default": "A"}], "options must be a non-empty list"),
        ([{"key": "e", "type": "enum", "options": ["A"], "default": "B"}], "must be one of"),
        ([{"key": "e", "type": "enum", "options": ["A", "A"], "default": "A"}], "must be unique"),
        ([{"key": "c", "type": "color", "default": "red"}], "#RRGGBB"),
        ([{"key": "c", "type": "color", "default": "#FFF"}], "#RRGGBB"),
        ([{"key": "x", "type": "string", "default": "a"}], "type must be one of"),
        ([{"key": "b", "type": "bool", "default": True, "labels": "zh"}], "labels must be an object"),
    ],
)
def _source_with_params(params: list[dict]) -> str:
    meta = {
        "schemaVersion": 2,
        "kind": "indicator",
        "name": "param probe",
        "overlay": False,
        "warmup": 1,
        "params": params,
        "series": [{"id": "v", "kind": "line", "visible": True, "color": "#FF0000", "width": 1}],
        "fills": [],
        "events": [],
        "capabilities": ["line"],
    }
    return (
        "META = " + repr(meta) + "\n\n"
        "def init(params):\n    return {}\n\n"
        "def step(ctx, state):\n    return {\"state\": state, \"ops\": []}\n"
    )


@pytest.mark.parametrize(
    "params, needle",
    [
        ([{"key": "b", "type": "bool", "default": 1}], "must be a boolean"),
        ([{"key": "e", "type": "enum", "default": "A"}], "options must be a non-empty list"),
        ([{"key": "e", "type": "enum", "options": ["A"], "default": "B"}], "must be one of"),
        ([{"key": "e", "type": "enum", "options": ["A", "A"], "default": "A"}], "must be unique"),
        ([{"key": "c", "type": "color", "default": "red"}], "#RRGGBB"),
        ([{"key": "c", "type": "color", "default": "#FFF"}], "#RRGGBB"),
        ([{"key": "x", "type": "string", "default": "a"}], "type must be one of"),
        ([{"key": "b", "type": "bool", "default": True, "labels": "zh"}], "labels must be an object"),
    ],
)
def test_meta_rejects_bad_non_numeric_specs(params: list[dict], needle: str) -> None:
    result = validate_source(_source_with_params(params))
    assert result["status"] != "OK", result
    assert needle in (result["error"] or "")

def test_resolve_coerces_bool_enum_color() -> None:
    meta = _meta()
    resolved = _resolve_params(
        {"showLevels": True, "style": "Monochrome", "bullColor": "#abcdef", "length": 4}, meta
    )
    assert resolved == {
        "showLevels": True,
        "style": "Monochrome",
        "bullColor": "#ABCDEF",
        "length": 4,
    }
    # 未传的用默认值；bool 也接受 0/1
    defaults = _resolve_params(None, meta)
    assert defaults == {
        "showLevels": False,
        "style": "Colored",
        "bullColor": "#00B883",
        "length": 3,
    }
    assert _resolve_params({"showLevels": 1}, meta)["showLevels"] is True


@pytest.mark.parametrize(
    "params, needle",
    [
        ({"showLevels": "true"}, "must be a boolean"),
        ({"showLevels": 2}, "must be a boolean"),
        ({"style": "Colorful"}, "must be one of"),
        ({"style": 1}, "must be one of"),
        ({"bullColor": "green"}, "#RRGGBB"),
        ({"length": "3"}, "must be a number"),
    ],
)
def test_resolve_rejects_bad_values(params: dict, needle: str) -> None:
    with pytest.raises(ChartError) as excinfo:
        _resolve_params(params, _meta())
    assert needle in str(excinfo.value)


def test_run_session_uses_bool_and_enum_params() -> None:
    default = run_session(PARAM_SCRIPT, None, _bars())
    first = default["series"]["v"][0]["v"]
    assert first == "0" or first == 0.0 or float(first) == 0.0

    custom = run_session(PARAM_SCRIPT, {"showLevels": True, "style": "Monochrome"}, _bars())
    last = custom["series"]["v"][-1]["v"]
    assert float(last) == 11.0


def test_max_params_allows_96_but_not_97() -> None:
    def source(count: int) -> str:
        params = ", ".join(
            '{"key": "p%d", "type": "int", "default": 1}' % i for i in range(count)
        )
        return (
            'META = {"schemaVersion": 2, "kind": "indicator", "name": "many", "overlay": False,\n'
            '        "warmup": 0, "params": [' + params + '],\n'
            '        "series": [{"id": "v", "kind": "line", "visible": True, "color": "#FF0000", "width": 1}],\n'
            '        "fills": [], "events": [], "capabilities": ["line"]}\n'
            'def init(params):\n    return {}\n'
            'def step(ctx, state):\n'
            '    return {"state": state, "ops": [{"op": "point", "layer": "v", "value": 1.0, "segment": None}]}\n'
        )

    assert validate_source(source(96))["status"] == "OK"
    too_many = validate_source(source(97))
    assert too_many["status"] != "OK"
    assert "at most" in (too_many["error"] or "")


def test_timeframe_param_type_validates_and_passes_through() -> None:
    """timeframe 类型：空串表示跟随图表，非空必须是 15m / 1h / 1D 这类表达式。"""

    meta = {
        "schemaVersion": 2,
        "kind": "indicator",
        "name": "tf probe",
        "overlay": False,
        "warmup": 1,
        "params": [{"key": "htf", "type": "timeframe", "default": ""}],
        "series": [{"id": "v", "kind": "line", "visible": True, "color": "#FF0000", "width": 1}],
        "fills": [],
        "events": [],
        "capabilities": ["line"],
    }
    source = (
        "META = " + repr(meta) + "\n\n"
        "def init(params):\n    return {}\n\n"
        "def step(ctx, state):\n"
        "    return {\"state\": state, \"ops\": [{\"op\": \"point\", \"layer\": \"v\", \"value\": 1.0, \"segment\": None}]}\n"
    )
    result = validate_source(source)
    assert result["status"] == "OK", result
    spec = result["meta"]["params"][0]
    assert spec["type"] == "timeframe"
    assert spec["default"] == ""

    from tradepulse_runtime.chart_compute import _resolve_params

    assert _resolve_params({"htf": "15m"}, result["meta"])["htf"] == "15m"
    assert _resolve_params({"htf": "1D"}, result["meta"])["htf"] == "1D"
    assert _resolve_params({"htf": ""}, result["meta"])["htf"] == ""
    # 裸数字是合法 TV 周期（"15" = 15 分钟），这里只拒绝非法写法
    for bad in ("abc", "1.5h", "m", "1x"):
        with pytest.raises(ChartError):
            _resolve_params({"htf": bad}, result["meta"])

    bad_default = dict(meta)
    bad_default["params"] = [{"key": "htf", "type": "timeframe", "default": "soon"}]
    bad_source = (
        "META = " + repr(bad_default) + "\n\n"
        "def init(params):\n    return {}\n\n"
        "def step(ctx, state):\n"
        "    return {\"state\": state, \"ops\": [{\"op\": \"point\", \"layer\": \"v\", \"value\": 1.0, \"segment\": None}]}\n"
    )
    assert validate_source(bad_source)["status"] != "OK"


# ---------------------------------------------------------------------------
# TV 风格表单元数据：group / groupLabels / inline / tooltip / hidden


def _probe_source(params: list[dict]) -> str:
    meta = {
        "schemaVersion": 2,
        "kind": "indicator",
        "name": "form probe",
        "overlay": False,
        "warmup": 1,
        "params": params,
        "series": [{"id": "v", "kind": "line", "visible": True, "color": "#FF0000", "width": 1}],
        "fills": [],
        "events": [],
        "capabilities": ["line"],
    }
    return (
        "META = " + repr(meta) + "\n\n"
        "def init(params):\n    return {}\n\n"
        "def step(ctx, state):\n"
        "    return {\"state\": state, \"ops\": [{\"op\": \"point\", \"layer\": \"v\", \"value\": 1.0, \"segment\": None}]}\n"
    )


@pytest.mark.parametrize(
    "param_spec",
    [
        {"key": "b", "type": "bool", "default": True},
        {"key": "e", "type": "enum", "options": ["A", "B"], "default": "A"},
        {"key": "c", "type": "color", "default": "#112233"},
        {"key": "t", "type": "timeframe", "default": ""},
        {"key": "i", "type": "int", "default": 3, "min": 0, "max": 10},
        {"key": "f", "type": "float", "default": 0.5, "min": 0.0, "max": 1.0, "step": 0.1},
    ],
)
def test_form_metadata_validated_and_passed_through_for_every_type(param_spec: dict) -> None:
    """group/groupLabels/inline/tooltip/hidden 对全部参数类型校验并透传。"""
    spec = dict(
        param_spec,
        group="smart",
        groupLabels={"zh": "聪明钱", "en": "SMART MONEY CONCEPTS"},
        inline="ibull",
        tooltip={"zh": "提示文案", "en": "Tooltip text"},
        hidden=True,
    )
    result = validate_source(_probe_source([spec]))
    assert result["status"] == "OK", result
    out = result["meta"]["params"][0]
    assert out["group"] == "smart"
    assert out["groupLabels"] == {"zh": "聪明钱", "en": "SMART MONEY CONCEPTS"}
    assert out["inline"] == "ibull"
    assert out["tooltip"] == {"zh": "提示文案", "en": "Tooltip text"}
    assert out["hidden"] is True


def test_form_metadata_is_optional_and_back_compatible() -> None:
    """缺省这些字段的既有脚本完全不受影响，输出里也不出现这些键。"""
    result = validate_source(_probe_source([{"key": "n", "type": "int", "default": 1}]))
    assert result["status"] == "OK", result
    out = result["meta"]["params"][0]
    for field in ("group", "groupLabels", "inline", "tooltip", "hidden"):
        assert field not in out


def test_group_labels_and_tooltip_fall_back_per_language() -> None:
    """groupLabels/tooltip 缺省的语言回退：groupLabels 回退到 group id，tooltip 回退到另一语言。"""
    result = validate_source(
        _probe_source(
            [
                {
                    "key": "n",
                    "type": "int",
                    "default": 1,
                    "group": "smart",
                    "groupLabels": {"zh": "聪明钱"},
                    "tooltip": {"en": "Only English"},
                }
            ]
        )
    )
    assert result["status"] == "OK", result
    out = result["meta"]["params"][0]
    assert out["groupLabels"] == {"zh": "聪明钱", "en": "smart"}
    assert out["tooltip"] == {"zh": "Only English", "en": "Only English"}


@pytest.mark.parametrize(
    "extra, needle",
    [
        ({"group": ""}, "group must be a non-empty short string"),
        ({"group": 3}, "group must be a non-empty short string"),
        ({"group": "x" * 65}, "group must be a non-empty short string"),
        ({"groupLabels": "smart"}, "groupLabels must be an object"),
        ({"groupLabels": {"zh": 1}}, "groupLabels.zh must be a short string"),
        ({"groupLabels": {"en": ""}}, "groupLabels.en must be a short string"),
        ({"inline": ""}, "inline must be a non-empty short string"),
        ({"inline": []}, "inline must be a non-empty short string"),
        ({"tooltip": "text"}, "tooltip must be an object"),
        ({"tooltip": {"zh": 1}}, "tooltip.zh must be a short string"),
        ({"hidden": 1}, "hidden must be a boolean"),
        ({"hidden": "true"}, "hidden must be a boolean"),
    ],
)
def test_form_metadata_rejects_bad_values(extra: dict, needle: str) -> None:
    result = validate_source(_probe_source([dict({"key": "n", "type": "int", "default": 1}, **extra)]))
    assert result["status"] != "OK", (extra, result)
    assert needle in (result["error"] or "")
