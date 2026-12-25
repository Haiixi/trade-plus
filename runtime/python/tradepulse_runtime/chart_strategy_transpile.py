"""Pine v5 strategy 子集 → 图表策略脚本（META + init/step）。

AC-06 的目标：把 ``docs/references/strategy/超级趋势特殊形态策略.txt`` 这类**完整原稿**
自动转成图表可执行的策略脚本，而不是只支持 sma/ema 交叉。支持范围（超集即拒绝）：

- 头部 ``//@version=5``、``strategy(...)``、``input.float/int/bool(...)``；
- ``var <type> name = <init>`` 声明（跨 bar 状态）、``name = <expr>`` 每根赋值、
  ``name := <expr>`` 重赋值、``name += <expr>`` 累加；
- ``if / else if / else`` 缩进块（可嵌套）；
- 历史引用 ``x[n]``（OHLC 与脚本变量；n 可为常量折叠后的表达式）；
- ``na(x)``、``nz(x[, y])``、``math.abs/min/max``、``ta.atr/highest/lowest/sma``、
  算术/比较/``and or not``/三元；
- ``plot(...)``（含 ``style_linebr``、``color.rgb/new``、``display.none``）、
  ``fill(a, b, color=)``、``plotshape(...)``（→ 图表事件）、``alertcondition``（忽略）、
  ``strategy.entry/close``（不重复产出事件：本脚本的事件全部由 plotshape 覆盖，
  与手写移植的映射一致）。

数值语义与手写移植保持一致：``na`` 用 ``None``；算术遇 ``na`` 得 ``na``，比较遇 ``na``
得 ``false``，布尔上下文把 ``na`` 当 ``false``；``ta.atr`` 用 Wilder/RMA（前 9 根 na，
第 10 根取前十个 TR 的均值，之后 ``(tr + 9*prev)/10``）；``ta.sma`` 是含当前 bar 的简单均值。

超出子集时抛 ``TranspileError``（带源行），绝不静默降级。
"""

from __future__ import annotations

import re
from typing import Any

from tradepulse_runtime.indicator_transpile import _Parser, TranspileError, _tokenize_line

MAX_LINES = 20000
MAX_SOURCE_BYTES = 256 * 1024
MAX_HISTORY_DEPTH = 512
MAX_PARAMS = 8
MAX_SERIES = 8
MAX_FILLS = 4
MAX_EVENTS = 12

_BAR_SERIES = {"open", "high", "low", "close", "volume", "hl2", "hlc3", "ohlc4"}
_DERIVED_SERIES = {"hl2", "hlc3", "ohlc4"}
_VAR_TYPES = {"float", "int", "bool", "string"}
_NAMED_COLORS = {
    "color.red": "#FF5252",
    "color.green": "#4CAF50",
    "color.blue": "#2157F3",
    "color.white": "#FFFFFF",
    "color.black": "#000000",
    "color.yellow": "#F0B90B",
    "color.orange": "#FF9800",
    "color.gray": "#808080",
    "color.aqua": "#00BCD4",
    "color.fuchsia": "#E040FB",
    "color.lime": "#00E676",
    "color.maroon": "#880E4F",
    "color.navy": "#1A237E",
    "color.olive": "#827717",
    "color.purple": "#9C27B0",
    "color.silver": "#B0BEC5",
    "color.teal": "#009688",
}
_MARKER_SHAPES = {
    "shape.labelup": "labelUp",
    "shape.labeldown": "labelDown",
    "shape.arrowup": "labelUp",
    "shape.arrowdown": "labelDown",
    "shape.circle": "labelUp",
    "shape.xcross": "labelDown",
}
_MARKER_SIZES = {
    "size.tiny": "tiny",
    "size.small": "small",
    "size.normal": "medium",
    "size.large": "large",
    "size.auto": "small",
}
_BELOW_LOCATIONS = {"location.belowbar", "location.bottom", "location.absolute"}
_EVENT_KINDS = {
    "反转买进": "reversalUp",
    "反转卖出": "reversalDown",
    "开多": "openLong",
    "开空": "openShort",
    "平多": "closeLong",
    "平空": "closeShort",
}


class _Block:
    __slots__ = ("kind", "cond", "body", "orelse", "line")

    def __init__(self, kind: str, cond: Any, line: int):
        self.kind = kind
        self.cond = cond
        self.body: list[Any] = []
        self.orelse: list[Any] | None = None
        self.line = line


def _strip_comment(text: str) -> str:
    in_str = False
    quote = ""
    i = 0
    while i < len(text):
        ch = text[i]
        if in_str:
            if ch == quote:
                in_str = False
        elif ch in ("'", '"'):
            in_str = True
            quote = ch
        elif ch == "/" and text.startswith("//", i):
            return text[:i]
        i += 1
    return text


def _paren_depth(text: str) -> int:
    depth = 0
    in_str = False
    quote = ""
    for ch in text:
        if in_str:
            if ch == quote:
                in_str = False
            continue
        if ch in ("'", '"'):
            in_str = True
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
    return depth


