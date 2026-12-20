#!/usr/bin/env python3
"""R18-1 S7 独立运行入口：V66 未确认探测窗口（隔离栈）。

用法（由主会话在隔离栈上手工运行；默认证据 JSON 写到本脚本所在目录）：
    runtime/python/.venv/bin/python -B r18-1-main-v66-window-run.py [--out-dir <dir>]

做什么：
  * 按绝对路径加载 017 的 r17 探测模块（sys.modules["r17_ownership_probe"]），复用其 common /
    cleanup / 只读 SQL 与容器 ID 同步；
  * 按绝对路径加载同目录的 r18-1-v66-window-probe.py（sys.modules["r18_v66_window_probe"]），
    断言 SCENARIO == "S7" 后调用 mod.run(report, ctx)；
  * 统一捕获 EnvError / RunFailure / 其它异常进入 fatal，finally 调用 p.cleanup(report, ctx)，
    最终由 common.finish("r18-1-trade-scope-probe-s7", ...) 落盘并打印 RESULT。

不做什么：
  * 不启停任何进程或 systemd 单元，不构建、不安装依赖；
  * 不主动读取环境变量中的凭据并打印；脱敏交由 ProbeReport / sanitize_text / finish 完成；
  * S7 模块自带前置守卫（执行引擎必须停着、隔离栈健康、DSN 检查等），本入口不绕过也不重复实现。
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
R17_PATH = HERE.parent.parent / "017" / "evidence" / "r17-1-ownership-probe.py"
S7_PATH = HERE / "r18-1-v66-window-probe.py"
SCRIPT_NAME = "r18-1-main-v66-window-run"


def _load_module(module_name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载模块 {module_name}：{path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=SCRIPT_NAME + ".py",
        description="R18-1 S7 独立运行入口（V66 探测窗口；需隔离栈与已停止的执行引擎）",
    )
    parser.add_argument("--out-dir", default=str(HERE), help="证据 JSON 输出目录（默认脚本所在目录）")
    args = parser.parse_args(argv)

    p = _load_module("r17_ownership_probe", R17_PATH)
    common = p.common
    p._use_current_pg_container()

    report = common.ProbeReport()
    ctx: dict[str, Any] = {
        "strategies": {}, "trades": [], "cancelOrders": [], "closeUnowned": [],
        "disableClose": [], "disableOnly": [],
    }
    fatal: str | None = None
    try:
        mod = _load_module("r18_v66_window_probe", S7_PATH)
        if getattr(mod, "SCENARIO", None) != "S7":
            raise RuntimeError(f"S7 模块 SCENARIO 断言失败：{getattr(mod, 'SCENARIO', None)!r}")
        mod.run(report, ctx)
    except common.EnvError as exc:
        fatal = f"{type(exc).__name__}: {exc}"
        p.say(f"[FATAL] {common.sanitize_text(fatal)}")
    except p.RunFailure as exc:
        fatal = f"{type(exc).__name__}: {exc}"
        p.say(f"[FATAL] {common.sanitize_text(fatal)}")
    except Exception as exc:  # noqa: BLE001
        fatal = f"{type(exc).__name__}: {exc}"
        p.say(f"[FATAL] {common.sanitize_text(fatal)}")
    finally:
        try:
            p.cleanup(report, ctx)
        except Exception as exc:  # noqa: BLE001
            report.check("finally 清理", False, common.sanitize_text(f"{type(exc).__name__}: {exc}"[:300]))

    ctx.pop("api", None)
    ctx.pop("ing", None)
    ctx.pop("b0", None)
    return common.finish("r18-1-trade-scope-probe-s7", report, ctx, Path(args.out_dir), fatal)


if __name__ == "__main__":
    raise SystemExit(main())