class PineStrategyTranspiler:
    def __init__(self, source: str):
        self.source = source
        self.warnings: list[str] = []
        self.params: list[dict[str, Any]] = []
        self.param_keys: dict[str, str] = {}  # 赋值目标 → 参数 key（同名）
        self.var_decls: dict[str, dict[str, Any]] = {}
        self.locals: set[str] = set()
        self.history_depth: dict[str, int] = {}
        self.constants: dict[str, float] = {}
        self.plots: list[dict[str, Any]] = []
        self.plot_refs: dict[str, dict[str, Any]] = {}
        self.fills: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []
        self.atr_lengths: list[int] = []
        self.overlay = True
        self.title = "Pine strategy"
        self._stmts: list[str] = []
        self._temps = 0
        self._current_target: str | None = None
        self._blocks: list[_Block] = []

    # ------------------------------------------------------------------
    # 行 → 语句树

    def _logical_lines(self) -> list[tuple[int, str, int]]:
        raw = self.source.splitlines()
        if len(raw) > MAX_LINES:
            raise TranspileError("too many lines (max 20000)")
        out: list[tuple[int, str, int]] = []
        buf = ""
        buf_line = 0
        for idx, raw_line in enumerate(raw, start=1):
            text = _strip_comment(raw_line).rstrip()
            if not text.strip():
                continue
            if not buf:
                buf_line = idx
                buf = text
            else:
                buf = buf + " " + text.strip()
            if _paren_depth(buf) > 0:
                continue
            out.append((buf_line, buf, len(buf) - len(buf.lstrip())))
            buf = ""
        if buf:
            if _paren_depth(buf) > 0:
                raise TranspileError("unterminated statement", buf_line)
            out.append((buf_line, buf, len(buf) - len(buf.lstrip())))
        return out

    def parse(self) -> _Block:
        lines = self._logical_lines()
        if not lines:
            raise TranspileError("sourceText must not be empty")
        base_indent = min(indent for _l, _t, indent in lines)
        root = _Block("root", None, lines[0][0])
        # 栈元素 = (开块行的缩进, 该块)。语句归属于「缩进比开块行更深」的最内层块。
        stack: list[tuple[int, _Block]] = [(base_indent - 1, root)]
        for lineno, text, indent in lines:
            popped: _Block | None = None
            while len(stack) > 1 and indent <= stack[-1][0]:
                popped = stack.pop()[1]
            if len(stack) == 1 and indent < base_indent:
                raise TranspileError("unexpected indentation", lineno)
            parent = stack[-1][1]
            stripped = text.strip()
            if stripped.startswith("else"):
                rest = stripped[4:].strip()
                # else 挂在同级刚结束的 if 上（含 else-if 链）
                attach = popped if popped is not None and popped.kind == "if" and popped.orelse is None else None
                if attach is None and parent.body and isinstance(parent.body[-1], _Block):
                    candidate = parent.body[-1]
                    if candidate.kind == "if" and candidate.orelse is None:
                        attach = candidate
                if attach is None:
                    raise TranspileError("else without a matching if", lineno)
                if rest:
                    if not rest.startswith("if "):
                        raise TranspileError("else must be a block or 'else if'", lineno)
                    child = _Block("if", self._parse_expr(rest[3:].strip(), lineno), lineno)
                    attach.orelse = [child]
                    stack.append((indent, child))
                else:
                    holder = _Block("else", None, lineno)
                    attach.orelse = [holder]
                    stack.append((indent, holder))
                continue
            if stripped.startswith("if "):
                child = _Block("if", self._parse_expr(stripped[3:].strip(), lineno), lineno)
                parent.body.append(child)
                stack.append((indent, child))
                continue
            stmt = self._parse_statement(stripped, lineno)
            if stmt is not None:
                parent.body.append(stmt)
        return root

    def _parse_expr(self, text: str, lineno: int):
        if not text:
            raise TranspileError("empty expression", lineno)
        tokens, positions = _tokenize_line(text, lineno)
        if not tokens:
            raise TranspileError("empty expression", lineno)
        parser = _Parser(tokens, lineno, positions)
        expr = parser.expr()
        if not parser.at_end():
            raise TranspileError(f"unexpected trailing tokens: {parser.peek()[1]!r}", lineno)
        return expr

    def _split_statement(self, text: str, lineno: int, marker: str) -> tuple[list, list]:
        tokens, positions = _tokenize_line(text, lineno)
        return tokens, positions

    def _parse_statement(self, text: str, lineno: int):
        tokens, positions = _tokenize_line(text, lineno)
        if not tokens:
            return None
        head = tokens[0][1]
        if text.startswith("//@"):
            return None
        # var / varip
        if head in ("var", "varip"):
            if len(tokens) < 4 or tokens[1][0] != "id" or tokens[2][0] != "id":
                raise TranspileError("malformed var declaration", lineno)
            type_name = tokens[1][1]
            if type_name not in _VAR_TYPES:
                raise TranspileError(f"var type {type_name!r} is outside the subset", lineno)
            name = tokens[2][1]
            if tokens[3] != ("op", "="):
                raise TranspileError("var declaration requires '='", lineno)
            body = text.split("=", 1)[1].strip()
            expr = self._parse_expr(body, lineno)
            if name in self.var_decls:
                raise TranspileError(f"duplicate var declaration {name}", lineno)
            self.var_decls[name] = {"type": type_name, "init": expr, "varip": head == "varip"}
            return ("var", name, expr, lineno)
        # 普通赋值（含 plot 赋值）
        if tokens[0][0] == "id" and len(tokens) > 1 and tokens[1] == ("op", "="):
            target = head
            body = text.split("=", 1)[1].strip()
            expr = self._parse_expr(body, lineno)
            if expr[0] == "call" and expr[1] in ("plot", "plotshape", "plotchar"):
                return ("plot_assign", target, expr, lineno)
            return ("assign", target, expr, lineno)
        # :=
        if tokens[0][0] == "id" and len(tokens) > 1 and tokens[1] == ("op", ":="):
            target = head
            expr = self._parse_expr(text.replace(":=", "", 1).split(target, 1)[1].strip(), lineno)
            # Pine 允许对普通脚本变量在 bar 内重赋值（不一定是 var）
            return ("reassign", target, expr, lineno)
        # += / -=
        if (
            len(tokens) > 2
            and tokens[0][0] == "id"
            and tokens[1][0] == "op"
            and tokens[1][1] in "+-"
            and tokens[2] == ("op", "=")
        ):
            target = head
            op = tokens[1][1]
            expr = self._parse_expr(text.replace("=", "", 1).split(op, 1)[1].strip(), lineno)
            if target not in self.var_decls:
                raise TranspileError(f"{target} is accumulated but never declared with var", lineno)
            return ("aug", target, op, expr, lineno)
        # 头部 / 绘图 / 策略调用
        if head in ("strategy", "indicator"):
            _, args, named = self._call_args(tokens)
            if head == "strategy":
                title = _literal_value(named.get("title")) if "title" in named else None
                if isinstance(title, str):
                    self.title = title
                overlay = _literal_value(named.get("overlay")) if "overlay" in named else None
                if isinstance(overlay, bool):
                    self.overlay = overlay
            return None
        if head in ("plot", "plotshape", "plotchar", "fill", "alertcondition"):
            _, args, named = self._call_args(tokens)
            return ("plotcall", head, args, named, lineno)
        if head.startswith("strategy."):
            return ("strategycall", head, lineno)
        raise TranspileError(f"statement {head!r} is outside the strategy subset", lineno)

    def _call_args(self, tokens):
        parser = _Parser(tokens, 1)
        parser.pos = 1
        parser.expect_op("(")
        args, named = parser.call_args()
        if not parser.at_end():
            raise TranspileError("unexpected trailing tokens in call", 1)
        return tokens[0][1], args, named

    # ------------------------------------------------------------------
    # 静态收集：参数 / 图元 / var

    def collect(self, block: _Block) -> None:
        for stmt in block.body:
            if isinstance(stmt, _Block):
                if stmt.kind == "if" and stmt is not None:
                    pass
                self.collect(stmt)
                for sub in stmt.orelse or []:
                    self.collect(sub)
                continue
            kind = stmt[0]
            if kind == "assign":
                _, target, expr, lineno = stmt
                if _contains_input_call(expr):
                    self._register_param(target, expr, lineno)
                elif expr[0] == "num":
                    self.constants[target] = expr[1]
                self.locals.add(target)
            elif kind == "plot_assign":
                _, target, expr, lineno = stmt
                self._register_plot(target, expr, lineno)
            elif kind == "plotcall":
                _, head, args, named, lineno = stmt
                if head == "plot":
                    self._register_plot(None, ("call", "plot", args, named), lineno)
                elif head in ("plotshape", "plotchar"):
                    self._register_plotshape(args, named, lineno)
                elif head == "fill":
                    self._register_fill(args, named, lineno)
        if len(self.params) > MAX_PARAMS:
            raise TranspileError(f"at most {MAX_PARAMS} input parameters are supported")
        if len(self.plots) > MAX_SERIES:
            raise TranspileError(f"at most {MAX_SERIES} plot outputs are supported")
        if len(self.fills) > MAX_FILLS:
            raise TranspileError(f"at most {MAX_FILLS} fills are supported")
        if len(self.events) > MAX_EVENTS:
            raise TranspileError(f"at most {MAX_EVENTS} events are supported")

    def _register_param(self, target: str, expr, lineno: int) -> None:
        node = _find_input_call(expr)
        if node is None:
            raise TranspileError("input() must be assigned to a variable", lineno)
        _, name, args, named = node
        default = _literal_value(args[0]) if args else 0
        if name.endswith(".int"):
            ptype = "int"
        elif name.endswith(".bool"):
            ptype = "bool"
        elif name.endswith(".string"):
            raise TranspileError("input.string is outside the strategy subset", lineno)
        else:
            ptype = "float"
        if isinstance(default, bool):
            ptype = "bool"
        if ptype == "bool":
            default = bool(default)
        elif ptype == "int":
            default = int(default) if isinstance(default, (int, float)) else 0
        else:
            default = float(default) if isinstance(default, (int, float)) else 0.0
        spec: dict[str, Any] = {"key": target, "type": ptype, "default": default}
        for opt in ("min", "max", "step"):
            if opt in named:
                value = _literal_value(named[opt])
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    spec[opt] = float(value) if ptype == "float" else int(value)
        self.params.append(spec)
        self.param_keys[target] = target
        self.locals.add(target)

    def _register_plot(self, target: str | None, expr, lineno: int) -> None:
        _, _name, args, named = expr
        if not args:
            raise TranspileError("plot() requires a series argument", lineno)
        title = _literal_value(named.get("title")) if "title" in named else None
        if title is None and len(args) > 1:
            title = _literal_value(args[1])
        title = str(title) if title is not None else (target or f"plot{len(self.plots) + 1}")
        display = _literal_value(named.get("display")) if "display" in named else None
        visible = not (isinstance(display, str) and display == "display.none")
        color = _style_color(named.get("color")) or "#7A6FF0"
        width_value = _literal_value(named.get("linewidth")) if "linewidth" in named else 1
        width = int(width_value) if isinstance(width_value, (int, float)) and not isinstance(width_value, bool) else 1
        plot_id = f"p{len(self.plots) + 1}"
        plot = {
            "id": plot_id,
            "title": title,
            "visible": visible,
            "color": color,
            "width": max(1, min(width, 4)),
            "expr": args[0],
            "line": lineno,
            "target": target,
        }
        self.plots.append(plot)
        if target:
            self.plot_refs[target] = plot

    def _register_fill(self, args, named, lineno: int) -> None:
        if len(args) < 2:
            raise TranspileError("fill(a, b) requires two plot references", lineno)
        a = _plot_ref(args[0], self.plot_refs)
        b = _plot_ref(args[1], self.plot_refs)
        if a is None or b is None:
            raise TranspileError("fill() arguments must reference plot outputs", lineno)
        color_node = named.get("color")
        color = _style_color(color_node) or "#7A6FF0"
        self.fills.append(
            {
                "id": f"f{len(self.fills) + 1}",
                "a": a,
                "b": b,
                "gapPolicy": "intersection",
                "style": {"color": color, "opacity": _fill_opacity(color_node)},
            }
        )

    def _register_plotshape(self, args, named, lineno: int) -> None:
        if not args:
            raise TranspileError("plotshape() requires a condition", lineno)
        title = _literal_value(named.get("title")) if "title" in named else None
        title = str(title) if title is not None else f"shape{len(self.events) + 1}"
        kind = _EVENT_KINDS.get(title) or _fallback_kind(len(self.events))
        text = _literal_value(named.get("text")) if "text" in named else None
        style = _literal_value(named.get("style")) if "style" in named else "shape.labelup"
        location = _literal_value(named.get("location")) if "location" in named else "location.abovebar"
        color = _style_color(named.get("color")) or "#4CAF50"
        text_color = _style_color(named.get("textcolor")) or "#FFFFFF"
        size_key = _literal_value(named.get("size")) if "size" in named else "size.small"
        marker = {
            "position": "belowBar" if location in _BELOW_LOCATIONS else "aboveBar",
            "shape": _MARKER_SHAPES.get(style, "labelUp"),
            "text": _truncate(str(text) if text is not None else "", 8),
            "color": color,
            "textColor": text_color,
            "size": _MARKER_SIZES.get(size_key, "small"),
        }
        self.events.append({"kind": kind, "title": _truncate(title, 64), "marker": marker,
                            "expr": args[0], "line": lineno})

    # ------------------------------------------------------------------
    # 表达式发射

    def _temp(self, prefix: str = "t") -> str:
        self._temps += 1
        return f"{prefix}{self._temps}"

    def _emit(self, line: str, indent: int) -> None:
        self._stmts.append("    " * indent + line)

    def _emit_expr(self, node, lineno: int, indent: int) -> str:
        kind = node[0]
        if kind == "num":
            return repr(node[1])
        if kind == "str":
            return repr(node[1])
        if kind == "id":
            return self._emit_id(node[1], lineno, indent)
        if kind == "un":
            operand = self._emit_expr(node[2], lineno, indent)
            tmp = self._temp()
            if node[1] == "neg":
                self._emit(f"{tmp} = (None if {operand} is None else -{operand})", indent)
            else:
                self._emit(f"{tmp} = (not _b({operand}))", indent)
            return tmp
        if kind == "bin":
            return self._emit_bin(node, lineno, indent)
        if kind == "ternary":
            cond = self._emit_expr(node[1], lineno, indent)
            a = self._emit_expr(node[2], lineno, indent)
            b = self._emit_expr(node[3], lineno, indent)
            tmp = self._temp()
            self._emit(f"{tmp} = ({a} if _b({cond}) else {b})", indent)
            return tmp
        if kind == "index":
            return self._emit_index(node, lineno, indent)
        if kind == "call":
            return self._emit_call(node, lineno, indent)
        raise TranspileError(f"unsupported expression node {kind}", lineno)

    def _emit_id(self, name: str, lineno: int, indent: int) -> str:
        if name == "true":
            return "True"
        if name == "false":
            return "False"
        if name == "na":
            return "None"
        if name in _BAR_SERIES:
            return self._bar_value(name, lineno, indent)
        if name in self.var_decls:
            if self.var_decls[name].get("varip"):
                # varip：同根 bar 内延续、收盘时重置（宿主只在预览间注入 __varip）
                return f's["__varip"]["{name}"]'
            return f's["{name}"]'
        if name in self.locals:
            return f"v_{name}"
        raise TranspileError(f"unknown identifier {name!r}", lineno)

    def _bar_value(self, name: str, lineno: int, indent: int) -> str:
        tmp = self._temp("b")
        if name in ("open", "high", "low", "close", "volume"):
            self._emit(f'{tmp} = float(ctx["bar"]["{name}"])', indent)
            return tmp
        self._emit(f'{tmp} = _field(ctx["bar"], "{name}")', indent)
        return tmp

    def _emit_bin(self, node, lineno: int, indent: int) -> str:
        op = node[1]
        left = self._emit_expr(node[2], lineno, indent)
        right = self._emit_expr(node[3], lineno, indent)
        tmp = self._temp()
        if op in ("+", "-", "*", "/", "%"):
            self._emit(
                f"{tmp} = (None if {left} is None or {right} is None else {left} {op} {right})",
                indent,
            )
            return tmp
        if op in ("==", "!=", "<", "<=", ">", ">="):
            # 字面量不做 None 判断（否则生成 `1 is not None` 这类无效比较）
            left_lit = node[2][0] in ("num", "str")
            right_lit = node[3][0] in ("num", "str")
            if left_lit and right_lit:
                expr = f"({left} {op} {right})"
            elif left_lit:
                expr = f"({right} is not None and {right} {op} {left})"
            elif right_lit:
                expr = f"({left} is not None and {left} {op} {right})"
            else:
                expr = f"({left} is not None and {right} is not None and {left} {op} {right})"
            self._emit(f"{tmp} = {expr}", indent)
            return tmp
        if op == "and":
            self._emit(f"{tmp} = (_b({left}) and _b({right}))", indent)
            return tmp
        if op == "or":
            self._emit(f"{tmp} = (_b({left}) or _b({right}))", indent)
            return tmp
        raise TranspileError(f"operator {op!r} is outside the subset", lineno)

    def _emit_index(self, node, lineno: int, indent: int) -> str:
        base, index = node[1], node[2]
        if base[0] != "id":
            raise TranspileError("only named series can be indexed", lineno)
        name = base[1]
        depth = _const_int(index, self.constants)
        if depth is not None:
            if depth < 1:
                raise TranspileError("historical index must be >= 1", lineno)
            if name in _BAR_SERIES:
                tmp = self._temp("h")
                self._emit(f'{tmp} = _bar_ago(ctx, {depth}, "{name}")', indent)
                return tmp
            if name in self.var_decls or name in self.locals:
                self._history_require(name, depth)
                tmp = self._temp("h")
                self._emit(f'{tmp} = _h_get(s["h_{name}"], {depth})', indent)
                return tmp
            raise TranspileError(f"cannot index {name!r}", lineno)
        idx = self._emit_expr(index, lineno, indent)
        if name in _BAR_SERIES:
            tmp = self._temp("h")
            self._emit(f'{tmp} = _bar_at(ctx, {idx}, "{name}")', indent)
            return tmp
        if name in self.var_decls or name in self.locals:
            # 脚本变量的动态历史下标无法证明深度（历史缓冲有上限），明确拒绝而不是静默截断
            raise TranspileError(
                f"dynamic history index on script variable {name!r} is outside the subset "
                "(use a constant index or a bar series)",
                lineno,
            )
        raise TranspileError(f"cannot index {name!r}", lineno)

    def _history_require(self, name: str, depth: int) -> None:
        depth = max(1, min(int(depth), MAX_HISTORY_DEPTH))
        self.history_depth[name] = max(self.history_depth.get(name, 0), depth)

    def _emit_call(self, node, lineno: int, indent: int) -> str:
        _, name, args, named = node
        if name.startswith("input"):
            key = self._current_target
            if key is None or key not in self.param_keys:
                raise TranspileError("input() must be assigned to a variable", lineno)
            return f'p["{key}"]'
        if name == "na":
            if len(args) != 1:
                raise TranspileError("na(x) requires one argument", lineno)
            operand = self._emit_expr(args[0], lineno, indent)
            tmp = self._temp()
            self._emit(f"{tmp} = ({operand} is None)", indent)
            return tmp
        if name in ("nz", "fixnan"):
            if len(args) not in (1, 2):
                raise TranspileError("nz(x[, y]) requires one or two arguments", lineno)
            operand = self._emit_expr(args[0], lineno, indent)
            default = self._emit_expr(args[1], lineno, indent) if len(args) > 1 else "0"
            tmp = self._temp()
            self._emit(f"{tmp} = ({default} if {operand} is None else {operand})", indent)
            return tmp
        if name in ("math.abs", "abs"):
            operand = self._emit_expr(args[0], lineno, indent) if args else "None"
            tmp = self._temp()
            self._emit(f"{tmp} = (None if {operand} is None else abs({operand}))", indent)
            return tmp
        if name in ("math.min", "math.max"):
            if len(args) != 2:
                raise TranspileError(f"{name} requires two arguments", lineno)
            a = self._emit_expr(args[0], lineno, indent)
            b = self._emit_expr(args[1], lineno, indent)
            fn = "min" if name == "math.min" else "max"
            tmp = self._temp()
            self._emit(f"{tmp} = (None if {a} is None or {b} is None else {fn}({a}, {b}))", indent)
            return tmp
        if name in ("ta.atr", "ta.highest", "ta.lowest", "ta.sma"):
            return self._emit_ta(name, args, lineno, indent)
        if name.startswith(("request.", "strategy.", "label.", "table.", "box.", "input.")):
            raise TranspileError(f"{name} is outside the strategy subset", lineno)
        raise TranspileError(f"unsupported function {name}", lineno)

    def _emit_ta(self, name: str, args, lineno: int, indent: int) -> str:
        if name == "ta.atr":
            if len(args) != 1:
                raise TranspileError("ta.atr(length) requires one argument", lineno)
            length = self._const_length(args[0], lineno)
            call_id = len(self.atr_lengths)
            self.atr_lengths.append(length)
            tmp = self._temp("atr")
            self._emit(f"{tmp} = _atr_step(ctx, s, {call_id}, {length})", indent)
            return tmp
        if len(args) < 2:
            raise TranspileError(f"{name} requires two arguments", lineno)
        length = self._const_length(args[1], lineno)
        values = self._series_values(args[0], length, lineno, indent)
        tmp = self._temp("ta")
        if name == "ta.highest":
            self._emit(f"{tmp} = _highest({values}, {length})", indent)
        elif name == "ta.lowest":
            self._emit(f"{tmp} = _lowest({values}, {length})", indent)
        else:
            self._emit(f"{tmp} = _sma({values}, {length})", indent)
        return tmp

    def _series_values(self, node, length: int, lineno: int, indent: int) -> str:
        """ta.* 第一个参数 → 含当前 bar 的最近 length 个值。"""
        if node[0] == "id" and node[1] in _BAR_SERIES:
            tmp = self._temp("w")
            self._emit(f'{tmp} = _window(ctx, "{node[1]}", {length})', indent)
            return tmp
        if node[0] == "id" and (node[1] in self.var_decls or node[1] in self.locals):
            name = node[1]
            current = f's["{name}"]' if name in self.var_decls else f"v_{name}"
            self._history_require(name, length)
            tmp = self._temp("w")
            self._emit(f'{tmp} = _tail(([{current}] + s["h_{name}"]), {length})', indent)
            return tmp
        raise TranspileError("ta.* series argument must be a bar series or a plain variable", lineno)

    def _const_length(self, node, lineno: int) -> int:
        value = _const_int(node, self.constants)
        if value is None or value < 1:
            raise TranspileError("ta.* length must be a positive integer (or a constant expression)", lineno)
        if value > 5000:
            raise TranspileError("ta.* length exceeds 5000", lineno)
        return value

    # ------------------------------------------------------------------
    # 语句发射

    def _emit_block(self, block: _Block, indent: int) -> None:
        if block.kind in ("root", "else"):
            for stmt in block.body:
                self._emit_stmt(stmt, indent)
            if block.kind == "else" and not block.body:
                self._emit("pass", indent)
            return
        cond = self._emit_expr(block.cond, block.line, indent)
        self._emit(f"if _b({cond}):", indent)
        before = len(self._stmts)
        for stmt in block.body:
            self._emit_stmt(stmt, indent + 1)
        if len(self._stmts) == before:
            self._emit("pass", indent + 1)
        if block.orelse is not None:
            first = block.orelse[0]
            if isinstance(first, _Block) and first.kind == "if":
                self._emit("else:", indent)
                self._emit_block(first, indent + 1)
            else:
                self._emit("else:", indent)
                if not block.orelse:
                    self._emit("pass", indent + 1)
                for stmt in block.orelse:
                    self._emit_stmt(stmt, indent + 1)

    def _emit_stmt(self, stmt, indent: int) -> None:
        if isinstance(stmt, _Block):
            self._emit_block(stmt, indent)
            return
        kind = stmt[0]
        if kind == "var":
            return
        if kind == "assign":
            _, target, expr, lineno = stmt
            previous = self._current_target
            self._current_target = target
            try:
                value = self._emit_expr(expr, lineno, indent)
            finally:
                self._current_target = previous
            self._emit(f"v_{target} = {value}", indent)
            return
        if kind == "reassign":
            _, target, expr, lineno = stmt
            value = self._emit_expr(expr, lineno, indent)
            if target in self.var_decls:
                target_key = (
                    f's["__varip"]["{target}"]'
                    if self.var_decls[target].get("varip")
                    else f's["{target}"]'
                )
                self._emit(f"{target_key} = {value}", indent)
            else:
                self._emit(f"v_{target} = {value}", indent)
            return
        if kind == "aug":
            _, target, op, expr, lineno = stmt
            value = self._emit_expr(expr, lineno, indent)
            self._emit(
                f's["{target}"] = (None if s["{target}"] is None or {value} is None '
                f'else s["{target}"] {op} {value})',
                indent,
            )
            return
        if kind in ("plot_assign", "plotcall", "strategycall"):
            return
        raise TranspileError(f"unsupported statement {kind}", None)

    # ------------------------------------------------------------------
    # 组装

    def compile(self) -> dict[str, Any]:
        root = self.parse()
        self.collect(root)
        if not self.plots:
            raise TranspileError("no plot() outputs found — a strategy needs at least one plot")
        body = self._build_body(root)
        source = self._assemble(body)
        meta = {
            "schemaVersion": 2,
            "kind": "strategy",
            "name": _truncate(self.title, 64),
            "overlay": self.overlay,
            "warmup": self._warmup(),
            "params": self.params,
            "series": [
                {
                    "id": p["id"],
                    "kind": "line",
                    "title": _truncate(p["title"], 64),
                    "visible": p["visible"],
                    "color": p["color"],
                    "width": p["width"],
                }
                for p in self.plots
            ],
            "fills": self.fills,
            "events": [{"kind": e["kind"], "title": e["title"], "marker": e["marker"]} for e in self.events],
            "capabilities": ["line", "segments", "fillBetween", "marker"],
        }
        return {"sourceText": source, "meta": meta, "warnings": self.warnings}

    def _warmup(self) -> int:
        depths = [120, *self.history_depth.values(), *self.atr_lengths]
        return int(min(5000, max(120, max(depths) + 60)))

    def _build_body(self, root: _Block) -> str:
        self._stmts = []
        indent = 1
        self._emit("s = {}", indent)
        self._emit("for _k, _v in state.items():", indent)
        self._emit("    s[_k] = list(_v) if isinstance(_v, list) else _v", indent + 1)
        self._emit('p = ctx["params"]', indent)
        self._emit(
            's["__varip"] = dict(s.get("__varip") or {})', indent
        )
        varip_defaults = {
            name: decl for name, decl in self.var_decls.items() if decl.get("varip")
        }
        if varip_defaults:
            default_src = "{" + ", ".join(
                f'"{name}": {_py_literal(_const_default(decl["init"]))}'
                for name, decl in varip_defaults.items()
            ) + "}"
            # varip 在**每根新 bar** 开始时重置（含实时 bar 的第一帧），同一根 bar 的多轮
            # 修订之间延续：用 bar 的 openTime 作为「同一根」的判据。
            self._emit('if s.get("__varipBar") != ctx["bar"]["openTime"]:', indent)
            self._emit(f's["__varip"] = {default_src}', indent + 1)
            self._emit('s["__varipBar"] = ctx["bar"]["openTime"]', indent + 1)
        self._emit("ops = []", indent)
        for name in sorted(self.locals):
            self._emit(f"v_{name} = None", indent)
        self._emit_block(root, indent)
        # 序列点（用最终值，与 Pine 的 bar 末求值一致）
        for plot in self.plots:
            value = self._emit_expr(plot["expr"], plot["line"], indent)
            self._emit(
                f'ops.append({{"op": "point", "layer": "{plot["id"]}", "value": {value}, '
                f'"segment": _seg(s, "{plot["id"]}", {value})}})',
                indent,
            )
        # 事件（声明顺序 = META 顺序）
        for event in self.events:
            cond = self._emit_expr(event["expr"], event["line"], indent)
            self._emit(f"if _b({cond}):", indent)
            self._emit(f'ops.append({{"op": "event", "kind": "{event["kind"]}"}})', indent + 1)
        # 历史推进：bar 末的最终值
        for name, depth in sorted(self.history_depth.items()):
            current = f's["{name}"]' if name in self.var_decls else f"v_{name}"
            self._emit(f's["h_{name}"] = ([{current}] + s["h_{name}"])[:{depth}]', indent)
        self._emit('return {"state": s, "ops": ops}', indent)
        return "\n".join(self._stmts)

    def _assemble(self, body: str) -> str:
        meta = {
            "schemaVersion": 2,
            "kind": "strategy",
            "name": _truncate(self.title, 64),
            "overlay": self.overlay,
            "warmup": self._warmup(),
            "params": self.params,
            "series": [
                {
                    "id": p["id"],
                    "kind": "line",
                    "title": _truncate(p["title"], 64),
                    "visible": p["visible"],
                    "color": p["color"],
                    "width": p["width"],
                }
                for p in self.plots
            ],
            "fills": self.fills,
            "events": [{"kind": e["kind"], "title": e["title"], "marker": e["marker"]} for e in self.events],
            "capabilities": ["line", "segments", "fillBetween", "marker"],
        }
        init_lines: list[str] = []
        varip_defaults_init = {
            name: _py_literal(_const_default(decl["init"]))
            for name, decl in self.var_decls.items()
            if decl.get("varip")
        }
        if varip_defaults_init:
            init_lines.append(
                '        "__varip": {'
                + ", ".join(f'"{k}": {v}' for k, v in varip_defaults_init.items())
                + "},"
            )
            init_lines.append('        "__varipBar": None,')
        for name, decl in self.var_decls.items():
            if decl.get("varip"):
                continue
            init_lines.append(f'        "{name}": {_py_literal(_const_default(decl["init"]))},')
        for name in self.locals:
            init_lines.append(f'        "v_{name}": None,')
        for name in sorted(self.history_depth):
            init_lines.append(f'        "h_{name}": [],')
        for call_id in range(len(self.atr_lengths)):
            init_lines.append(f'        "atr_{call_id}_seed": [],')
            init_lines.append(f'        "atr_{call_id}_prev": None,')
        for plot in self.plots:
            init_lines.append(f'        "seg_{plot["id"]}": 0,')
            init_lines.append(f'        "open_{plot["id"]}": False,')
        if not init_lines:
            init_lines.append("        ")
        parts = [
            "META = " + _py_literal(meta),
            "",
            "def init(params):",
            "    return {",
            *init_lines,
            "    }",
            "",
            "def step(ctx, state):",
            _HELPER_SOURCE.rstrip("\n"),
            body,
            "",
        ]
        return "\n".join(parts)


_HELPER_SOURCE = '''    def _b(x):
        return bool(x) if x is not None else False

    def _h_get(seq, n):
        return seq[n - 1] if len(seq) >= n else None

    def _prev_var(seq, n):
        try:
            n = int(n)
        except (TypeError, ValueError):
            return None
        if n <= 0 or len(seq) < n:
            return None
        return seq[n - 1]

    def _tail(seq, n):
        return list(seq[:n]) if seq is not None else []

    def _sma(seq, n):
        return None if len(seq) < n else sum(seq) / n

    def _highest(seq, n):
        return None if len(seq) < n else max(seq)

    def _lowest(seq, n):
        return None if len(seq) < n else min(seq)

    def _field(bar, name):
        if name == "hl2":
            return (float(bar["high"]) + float(bar["low"])) / 2
        if name == "hlc3":
            return (float(bar["high"]) + float(bar["low"]) + float(bar["close"])) / 3
        return (float(bar["open"]) + float(bar["high"]) + float(bar["low"]) + float(bar["close"])) / 4

    def _bar_ago(ctx, n, name):
        bars = ctx["bars"]
        n = int(n)
        if n < 0 or len(bars) <= n:
            return None
        bar = bars[-1 - n]
        if name in ("open", "high", "low", "close", "volume"):
            return float(bar[name])
        return _field(bar, name)

    def _bar_at(ctx, n, name):
        try:
            n = int(n)
        except (TypeError, ValueError):
            return None
        return _bar_ago(ctx, n, name)

    def _window(ctx, name, n):
        bars = ctx["bars"]
        if len(bars) < n:
            return []
        out = []
        for bar in bars[-n:]:
            if name in ("open", "high", "low", "close", "volume"):
                out.append(float(bar[name]))
            else:
                out.append(_field(bar, name))
        return out

    def _atr_step(ctx, s, call_id, n):
        bars = ctx["bars"]
        bar = ctx["bar"]
        high = float(bar["high"])
        low = float(bar["low"])
        prev_atr = s["atr_" + str(call_id) + "_prev"]
        seed = s["atr_" + str(call_id) + "_seed"]
        if len(bars) >= 2:
            prev_close = float(bars[-2]["close"])
            tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        else:
            tr = high - low
        atr = None
        if prev_atr is None:
            seed.append(tr)
            if len(seed) == n:
                atr = sum(seed) / n
                seed = []
        else:
            atr = (tr + (n - 1) * prev_atr) / n
        s["atr_" + str(call_id) + "_seed"] = seed
        s["atr_" + str(call_id) + "_prev"] = atr
        return atr

    def _seg(s, layer, value):
        key = "seg_" + layer
        open_key = "open_" + layer
        if value is None:
            s[open_key] = False
            return None
        if not s.get(open_key, False):
            s[key] = int(s.get(key, 0)) + 1
            s[open_key] = True
        return str(s[key])
'''


# ----------------------------------------------------------------------
# AST / 字面量工具


def _literal_value(node) -> Any:
    if node is None:
        return None
    if node[0] == "num":
        return node[1]
    if node[0] == "str":
        return node[1]
    if node[0] == "id":
        if node[1] == "true":
            return True
        if node[1] == "false":
            return False
        if node[1] == "na":
            return None
        if node[1] in _NAMED_COLORS:
            return node[1]
        if node[1] in ("display.none", "display.all", "display.data_window", "display.price_scale"):
            return node[1]
        if node[1].startswith(("shape.", "location.", "size.", "plot.style_", "line.style_")):
            return node[1]
    if node[0] == "call" and node[1] in ("color.rgb", "color.new"):
        return _color_text(node)
    return None


def _color_text(node) -> str | None:
    _, name, args, _named = node
    if name == "color.new":
        return _color_text(args[0]) if args else None
    if name == "color.rgb":
        if len(args) < 3:
            return None
        values = [_literal_value(a) for a in args[:3]]
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
            return None
        return "#{:02X}{:02X}{:02X}".format(*(max(0, min(255, int(v))) for v in values))
    return None


def _style_color(node) -> str | None:
    if node is None:
        return None
    if node[0] == "id" and node[1] in _NAMED_COLORS:
        return _NAMED_COLORS[node[1]]
    if node[0] == "call":
        return _color_text(node)
    return None


def _fill_opacity(node) -> float:
    if node is None or node[0] != "call" or node[1] != "color.new":
        return 0.1
    args = node[2]
    if len(args) < 2:
        return 0.1
    value = _literal_value(args[1])
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return round(max(0.0, min(1.0, 1 - float(value) / 100.0)), 4)
    return 0.1


def _plot_ref(node, refs: dict[str, dict[str, Any]]) -> str | None:
    if node is None or node[0] != "id":
        return None
    plot = refs.get(node[1])
    return plot["id"] if plot else None


def _contains_input_call(expr) -> bool:
    return _find_input_call(expr) is not None


def _find_input_call(node):
    if not isinstance(node, tuple) or not node:
        return None
    if node[0] == "call":
        if node[1] == "input" or str(node[1]).startswith("input."):
            return node
        for arg in node[2]:
            found = _find_input_call(arg)
            if found is not None:
                return found
        for arg in node[3].values():
            found = _find_input_call(arg)
            if found is not None:
                return found
        return None
    for child in node[1:]:
        if isinstance(child, tuple):
            found = _find_input_call(child)
            if found is not None:
                return found
    return None


def _const_int(node, constants: dict[str, float] | None = None) -> int | None:
    if node is None:
        return None
    if node[0] == "num":
        value = node[1]
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        return None
    if node[0] == "id" and constants and node[1] in constants:
        value = constants[node[1]]
        return int(value) if float(value).is_integer() else None
    if node[0] == "bin" and node[1] in ("+", "-", "*"):
        left = _const_int(node[2], constants)
        right = _const_int(node[3], constants)
        if left is None or right is None:
            return None
        if node[1] == "+":
            return left + right
        if node[1] == "-":
            return left - right
        return left * right
    return None


def _const_default(node) -> Any:
    if node is None:
        return None
    if node[0] == "num":
        return node[1]
    if node[0] == "id":
        if node[1] in ("true", "false"):
            return node[1] == "true"
        if node[1] == "na":
            return None
    return None


def _fallback_kind(index: int) -> str:
    return f"event{index + 1}"


def _py_literal(value: Any) -> str:
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(_py_literal(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_py_literal(k)}: {_py_literal(v)}" for k, v in value.items()) + "}"
    return repr(value)


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def transpile_strategy(source: str) -> dict[str, Any]:
    """Pine v5 strategy 子集 → ``{status, sourceText?, meta?, warnings, error?}``。"""
    try:
        if not isinstance(source, str) or not source.strip():
            raise TranspileError("sourceText must not be empty")
        if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
            raise TranspileError("sourceText exceeds the 256KB limit")
        if not re.search(r"//@version=5", source):
            raise TranspileError("only Pine Script v5 is supported (missing //@version=5)")
        if not re.search(r"^\s*strategy\s*\(", source, re.M):
            raise TranspileError("strategy(...) header is required")
        transpiler = PineStrategyTranspiler(source)
        result = transpiler.compile()
        return {
            "status": "OK",
            "sourceText": result["sourceText"],
            "meta": result["meta"],
            "warnings": result["warnings"],
            "error": None,
        }
    except TranspileError as ex:
        return {"status": "FAILED", "error": str(ex), "warnings": [], "sourceText": None, "meta": None}
    except RecursionError:
        return {
            "status": "FAILED",
            "error": "source too deeply nested",
            "warnings": [],
            "sourceText": None,
            "meta": None,
        }
    except Exception as ex:  # noqa: BLE001 — 转译器内部缺陷不得击穿通道
        return {
            "status": "FAILED",
            "error": f"strategy transpiler internal error: {type(ex).__name__}",
            "warnings": [],
            "sourceText": None,
            "meta": None,
        }
